"""The four read tools. Every response is built field by field from an allow-list."""

import re
import unicodedata

from ..clock import parse_date, to_ist_iso
from ..errors import INVALID_REQUEST, NOT_FOUND, ToolError
from ..policy import in_winter_break

# Words in a newer progress log that contradict a milestone marked "done".
_NOT_DONE = re.compile(r"\b(pending|not (yet )?(submitted|done|finished|completed|started)|incomplete|yet to)\b")


def _fold(text: str) -> str:
    """Lowercase, strip accents and collapse spaces, for forgiving name matching."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().split())


# ---------- list_students ----------

def student_view(student: dict) -> dict:
    return {k: student[k] for k in ("student_id", "name", "grade", "coach_id", "status")}


def list_students(ctx, args):
    query = _fold(args.get("name") or "")
    students = [ctx.store.students[s] for s in sorted(ctx.caller.student_ids)]
    if query:
        students = [s for s in students
                    if all(token in _fold(s["name"]) for token in query.split())]
    return {"students": [student_view(s) for s in students]}


# ---------- get_roadmap ----------

def get_roadmap(ctx, args):
    store, sid = ctx.store, ctx.student_id
    roadmap = store.roadmaps.get(sid)
    if roadmap is None:
        student = store.students[sid]
        raise ToolError(
            NOT_FOUND,
            f"{sid} has no roadmap yet (joined {student['joined_on']}). Do not describe any goals or "
            "milestones; tell the user the roadmap has not been created and suggest asking the coach.",
        )
    newer_logs = [log for log in store.progress
                  if log["student_id"] == sid and log["date"].isoformat() > (roadmap["updated_at"] or "")]
    goals = []
    for goal in roadmap["goals"]:
        milestones = []
        for m in goal["milestones"]:
            view = dict(m)
            if m["status"] == "done":
                conflict = next((log for log in newer_logs
                                 if m["title"].lower() in log["text"].lower()
                                 and _NOT_DONE.search(log["text"].lower())), None)
                if conflict:
                    view["status"] = "unconfirmed"
                    view["status_note"] = (
                        f"The roadmap (last updated {roadmap['updated_at']}) marks this done, but a newer "
                        f"progress entry ({conflict['date'].isoformat()}) says: \"{conflict['text']}\" "
                        "Do not tell the user it is done; say it is unconfirmed and the coach can clarify."
                    )
            milestones.append(view)
        goals.append({"goal_id": goal["goal_id"], "title": goal["title"], "milestones": milestones})
    return {"student_id": sid, "updated_at": roadmap["updated_at"], "goals": goals}


# ---------- list_sessions ----------

def session_status(store, session: dict) -> str:
    """A past session still marked 'scheduled' was never updated; don't claim it is upcoming."""
    if session["status"] == "scheduled" and session["start"] <= store.now:
        return "unconfirmed"
    return session["status"]


def is_upcoming(store, session: dict) -> bool:
    return session["start"] > store.now and session["status"] == "scheduled"


def session_view(store, session: dict) -> dict:
    view = {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": to_ist_iso(session["start"]),
        "duration_min": session["duration_min"],
        "status": session_status(store, session),
        "summary": session["summary"],
    }
    if view["status"] == "unconfirmed":
        view["note"] = ("This session's time has passed but its record was never updated, so whether "
                        "it took place is not confirmed.")
    elif is_upcoming(store, session) and in_winter_break(session["start"]):
        view["note"] = ("This session falls in the winter break (30 Dec - 3 Jan), when no sessions are "
                        "held. Its time is not reliable; suggest confirming with the coach.")
    return view


def list_sessions(ctx, args):
    store = ctx.store
    wanted = args.get("status")
    sessions = [s for s in store.sessions.values() if s["student_id"] == ctx.student_id]
    if wanted == "upcoming":
        sessions = [s for s in sessions if is_upcoming(store, s)]
    elif wanted == "past":
        sessions = [s for s in sessions if s["start"] <= store.now]
    sessions.sort(key=lambda s: (s["start"], s["session_id"]))
    return {"sessions": [session_view(store, s) for s in sessions]}


# ---------- get_progress ----------

def _date_arg(args, key):
    if args.get(key) is None:
        return None
    try:
        return parse_date(args[key])
    except ValueError:
        raise ToolError(INVALID_REQUEST, f"Argument {key} must be a date in YYYY-MM-DD format, got {args[key]!r}.")


def get_progress(ctx, args):
    start, end = _date_arg(args, "from"), _date_arg(args, "to")
    if start and end and start > end:
        raise ToolError(INVALID_REQUEST, f"'from' ({start}) is after 'to' ({end}).")
    entries = [log for log in ctx.store.progress
               if log["student_id"] == ctx.student_id
               and (start is None or log["date"] >= start)
               and (end is None or log["date"] <= end)]
    entries.sort(key=lambda log: (log["date"], log["log_id"]))
    return {"entries": [
        {"log_id": e["log_id"], "student_id": e["student_id"], "date": e["date"].isoformat(), "text": e["text"]}
        for e in entries
    ]}
