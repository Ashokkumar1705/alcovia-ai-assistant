"""Project synthetic input into safe records and replay committed actions."""

import json
import os
import re
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from filelock import FileLock

from .common import iso_ist, parse_date, parse_datetime
from .journal import commit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(ROOT, "data")
DEFAULT_LOG_PATH = os.path.join(ROOT, "actions_log.jsonl")

_DD_MM_YYYY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def clean_name(raw):
    """' aarav khanna' -> 'Aarav Khanna'. Names already cased are left alone."""
    name = " ".join(raw.split())
    return name.title() if name == name.lower() else name


def clean_log_date(raw):
    """Progress dates come as YYYY-MM-DD or DD/MM/YYYY (e.g. '17/12/2026')."""
    text = raw.strip()
    match = _DD_MM_YYYY.match(text)
    if match:
        day, month, year = (int(part) for part in match.groups())
        return date(year, month, day)
    return parse_date(text)


def blank_to_none(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def question_key(question):
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


class Store:
    def __init__(self, data_dir=DEFAULT_DATA_DIR, log_path=DEFAULT_LOG_PATH):
        self.data_dir = data_dir
        self.log_path = Path(log_path)
        self.lock = FileLock(str(log_path) + ".lock", timeout=5)
        self._load()
        with self.lock:
            self._refresh()

    @contextmanager
    def transaction(self):
        """Synchronize reads and check-then-write operations across workers."""
        with self.lock:
            self._refresh()
            yield

    def _refresh(self) -> None:
        self.sessions = {key: dict(value) for key, value in self.original.items()}
        self.actions = []
        try:
            self._replay_log()
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise OSError("Invalid action journal") from exc

    # ------------------------------------------------------------------ load

    def _read(self, name):
        with open(os.path.join(self.data_dir, name), encoding="utf-8") as handle:
            return json.load(handle)

    def _load(self) -> None:
        self.warnings = []
        self.actions = []  # successful action records, in order
        self.now = parse_datetime(self._read("meta.json")["now"])

        self.students = {}
        for raw in self._read("students.json"):
            sid = raw["student_id"].strip().upper()
            self.students[sid] = {
                "student_id": sid,
                "name": clean_name(raw["name"]),
                "grade": raw["grade"],
                "coach_id": raw["coach_id"].strip().upper(),
                "parent_ids": [p.strip().upper() for p in raw["parent_ids"]],
                "status": raw["status"],
            }
            if raw["name"] != self.students[sid]["name"]:
                self.warnings.append(f"{sid}: name {raw['name']!r} cleaned")

        self.parents = {
            raw["parent_id"].strip().upper(): {
                "parent_id": raw["parent_id"].strip().upper(),
                "student_ids": [s.strip().upper() for s in raw["student_ids"]],
            }
            for raw in self._read("parents.json")
        }
        self.coaches = {
            raw["coach_id"].strip().upper(): {
                "coach_id": raw["coach_id"].strip().upper(),
                "student_ids": [s.strip().upper() for s in raw["student_ids"]],
            }
            for raw in self._read("coaches.json")
        }

        self.roadmaps = {}
        for raw in self._read("roadmaps.json"):
            sid = raw["student_id"].strip().upper()
            self.roadmaps[sid] = {
                "student_id": sid,
                "updated_at": raw["updated_at"],
                "goals": [
                    {
                        "goal_id": goal["goal_id"],
                        "title": goal["title"],
                        "milestones": [
                            {key: item[key] for key in ("milestone_id", "title", "status", "due_date")}
                            for item in goal["milestones"]
                        ],
                    }
                    for goal in raw["goals"]
                ],
            }
        for sid in self.students:
            if sid not in self.roadmaps:
                self.warnings.append(f"{sid}: has no roadmap")

        self.sessions = {}  # session_id -> session, in file order
        seen = {}
        for raw in self._read("sessions.json"):
            session_id = raw["session_id"].strip().upper()
            if session_id in self.sessions:
                if seen[session_id] != raw:
                    raise ValueError("Conflicting session rows")
                self.warnings.append(f"{session_id}: duplicate row ignored")
                continue
            seen[session_id] = raw
            if raw["start"].endswith("Z"):
                self.warnings.append(f"{session_id}: start given in UTC, shown in IST")
            # internal_note is deliberately not copied: it is for staff only.
            self.sessions[session_id] = {
                "session_id": session_id,
                "student_id": raw["student_id"].strip().upper(),
                "mentor_id": raw["mentor_id"],
                "mentor_name": raw["mentor_name"],
                "type": raw["type"],
                "start": parse_datetime(raw["start"]),
                "duration_min": raw["duration_min"],
                "status": raw["status"],
                "summary": blank_to_none(raw.get("summary_for_family")),
            }

        self.original = self.sessions
        self.progress = []
        for raw in self._read("progress_logs.json"):
            entry = {
                "log_id": raw["log_id"],
                "student_id": raw["student_id"].strip().upper(),
                "date": clean_log_date(raw["date"]),
                "text": raw["text"],
            }
            if raw["student_id"] != entry["student_id"]:
                self.warnings.append(f"{raw['log_id']}: student id {raw['student_id']!r} fixed")
            if raw["date"] != entry["date"].isoformat():
                self.warnings.append(f"{raw['log_id']}: date {raw['date']!r} read as DD/MM/YYYY")
            self.progress.append(entry)

        self.progress.sort(key=lambda item: item["date"])
        # When the same question appears twice, only the newest answer is live.
        faqs = self._read("faqs.json")
        newest = {}
        for faq in faqs:
            key = question_key(faq["question"])
            if key not in newest or faq["updated_at"] > newest[key]["updated_at"]:
                newest[key] = faq
        self.faqs = [faq for faq in faqs if newest[question_key(faq["question"])] is faq]
        for faq in faqs:
            if faq not in self.faqs:
                self.warnings.append(f"{faq['faq_id']}: superseded by a newer answer")

    # ------------------------------------------------------------ action log

    def _replay_log(self) -> None:
        """Re-apply logged actions so state survives a restart."""
        if not os.path.exists(self.log_path):
            return
        with open(self.log_path, encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    record = json.loads(line)
                    if record["seq"] != len(self.actions) + 1 or record["tool"] not in {
                        "log_feedback",
                        "reschedule_session",
                        "escalate_to_coach",
                    }:
                        raise ValueError("Unexpected action or sequence")
                    self._apply(record)

    def _apply(self, record: dict) -> None:
        if record["tool"] == "reschedule_session":
            session = record["result"]["session"]
            self.sessions[session["session_id"]]["start"] = parse_datetime(session["start"])
        self.actions.append(record)

    def reset(self) -> None:
        with self.lock:
            commit(self.log_path, None)
            self._refresh()

    def next_id(self, prefix: str, tool: str) -> str:
        count = sum(1 for record in self.actions if record["tool"] == tool)
        return f"{prefix}-{count + 1:04d}"

    def record_action(self, tool, caller, args, result):
        """Append one successful action to actions_log.jsonl."""
        record = {
            "seq": len(self.actions) + 1,
            "at": iso_ist(self.now),
            "tool": tool,
            "caller_id": caller.caller_id,
            "role": caller.role,
            "args": args,
            "result": result,
        }
        commit(self.log_path, record)
        self._apply(record)
