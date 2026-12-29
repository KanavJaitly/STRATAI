"""The team's own scouting questions, for matches and for pits, set by an administrator in the web app.

A new game needs new questions on kickoff day, not new code. The match form always starts with the defense and feeding
ratings and ends with notes; the questions here come in between, starting with an auto and an endgame rating. Each save is a new version and older ones are kept,
because a phone that was offline sends answers to the version it had. An answer is stored with its question's label and
type, so an old report still reads correctly after the form changes.

Answers are shown to the team as counts and averages, and the auto and endgame ratings on the skills graph. They never become a defense or feeding rating (CLAUDE.md's first
critical constraint): those come only from the two ratings.
"""

from __future__ import annotations

import secrets
from collections import Counter
from typing import Any

from psycopg.types.json import Jsonb

from database.connection import Database
from workspaces import activity
from workspaces.errors import invalid_input
from workspaces.management import require
from workspaces.sessions import SessionContext

KINDS = ("match", "pit")
# number: a count; rating: 0 to 5, like defense and feeding; yes_no; choice: one of the options; text.
TYPES = ("number", "rating", "yes_no", "choice", "text")
MAX_QUESTIONS, MAX_OPTIONS = 30, 12
MAX_LABEL, MAX_OPTION, MAX_TEXT, MAX_NUMBER = 120, 60, 500, 9999

# The skills graph reads these two ratings (workspaces/skills.py) when EPA does not cover the season's game. They are
# known by id, so a team may reword them; a form without them leaves those corners empty.
SKILL_QUESTIONS: dict[str, dict[str, Any]] = {
    "auto": {"id": "auto_rating", "label": "Autonomous", "type": "rating", "required": False},
    "endgame": {"id": "endgame_rating", "label": "Endgame", "type": "rating", "required": False},
}

# Until the team saves its own forms. The rest of the match form depends on the game.
DEFAULT_QUESTIONS: dict[str, list[dict[str, Any]]] = {
    "match": list(SKILL_QUESTIONS.values()),
    "pit": [
        {"id": "drivetrain", "label": "Drivetrain", "type": "choice", "required": False,
         "options": ["Swerve", "Tank", "Mecanum", "Other"]},
        {"id": "weight", "label": "Robot weight (lb)", "type": "number", "required": False},
        {"id": "strength", "label": "What the robot does best", "type": "text", "required": False},
        {"id": "auto", "label": "Autonomous routines", "type": "text", "required": False},
        {"id": "problems", "label": "Known problems", "type": "text", "required": False},
    ],
}


