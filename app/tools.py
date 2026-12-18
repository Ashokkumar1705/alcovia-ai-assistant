"""Read projections and action handlers for the eight assistant tools.

Each tool function receives an authenticated Caller and already-validated
args. Access checks go through access.py and programme rules through rules.py;
nothing here decides privacy on its own.
"""

import copy
import re

from . import faq_search, rules
from .access import Caller, resolve_session, resolve_student
from .common import ToolError, iso_ist, parse_date, parse_datetime
from .store import Store


def name_key(name):
    """Lower-case, letters and digits only: "D'Souza" and "dsouza" match."""
    return " ".join(re.sub(r"[^a-z0-9 ]", "", name.lower()).split())


def student_view(student):
    return {key: student[key] for key in ("student_id", "name", "grade", "coach_id", "status")}


def session_view(session, now):
    view = {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": iso_ist(session["start"]),
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary"],
    }
    note = rules.session_notes(session, now)
    if note:
        view["note"] = note
    return view


# ------------------------------------------------------------------ read tools


def list_students(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    students = [store.students[sid] for sid in sorted(caller.student_ids)]
    if args.get("name"):
        wanted = name_key(args["name"])
        if not wanted:
            return {"students": []}
        students = [s for s in students if wanted in name_key(s["name"])]
    return {"students": [student_view(s) for s in students]}


def get_roadmap(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    sid = resolve_student(store, caller, args.get("student_id"))
    if sid not in store.roadmaps:
        raise ToolError(
            "not_found",
            f"{store.students[sid]['name']} does not have a roadmap yet. Tell the user it has not been "
            "created; do not describe goals that are not on record.",
        )
    roadmap = copy.deepcopy(store.roadmaps[sid])
    roadmap["student_id"] = sid
    updated = roadmap["updated_at"]
    # A progress entry newer than the roadmap that names a milestone may
    # contradict its status (e.g. L057 vs ST002-G1-M2). Flag it, don't hide it.
    for goal in roadmap["goals"]:
        for milestone in goal["milestones"]:
            later = [
                e
                for e in store.progress
                if e["student_id"] == sid
                and e["date"].isoformat() > updated
                and milestone["title"].lower() in e["text"].lower()
            ]
            if later:
                entry = later[-1]
                milestone["note"] = (
                    f"The roadmap was last updated on {updated}, but a later progress entry "
                    f'({entry["log_id"]}, {entry["date"].isoformat()}) says: "{entry["text"]}". '
                    "The status above may be out of date; say so instead of stating it as fact."
                )
    return roadmap


def list_sessions(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    sid = resolve_student(store, caller, args.get("student_id"))
    status = args.get("status")
    sessions = [s for s in store.sessions.values() if s["student_id"] == sid]
    if status == "upcoming":
        sessions = [s for s in sessions if rules.is_upcoming(s, store.now)]
    elif status == "past":
        sessions = [s for s in sessions if rules.is_past(s, store.now)]
    sessions.sort(key=lambda s: (s["start"], s["session_id"]))
    return {"sessions": [session_view(s, store.now) for s in sessions]}


def get_progress(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    sid = resolve_student(store, caller, args.get("student_id"))
    bounds = {}
    for key in ("from", "to"):
        if args.get(key):
            try:
                bounds[key] = parse_date(args[key])
            except ValueError:
                raise ToolError(
                    "invalid_request", f"'{key}' must be a date in YYYY-MM-DD format, e.g. 2026-12-01."
                ) from None
    if "from" in bounds and "to" in bounds and bounds["from"] > bounds["to"]:
        raise ToolError(
            "invalid_request", "'from' is after 'to'. Swap them or ask the user for the range."
        )
    entries = [
        e
        for e in store.progress
        if e["student_id"] == sid
        and ("from" not in bounds or e["date"] >= bounds["from"])
        and ("to" not in bounds or e["date"] <= bounds["to"])
    ]
    entries.sort(key=lambda e: (e["date"], e["log_id"]))
    return {
        "entries": [
            {
                "log_id": e["log_id"],
                "student_id": e["student_id"],
                "date": e["date"].isoformat(),
                "text": e["text"],
            }
            for e in entries
        ]
    }


def search_faqs(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    visible = [
        f
        for f in store.faqs
        if f["audience"] == "all" or (caller.role == "coach" and f["audience"] == "internal")
    ]
    results = faq_search.search(visible, args["query"])
    return {
        "results": [
            {key: faq[key] for key in ("faq_id", "question", "answer", "updated_at")} for faq in results
        ]
    }


# ------------------------------------------------------------------ action tools


def reschedule_session(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    session = resolve_session(store, caller, args["session_id"])
    try:
        new_start = parse_datetime(args["new_datetime"])
    except ValueError:
        raise ToolError(
            "invalid_request",
            "new_datetime must be a full ISO 8601 date and time, e.g. 2026-12-28T17:30:00+05:30. "
            "Work out the exact date and time with the user first.",
        ) from None
    rules.check_reschedule(store, session, new_start)

    result = {"session": session_view({**session, "start": new_start}, store.now)}
    store.record_action("reschedule_session", caller, args, result)
    return result


def escalate_to_coach(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    sid = resolve_student(store, caller, args.get("student_id"))
    coach = store.students[sid]["coach_id"]
    if sid not in store.coaches.get(coach, {}).get("student_ids", []):
        raise ToolError("not_found", "No confirmed coach assignment. Contact support.")
    task = {
        "task_id": store.next_id("T", "escalate_to_coach"),
        "student_id": sid,
        "coach_id": coach,
        "reason": args["reason"].strip(),
    }
    result = {"task": task}
    store.record_action("escalate_to_coach", caller, args, result)
    return result


def log_feedback(store: Store, caller: Caller, args: dict[str, str]) -> dict:
    sid = resolve_student(store, caller, args.get("student_id"))
    result = {"feedback": {"feedback_id": store.next_id("FB", "log_feedback"), "student_id": sid}}
    store.record_action("log_feedback", caller, args, result)
    return result
