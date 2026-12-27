# SPDX-License-Identifier: AGPL-3.0-only

"""Writes the frontend's `src/lib/apiTypes.d.ts` from the OpenAPI document:
`uv run python -m feedora.core.api_types <file>`.

Each schema becomes an exported type, and `paths` gives each route's `path` and
`query` parameters, JSON `body` and JSON `response` (the 2xx one; `null` for no
content, `unknown` for other media types). It covers the JSON Schema that Pydantic
emits, nothing more.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

HEADER = (
    "// Generated from the backend's OpenAPI document by `npm run api-types`.\n"
    "// Do not edit: CI fails when this file is stale.\n"
)
METHODS = ("get", "put", "post", "delete", "patch")
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
REF_PREFIX = "#/components/schemas/"

Schema = dict[str, Any]


def generate(document: Schema) -> str:
    out = [HEADER]
    schemas = document.get("components", {}).get("schemas", {})
    for name, schema in sorted(schemas.items()):
        out.append(f"\nexport type {_name(name)} = {_type(schema, 0)};\n")
    out.append("\nexport interface paths {\n")
    for path, item in document["paths"].items():
        out.append(f"\t{json.dumps(path)}: {{\n")
        for method in METHODS:
            if method in item:
                out.append(f"\t\t{method}: {_operation(item[method], 2)};\n")
        out.append("\t};\n")
    out.append("}\n")
    return "".join(out)


def _operation(operation: Schema, depth: int) -> str:
    parts: dict[str, str] = {}
    for where in ("path", "query"):
        params = [p for p in operation.get("parameters", []) if p["in"] == where]
        parts[where] = _object(
            {p["name"]: p["schema"] for p in params},
            {p["name"] for p in params if p.get("required")},
            depth + 1,
        )
    body = operation.get("requestBody", {}).get("content", {}).get("application/json")
    parts["body"] = _type(body["schema"], depth + 1) if body else "never"
    parts["response"] = "never"
    for status, response in sorted(operation["responses"].items()):
        if status.startswith("2"):
            content = response.get("content", {})
            if "application/json" in content:
                schema = content["application/json"]["schema"]
                parts["response"] = _type(schema, depth + 1)
            else:
                parts["response"] = "unknown" if content else "null"
            break
    pad = "\t" * depth
    lines = "".join(f"{pad}\t{key}: {value};\n" for key, value in parts.items())
    return f"{{\n{lines}{pad}}}"


def _type(schema: Schema, depth: int) -> str:
    if "$ref" in schema:
        return _name(schema["$ref"].removeprefix(REF_PREFIX))
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return " | ".join(_type(s, depth) for s in schema[key])
    if "allOf" in schema:
        members = (_type(s, depth) for s in schema["allOf"])
        return " & ".join(f"({m})" if " | " in m else m for m in members)
    kind = schema.get("type")
    if isinstance(kind, list):
        return " | ".join(_type({**schema, "type": k}, depth) for k in kind)
    if kind == "array":
        if "prefixItems" in schema:
            items = ", ".join(_type(s, depth) for s in schema["prefixItems"])
            return f"[{items}]"
        item = _type(schema.get("items", {}), depth)
        return f"({item})[]" if " " in item else f"{item}[]"
    if kind == "object":
        if schema.get("properties"):
            required = set(schema.get("required", []))
            return _object(schema["properties"], required, depth)
        values = schema.get("additionalProperties", "properties" not in schema)
        if values is False:
            return "Record<string, never>"
        value = "unknown" if values is True else _type(values, depth)
        return f"{{ [key: string]: {value} }}"
    return {
        "string": "string",
        "integer": "number",
        "number": "number",
        "boolean": "boolean",
        "null": "null",
    }.get(kind, "unknown")


def _object(properties: Schema, required: set[str], depth: int) -> str:
    if not properties:
        return "never"
    pad = "\t" * depth
    lines = "".join(
        f"{pad}\t{_key(name)}{'' if name in required else '?'}: "
        f"{_type(schema, depth + 1)};\n"
        for name, schema in properties.items()
    )
    return f"{{\n{lines}{pad}}}"


def _key(name: str) -> str:
    return name if IDENTIFIER.fullmatch(name) else json.dumps(name)


def _name(name: str) -> str:
    # FastAPI names a model used for both input and output Model-Input/-Output.
    return re.sub(r"\W", "_", name)


if __name__ == "__main__":
    from feedora.app import create_app
    from feedora.core.config import load_config

    # The document depends on the routes only, not on the deployment.
    app = create_app(load_config({"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}))
    # Written only once generated, so a failure leaves the old file in place.
    Path(sys.argv[1]).write_text(generate(app.openapi()))