def _text(value: Any, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid_input(f"{what} cannot be empty.")
    if len(value.strip()) > limit:
        raise invalid_input(f"{what} can have at most {limit} characters.")
    return value.strip()


def clean_questions(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The questions of a form as stored, or a clear refusal. A question without an id is new and gets one."""
    if len(questions) > MAX_QUESTIONS:
        raise invalid_input(f"A form can have at most {MAX_QUESTIONS} questions.")
    cleaned: list[dict[str, Any]] = []
    for number, question in enumerate(questions, start=1):
        kind = question.get("type")
        if kind not in TYPES:
            raise invalid_input(f"Question {number} has an unknown type.")
        entry = {"id": question.get("id") or secrets.token_hex(4), "type": kind,
                 "label": _text(question.get("label"), f"Question {number}", MAX_LABEL),
                 "required": bool(question.get("required"))}
        if kind == "choice":
            options = [_text(o, f"An option of question {number}", MAX_OPTION) for o in question.get("options") or []]
            if not 2 <= len(options) <= MAX_OPTIONS or len(set(options)) != len(options):
                raise invalid_input(f"Question {number} needs 2 to {MAX_OPTIONS} different options.")
            entry["options"] = options
        if kind != "rating" and entry["id"] in {q["id"] for q in SKILL_QUESTIONS.values()}:
            raise invalid_input(f"Question {number} is used by the skills graph, so it must stay a 0 to 5 rating.")
        cleaned.append(entry)
    for field, what in (("id", "id"), ("label", "wording")):
        if len({q[field] for q in cleaned}) != len(cleaned):
            raise invalid_input(f"Two questions have the same {what}.")
    return cleaned


def _latest(cursor: Any, workspace_id: int, kind: str) -> dict[str, Any]:
    cursor.execute("SELECT id, questions FROM scouting_form_versions WHERE workspace_id = %s AND kind = %s "
                   "ORDER BY id DESC LIMIT 1", (workspace_id, kind))
    row = cursor.fetchone()
    return {"form_id": row[0], "questions": row[1]} if row else {"form_id": None, "questions": DEFAULT_QUESTIONS[kind]}


def get_forms(database: Database, context: SessionContext) -> dict[str, Any]:
    """Both current forms, for whoever fills them in or edits them. form_id is null until the team saves its own."""
    require(context, "scouting_forms")
    with database.cursor() as cursor:
        return {kind: _latest(cursor, context.workspace_id, kind) for kind in KINDS}


def save_form(database: Database, context: SessionContext, *, kind: str, questions: list[dict[str, Any]],
              based_on: int | None) -> dict[str, Any]:
    """Save a new version of a form. based_on is the version the administrator edited; if someone saved another one
    meanwhile, this refuses instead of undoing their change."""
    require(context, "team_settings")
    if kind not in KINDS:
        raise invalid_input("Choose the match form or the pit form.")
    cleaned = clean_questions(questions)
    with database.cursor() as cursor:
        cursor.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (context.workspace_id,))
        if _latest(cursor, context.workspace_id, kind)["form_id"] != based_on:
            raise invalid_input("Someone else changed this form while you were editing it. Reload the page to see "
                                "their version.")
        cursor.execute("INSERT INTO scouting_form_versions (workspace_id, kind, questions, created_by_user_id) "
                       "VALUES (%s, %s, %s, %s) RETURNING id",
                       (context.workspace_id, kind, Jsonb(cleaned), context.user_id))
        form_id = cursor.fetchone()[0]
        activity.record(cursor, workspace_id=context.workspace_id, actor_user_id=context.user_id,
                        actor_label=context.name, action="scouting_form_changed",
                        details={"form": kind, "questions": len(cleaned)})
    return {"form_id": form_id, "questions": cleaned}


def _answer(question: dict[str, Any], value: Any) -> Any:
    """One answer checked against its question's type; None when it was left blank."""
    label, kind = question["label"], question["type"]
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if kind in ("number", "rating"):
        top = 5 if kind == "rating" else MAX_NUMBER
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= top:
            raise invalid_input(f"“{label}” must be a number from 0 to {top}.")
        if kind == "rating" and value != int(value):
            raise invalid_input(f"“{label}” must be a whole number from 0 to 5.")
        return int(value) if value == int(value) else value
    if kind == "yes_no":
        if not isinstance(value, bool):
            raise invalid_input(f"“{label}” must be yes or no.")
        return value
    if kind == "choice":
        if value not in question["options"]:
            raise invalid_input(f"“{label}” must be one of: {', '.join(question['options'])}.")
        return value
    return _text(value, f"“{label}”", MAX_TEXT)


def check_answers(cursor: Any, workspace_id: int, kind: str, form_id: int | None,
                  answers: dict[str, Any]) -> list[dict[str, Any]]:
    """The answers as stored, checked against the version of the form the scout filled in."""
    if form_id is None:
        questions = DEFAULT_QUESTIONS[kind]
    else:
        cursor.execute("SELECT questions FROM scouting_form_versions WHERE id = %s AND workspace_id = %s AND kind = %s",
                       (form_id, workspace_id, kind))
        row = cursor.fetchone()
        if row is None:
            raise invalid_input("That scouting form is not one of your team's.")
        questions = row[0]
    if set(answers) - {q["id"] for q in questions}:
        raise invalid_input("The report answers a question that is not on its form.")
    stored = []
    for question in questions:
        value = _answer(question, answers.get(question["id"]))
        if value is None:
            if question["required"]:
                raise invalid_input(f"“{question['label']}” needs an answer.")
            continue
        stored.append({"id": question["id"], "label": question["label"], "type": question["type"], "value": value})
    return stored


def summarize_answers(reports: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """What several reports say, question by question, always with how many reports answered: the average and highest
    of numbers, the count of each choice or yes/no. Text answers are left to the reports themselves.

    A question whose type changed is summarized apart, never averaged across types."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for answers in reports:
        for answer in answers:
            if answer["type"] != "text":
                group = grouped.setdefault((answer["id"], answer["type"]), {"values": []})
                group["label"] = answer["label"]  # the newest wording: reports come oldest first
                group["values"].append(answer["value"])
    out = []
    for (question_id, kind), group in grouped.items():
        values = group["values"]
        entry: dict[str, Any] = {"id": question_id, "label": group["label"], "type": kind, "answers": len(values)}
        if kind in ("number", "rating"):
            entry |= {"average": round(sum(values) / len(values), 2), "highest": max(values)}
        else:
            entry["counts"] = [{"value": value, "count": count} for value, count in Counter(values).most_common()]
        out.append(entry)
    return out
