# SPDX-License-Identifier: AGPL-3.0-only

import subprocess
import sys
from typing import Literal

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from feedora.core import problems
from feedora.core.api_types import _type, generate


class Source(BaseModel):
    id: int
    title: str
    kind: Literal["rss", "hn"]
    icon_url: str | None
    tags: list[str]
    counts: dict[str, int]
    span: tuple[int, int]


class NewSource(BaseModel):
    url: str
    title: str | None = None


class Page(BaseModel):
    items: list[Source]
    cursor: str | None


class Empty(BaseModel):
    pass


def make_app():
    app = FastAPI()

    @app.get("/api/sources", responses=problems.RESPONSES)
    def sources(limit: int = 50, cursor: str | None = None) -> Page:
        raise NotImplementedError

    @app.post("/api/sources", status_code=201)
    def add(source: NewSource) -> Source:
        raise NotImplementedError

    @app.delete("/api/sources/{source_id}", status_code=204)
    def delete(source_id: int, everything: bool) -> Response:
        raise NotImplementedError

    @app.get("/api/empty")
    def empty() -> Empty:
        raise NotImplementedError

    return app


def test_pydantic_schemas_and_routes_become_typescript():
    assert generate(make_app().openapi()) == (
        "// Generated from the backend's OpenAPI document by `npm run api-types`.\n"
        "// Do not edit: CI fails when this file is stale.\n"
        "\n"
        "export type Empty = Record<string, never>;\n"
        "\n"
        "export type HTTPValidationError = {\n"
        "\tdetail?: ValidationError[];\n"
        "};\n"
        "\n"
        "export type NewSource = {\n"
        "\turl: string;\n"
        "\ttitle?: string | null;\n"
        "};\n"
        "\n"
        "export type Page = {\n"
        "\titems: Source[];\n"
        "\tcursor: string | null;\n"
        "};\n"
        "\n"
        "export type Source = {\n"
        "\tid: number;\n"
        "\ttitle: string;\n"
        '\tkind: "rss" | "hn";\n'
        "\ticon_url: string | null;\n"
        "\ttags: string[];\n"
        "\tcounts: { [key: string]: number };\n"
        "\tspan: [number, number];\n"
        "};\n"
        "\n"
        "export type ValidationError = {\n"
        "\tloc: (string | number)[];\n"
        "\tmsg: string;\n"
        "\ttype: string;\n"
        "\tinput?: unknown;\n"
        "\tctx?: { [key: string]: unknown };\n"
        "};\n"
        "\n"
        "export interface paths {\n"
        '\t"/api/sources": {\n'
        "\t\tget: {\n"
        "\t\t\tpath: never;\n"
        "\t\t\tquery: {\n"
        "\t\t\t\tlimit?: number;\n"
        "\t\t\t\tcursor?: string | null;\n"
        "\t\t\t};\n"
        "\t\t\tbody: never;\n"
        "\t\t\tresponse: Page;\n"
        "\t\t};\n"
        "\t\tpost: {\n"
        "\t\t\tpath: never;\n"
        "\t\t\tquery: never;\n"
        "\t\t\tbody: NewSource;\n"
        "\t\t\tresponse: Source;\n"
        "\t\t};\n"
        "\t};\n"
        '\t"/api/sources/{source_id}": {\n'
        "\t\tdelete: {\n"
        "\t\t\tpath: {\n"
        "\t\t\t\tsource_id: number;\n"
        "\t\t\t};\n"
        "\t\t\tquery: {\n"
        "\t\t\t\teverything: boolean;\n"
        "\t\t\t};\n"
        "\t\t\tbody: never;\n"
        "\t\t\tresponse: null;\n"
        "\t\t};\n"
        "\t};\n"
        '\t"/api/empty": {\n'
        "\t\tget: {\n"
        "\t\t\tpath: never;\n"
        "\t\t\tquery: never;\n"
        "\t\t\tbody: never;\n"
        "\t\t\tresponse: Empty;\n"
        "\t\t};\n"
        "\t};\n"
        "}\n"
    )


def test_running_the_module_writes_the_app_types(tmp_path):
    out = tmp_path / "apiTypes.d.ts"
    subprocess.run([sys.executable, "-m", "feedora.core.api_types", out], check=True)
    assert out.read_text().startswith("// Generated from")
    assert '"/api/status": {' in out.read_text()


def test_a_response_in_another_media_type_is_unknown():
    app = FastAPI()

    @app.get("/api/opml", response_class=PlainTextResponse)
    def opml() -> str:
        raise NotImplementedError

    assert "\t\t\tresponse: unknown;\n" in generate(app.openapi())


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "object", "additionalProperties": False}, "Record<string, never>"),
        ({"type": "object"}, "{ [key: string]: unknown }"),
        (
            {
                "allOf": [
                    {"anyOf": [{"$ref": "#/components/schemas/A"}, {"type": "null"}]},
                    {"$ref": "#/components/schemas/B"},
                ]
            },
            "(A | null) & B",
        ),
        ({"type": ["string", "null"]}, "string | null"),
        ({"type": "array", "items": {"enum": ["a", "b"]}}, '("a" | "b")[]'),
        ({}, "unknown"),
    ],
)
def test_schema_shapes(schema, expected):
    assert _type(schema, 0) == expected
