"""Loads the dataset, cleans it once, and holds the live state.

Two privacy decisions are made here, at load time:
  * Fields no tool may ever return (phones, emails, session internal notes,
    progress `logged_by`) are dropped on load, so no code path can leak them.
  * Records are copied into our own shapes, so a new field in the source files
    never reaches a response by accident.

Data clean-up (see README "What I found in the data"):
  * IDs are trimmed and upper-cased (`st003` -> `ST003`).
  * Names are trimmed; all-lowercase names are capitalised (` aarav khanna`).
  * Session times are parsed as aware datetimes (some are UTC, some IST).
  * Duplicate session records (S057) are collapsed.
  * Progress dates in DD/MM/YYYY are converted to ISO.
  * FAQs with the same question keep only the most recently updated entry.

Actions are event-sourced: each successful action is appended to the action log
and applied to memory. On start-up the log is replayed so state survives a restart.
"""

import json
import re
import threading
from pathlib import Path

from .clock import parse_data_date, parse_datetime


def norm_id(value) -> str:
    return str(value).strip().upper()


def clean_name(value: str) -> str:
    name = " ".join(str(value).split())
    if name == name.lower():
        name = " ".join(word[:1].upper() + word[1:] for word in name.split(" "))
    return name


def _question_key(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


class Store:
    def __init__(self, data_dir: Path, log_path: Path):
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.lock = threading.RLock()
        self._load()
        self._replay_log()

    # ---------- loading ----------

    def _read(self, name: str):
        with open(self.data_dir / name, encoding="utf-8") as fh:
            return json.load(fh)

    def _load(self) -> None:
        self.warnings: list[str] = []
        meta = self._read("meta.json")
        self.now = parse_datetime(meta["now"])

        self.students = {}
        for raw in self._read("students.json"):
            sid = norm_id(raw["student_id"])
            self.students[sid] = {
                "student_id": sid,
                "name": clean_name(raw["name"]),
                "grade": raw.get("grade"),
                "coach_id": norm_id(raw["coach_id"]) if raw.get("coach_id") else None,
                "parent_ids": {norm_id(p) for p in raw.get("parent_ids") or []},
                "status": raw.get("status"),
                "joined_on": raw.get("joined_on"),
            }

        self.parents = {
            norm_id(raw["parent_id"]): {norm_id(s) for s in raw.get("student_ids") or []}
            for raw in self._read("parents.json")
        }
        self.coaches = {
            norm_id(raw["coach_id"]): {norm_id(s) for s in raw.get("student_ids") or []}
            for raw in self._read("coaches.json")
        }

        self.roadmaps = {}
        for raw in self._read("roadmaps.json"):
            sid = norm_id(raw["student_id"])
            self.roadmaps[sid] = {
                "student_id": sid,
                "updated_at": raw.get("updated_at"),
                "goals": [
                    {
                        "goal_id": g["goal_id"],
                        "title": g["title"],
                        "milestones": [
                            {
                                "milestone_id": m["milestone_id"],
                                "title": m["title"],
                                "status": m["status"],
                                "due_date": m.get("due_date"),
                            }
                            for m in g.get("milestones") or []
                        ],
                    }
                    for g in raw.get("goals") or []
                ],
            }

        self.sessions = {}
        for raw in self._read("sessions.json"):
            sid = norm_id(raw["session_id"])
            session = {
                "session_id": sid,
                "student_id": norm_id(raw["student_id"]),
                "mentor_id": norm_id(raw["mentor_id"]) if raw.get("mentor_id") else None,
                "mentor_name": raw.get("mentor_name"),
                "type": raw.get("type"),
                "start": parse_datetime(raw["start"]),
                "duration_min": raw.get("duration_min"),
                "status": raw.get("status"),
                # Only the family-facing summary is kept; internal_note is dropped here.
                "summary": (raw.get("summary_for_family") or "").strip() or None,
            }
            if sid in self.sessions:
                if self.sessions[sid] != session:
                    self.warnings.append(f"conflicting duplicate session {sid}; kept the first")
                else:
                    self.warnings.append(f"duplicate session {sid} collapsed")
                continue
            self.sessions[sid] = session

        self.progress = []
        for raw in self._read("progress_logs.json"):
            try:
                day = parse_data_date(raw["date"])
            except ValueError:
                self.warnings.append(f"progress log {raw.get('log_id')} has an unreadable date; skipped")
                continue
            self.progress.append({
                "log_id": raw["log_id"],
                "student_id": norm_id(raw["student_id"]),
                "date": day,
                "text": raw.get("text") or "",
            })

        latest = {}
        for raw in self._read("faqs.json"):
            key = _question_key(raw["question"])
            if key not in latest or raw["updated_at"] > latest[key]["updated_at"]:
                latest[key] = raw
        active_ids = {f["faq_id"] for f in latest.values()}
        self.faqs = [
            {k: raw[k] for k in ("faq_id", "question", "answer", "category", "updated_at", "audience")}
            for raw in self._read("faqs.json")
            if raw["faq_id"] in active_ids
        ]
        self.superseded_faq_ids = sorted(
            raw["faq_id"] for raw in self._read("faqs.json") if raw["faq_id"] not in active_ids
        )

        self.actions: list[dict] = []

    # ---------- actions (event log) ----------

    def _replay_log(self) -> None:
        if not self.log_path.exists():
            return
        with open(self.log_path, encoding="utf-8") as fh:
            for number, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    self._apply(json.loads(line))
                except (ValueError, KeyError, TypeError):
                    # e.g. a line cut short by a crash mid-write: keep serving, but say so.
                    self.warnings.append(f"action log line {number} is unreadable and was skipped")

    def _apply(self, entry: dict) -> None:
        if entry["tool"] == "reschedule_session":
            session = entry["result"]["session"]
            self.sessions[session["session_id"]]["start"] = parse_datetime(session["start"])
        self.actions.append(entry)

    def commit(self, entry: dict) -> None:
        """Persist one successful action, then apply it to memory."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
        self._apply(entry)

    def actions_of(self, tool: str) -> list[dict]:
        return [a for a in self.actions if a["tool"] == tool]

    def reset(self) -> None:
        with self.lock:
            self._load()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_path.write_text("", encoding="utf-8")
