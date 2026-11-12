"""`/api/filters`: list, add, change and delete the filter rules.

A change applies to the articles stored after it: rules never hide an article
already stored, except one a deleted rule hid that another rule matches. Only
Restore (filters/hidden.py) and deleting a rule with `restore` show its
articles again.
"""

import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, model_validator

from feedora.core.db import transaction
from feedora.core.problems import Problem
from feedora.filters.hidden import hidden_counts, restore_rule_items
from feedora.filters.rules import PARAMS, Params, RuleKind, Scope, checked, stored
from feedora.items.extraction import EXTRACT_JOB
from feedora.items.listing import MAX_ID

router = APIRouter(prefix="/filters")
RuleId = Annotated[int, Path(ge=1, le=MAX_ID)]


class NewRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RuleKind
    # Those of the kind: `days`, `terms` or `domains`.
    params: Params
    scope: Scope = Scope(kinds=[], sources=[])
    enabled: bool = True

    @model_validator(mode="after")
    def _params_of_kind(self) -> "NewRule":
        if not isinstance(self.params, PARAMS[self.kind]):
            raise ValueError(f"params: not those of a {self.kind} rule")
        return self


class Rule(BaseModel):
    id: int
    kind: RuleKind
    params: Params
    scope: Scope
    enabled: bool
    # The articles it hid in the last 30 days, still hidden.
    hidden: int


class RuleChange(BaseModel):
    """The fields to change; the others, left out or null, stay as they are. A
    rule's kind never changes."""

    model_config = ConfigDict(extra="forbid")

    params: Params | None = None
    scope: Scope | None = None
    enabled: bool | None = None


@router.get("")
async def list_rules(request: Request) -> list[Rule]:
    """Every rule, oldest first: the order in which they are tried."""
    return _rules(request.app.state.db.reader)


@router.post("", status_code=201)
async def add_rule(body: NewRule, request: Request) -> Rule:
    db = request.app.state.db.writer
    params = checked(body.params)
    with transaction(db):
        _check_scope(db, body.scope)
        [rule_id] = db.execute(
            "INSERT INTO filter_rules (kind, params_json, scope_json, enabled)"
            " VALUES (?, ?, ?, ?) RETURNING id",
            (body.kind, stored(params), _scope_json(body.scope), body.enabled),
        ).fetchone()
    return _rule(db, rule_id)


@router.patch("/{rule_id}")
async def change_rule(rule_id: RuleId, body: RuleChange, request: Request) -> Rule:
    db = request.app.state.db.writer
    with transaction(db):
        rule = _rule(db, rule_id)
        if body.params is not None:
            if not isinstance(body.params, PARAMS[rule.kind]):
                raise Problem(
                    422,
                    "validation_error",
                    f"params: not those of a {rule.kind} rule",
                )
            db.execute(
                "UPDATE filter_rules SET params_json = ? WHERE id = ?",
                (stored(checked(body.params)), rule_id),
            )
        if body.scope is not None:
            _check_scope(db, body.scope)
            db.execute(
                "UPDATE filter_rules SET scope_json = ? WHERE id = ?",
                (_scope_json(body.scope), rule_id),
            )
        if body.enabled is not None:
            db.execute(
                "UPDATE filter_rules SET enabled = ? WHERE id = ?",
                (body.enabled, rule_id),
            )
    return _rule(db, rule_id)


@router.delete("/{rule_id}", status_code=204)
async def delete_rule(rule_id: RuleId, restore: bool, request: Request) -> None:
    """Delete a rule. With `restore`, the articles it hid are shown again, as
    Restore shows one, except those another rule matches, which it then hides;
    else they stay hidden, with no rule named, until the purge. The delete
    dialog asks which."""
    db = request.app.state.db.writer
    with transaction(db):
        if restore:
            restored = restore_rule_items(db, rule_id)
        elif db.execute("DELETE FROM filter_rules WHERE id = ?", (rule_id,)).rowcount:
            restored = 0
        else:
            restored = None
        if restored is None:
            raise _not_found()
    if restored:
        # Restored articles are new arrivals, never extracted while hidden.
        request.app.state.jobs.wake(EXTRACT_JOB)


def _rules(db: sqlite3.Connection, rule_id: int | None = None) -> list[Rule]:
    rows = db.execute(
        "SELECT id, kind, params_json, scope_json, enabled FROM filter_rules"
        " WHERE ? IS NULL OR id = ? ORDER BY id",
        (rule_id, rule_id),
    )
    counts = hidden_counts(db)
    return [
        Rule(
            id=row_id,
            kind=kind,
            params=PARAMS[kind].model_validate_json(params_json),
            scope=Scope.model_validate_json(scope_json),
            enabled=bool(enabled),
            hidden=counts.get(row_id, 0),
        )
        for row_id, kind, params_json, scope_json, enabled in rows
    ]


def _rule(db: sqlite3.Connection, rule_id: int) -> Rule:
    match _rules(db, rule_id):
        case [rule]:
            return rule
    raise _not_found()


def _check_scope(db: sqlite3.Connection, scope: Scope) -> None:
    [missing] = db.execute(
        "SELECT json_group_array(value) FROM json_each(?)"
        " WHERE value NOT IN (SELECT id FROM sources)",
        (json.dumps(scope.sources),),
    ).fetchone()
    if json.loads(missing):
        raise Problem(
            422, "validation_error", f"scope.sources: no source {missing[1:-1]}"
        )


def _scope_json(scope: Scope) -> str:
    unique = Scope(
        kinds=list(dict.fromkeys(scope.kinds)),
        sources=list(dict.fromkeys(scope.sources)),
    )
    return unique.model_dump_json()


def _not_found() -> Problem:
    return Problem(404, "not_found", "This filter rule doesn't exist.")
