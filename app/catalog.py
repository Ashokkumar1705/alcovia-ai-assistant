"""Tool definitions are the single source for validation and model discovery."""

from . import tools
from .access import authenticate
from .common import ToolError
from .store import Store

STUDENT_ID_ARG = {
    "type": "string",
    "description": (
        "Student ID such as 'ST012'. Get it from list_students. You may leave it out only when the user "
        "can act for exactly one student (for example a teen asking about themselves); otherwise the tool "
        "answers needs_clarification with the options."
    ),
}


ERRORS_TEXT = (
    " Errors: forbidden = the user may not see or do this (do not retry with other IDs); "
    "not_found = the ID does not exist; invalid_request = fix the arguments as the message says; "
    "needs_clarification = ask the user the question in the message, then call again."
)

TOOLS = {
    "list_students": {
        "fn": tools.list_students,
        "description": (
            "List the students the current user can act for (a teen sees only themselves, a parent their "
            "children, a coach their assigned students), optionally filtered by name. Call this first to turn "
            "a name like 'Kabir' into a student_id. Returns student_id, name, grade, coach_id and status "
            "('active' or 'paused'). An empty list means no matching student this user can act for; it does "
            "not mean the student does not exist." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "maxLength": 100,
                    "description": "Part of a name, case-insensitive, e.g. 'aarav'. Leave out to list all.",
                },
            },
            "additionalProperties": False,
        },
    },
    "get_roadmap": {
        "fn": tools.get_roadmap,
        "description": (
            "Get a student's roadmap: goals, each with milestones (status done, in_progress or not_started, "
            "and due_date). Use for 'what's left on the roadmap?' or 'is X done?'. updated_at is when the "
            "roadmap was last edited; mention it when status matters. A milestone with a 'note' has newer, "
            "conflicting information; pass that on instead of stating the status as fact. not_found means the "
            "student has no roadmap yet." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {"student_id": STUDENT_ID_ARG},
            "additionalProperties": False,
        },
    },
    "list_sessions": {
        "fn": tools.list_sessions,
        "description": (
            "List a student's mentor sessions, earliest first, with start time in IST (+05:30). "
            "status='upcoming' returns only sessions still scheduled after now (cancelled ones are left out); "
            "use it for 'when is my next session?'. status='past' returns sessions whose start time has passed. "
            "Leave status out to get everything, including cancelled sessions. 'summary' is the note written "
            "for the family (null if none). If a session has a 'note', its record is incomplete or doubtful; "
            "repeat the caveat to the user." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": STUDENT_ID_ARG,
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "'upcoming' or 'past'. Leave out for all sessions.",
                },
            },
            "additionalProperties": False,
        },
    },
    "get_progress": {
        "fn": tools.get_progress,
        "description": (
            "Get dated progress entries logged by the coach for a student, earliest first. 'from' and 'to' "
            "are inclusive YYYY-MM-DD dates; leave either out for an open range. An empty list means nothing "
            "was logged in that range; say so rather than guessing how the student is doing."
            + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": STUDENT_ID_ARG,
                "from": {
                    "type": "string",
                    "format": "date",
                    "description": "Start date, YYYY-MM-DD, inclusive.",
                },
                "to": {
                    "type": "string",
                    "format": "date",
                    "description": "End date, YYYY-MM-DD, inclusive.",
                },
            },
            "additionalProperties": False,
        },
    },
    "search_faqs": {
        "fn": tools.search_faqs,
        "description": (
            "Search the programme FAQs (rescheduling rules, refunds, payments, session length, breaks, "
            "workshops, contacting the coach, and so on). Best match first, at most 3. Only current answers "
            "are returned (older versions of the same question are left out). An empty list means the FAQs do "
            "not answer this; tell the user you don't know and offer escalate_to_coach instead of guessing. "
            "Quote updated_at if the user relies on the answer." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 500,
                    "description": "The user's question in plain words, e.g. 'how do I reschedule a session'.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "reschedule_session": {
        "fn": tools.reschedule_session,
        "description": (
            "Move one upcoming session to a new date and time. This really changes the family's schedule, "
            "so only call it after the user has confirmed the exact session and the exact new time. Rules: the "
            "session must still be scheduled and start at least 12 hours from now; the new time must be at "
            "least 12 hours from now, outside the winter break (30 Dec to 3 Jan), and must not clash with the "
            "student's or the mentor's other sessions; a student may reschedule at most 3 sessions a month. "
            "On success returns the updated session. forbidden can mean a programme rule "
            "blocks it (the message says which); do not try to get around it. invalid_request with a clash or "
            "past time means ask the user for a different time." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Session ID such as 'S005', from list_sessions.",
                },
                "new_datetime": {
                    "type": "string",
                    "pattern": r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?([Zz]|[+-]\d{2}:\d{2})?$",
                    "description": "New start, ISO 8601 with offset, e.g. '2026-12-28T17:30:00+05:30'. "
                    "A time without an offset is read as IST.",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    "escalate_to_coach": {
        "fn": tools.escalate_to_coach,
        "description": (
            "Create a task for the student's coach. Use it when the user wants something only a coach can do "
            "(change mentor, book a new or cancelled session, an exception to a rule, billing questions), when "
            "a question cannot be answered from the tools, or when you are worried about the student's "
            "wellbeing. Returns the task_id and which coach got it. It does not message anyone directly; tell "
            "the user the coach will follow up." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": STUDENT_ID_ARG,
                "reason": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "description": "Short category, e.g. mentor_change, scheduling, rule_exception, billing, "
                    "wellbeing, complaint, unanswered_question, other.",
                },
                "summary": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2000,
                    "description": "What the coach needs to know, in a few sentences, with the user's request "
                    "and any preferences (e.g. preferred times).",
                },
            },
            "required": ["reason", "summary"],
            "additionalProperties": False,
        },
    },
    "log_feedback": {
        "fn": tools.log_feedback,
        "description": (
            "Record feedback or a complaint about the programme (a session, workshop, mentor or the app) in "
            "the user's words. It is stored for the team; it does not reach anyone right away. If the user "
            "needs a reply or action, use escalate_to_coach as well." + ERRORS_TEXT
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": STUDENT_ID_ARG,
                "text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2000,
                    "description": "The feedback, as close to the user's words as possible.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}


def describe_tools() -> list[dict]:
    return [
        {"name": name, "description": tool["description"], "input_schema": tool["input_schema"]}
        for name, tool in TOOLS.items()
    ]


def validate_args(schema: dict, args: dict) -> dict:
    """Check args against the small JSON-schema subset used above."""
    properties = schema["properties"]
    unknown = sorted(set(args) - set(properties))
    if unknown:
        raise ToolError(
            "invalid_request",
            f"Unknown argument. Allowed: {', '.join(properties) or 'none'}.",
        )
    for key, value in args.items():
        if value is None:
            raise ToolError("invalid_request", "Omit unused arguments instead of passing null.")
        spec = properties[key]
        if not isinstance(value, str):
            raise ToolError("invalid_request", f"'{key}' must be a string.")
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError("invalid_request", f"'{key}' must be one of: {', '.join(spec['enum'])}.")
        if not value.strip():
            raise ToolError("invalid_request", f"Empty argument: {key}.")
        if len(value) > spec.get("maxLength", 10_000):
            raise ToolError(
                "invalid_request",
                f"'{key}' is too long (max {spec.get('maxLength', 10000)} characters).",
            )
    for key in schema.get("required", []):
        if not isinstance(args.get(key), str) or not args[key].strip():
            raise ToolError("invalid_request", f"Missing required argument '{key}'.")
    return args


def call_tool(store: Store, name: str, body: dict) -> dict:
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError("not_found", "Unknown tool. GET /tools lists valid names.")
    caller = authenticate(store, body.get("caller_id"), body.get("role"))
    args = body.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ToolError("invalid_request", "args must be an object.")
    clean = validate_args(tool["input_schema"], args)
    if name in {"list_students", "get_progress", "get_roadmap", "search_faqs"}:
        # These projections never consult mutable session or journal state.
        data = tool["fn"](store, caller, clean)
    else:
        with store.transaction():
            data = tool["fn"](store, caller, clean)
    return {"ok": True, "data": data}
