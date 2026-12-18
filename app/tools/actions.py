"""The three action tools. Every rule is checked before anything changes; a refused
action writes nothing. A successful action is committed to the action log."""

from datetime import timedelta

from ..clock import parse_datetime, to_ist_iso
from ..errors import FORBIDDEN, INVALID_REQUEST, NOT_FOUND, ToolError
from ..policy import (RESCHEDULE_NOTICE, RESCHEDULES_PER_MONTH, in_winter_break, overlaps,
                      within_session_hours)
from .read import session_status, session_view


def _commit(ctx, tool: str, args: dict, result: dict, **extra) -> None:
    store = ctx.store
    entry = {
        "seq": len(store.actions) + 1,
        "at": to_ist_iso(store.now),
        "tool": tool,
        "caller_id": ctx.caller.caller_id,
        "role": ctx.caller.role,
        "student_id": ctx.student_id,
        "args": args,
        **extra,
        "result": result,
    }
    store.commit(entry)


def _hours(delta: timedelta) -> str:
    return f"{delta.total_seconds() / 3600:.1f} hours"


# ---------- reschedule_session ----------

def reschedule_session(ctx, args):
    store, session = ctx.store, ctx.session
    sid, now = session["session_id"], store.now

    status = session_status(store, session)
    if status == "cancelled":
        raise ToolError(INVALID_REQUEST, f"Session {sid} was cancelled and cannot be rescheduled. "
                                         "To book a new session, escalate to the coach.")
    if status != "scheduled":
        raise ToolError(INVALID_REQUEST, f"Session {sid} is in the past (status: {status}) and cannot be "
                                         "rescheduled. Only upcoming scheduled sessions can be moved.")

    if session["start"] - now < RESCHEDULE_NOTICE:
        raise ToolError(FORBIDDEN, f"Session {sid} starts at {to_ist_iso(session['start'])}, only "
                                   f"{_hours(session['start'] - now)} from now. Sessions can only be rescheduled "
                                   "with at least 12 hours' notice. The user can contact their coach.")

    month = (now.year, now.month)
    used = sum(1 for a in store.actions_of("reschedule_session")
               if a["student_id"] == session["student_id"]
               and (parse_datetime(a["at"]).year, parse_datetime(a["at"]).month) == month)
    if used >= RESCHEDULES_PER_MONTH:
        raise ToolError(FORBIDDEN, f"{session['student_id']} has already rescheduled {used} sessions this month; "
                                   f"the limit is {RESCHEDULES_PER_MONTH}. Nothing was changed.")

    try:
        new_start = parse_datetime(args["new_datetime"])
    except ValueError:
        raise ToolError(INVALID_REQUEST, "new_datetime must be an ISO-8601 date and time, for example "
                                         "2026-12-28T17:30:00+05:30. Resolve words like 'Thursday' to a date first.")
    shown = to_ist_iso(new_start)
    if new_start == session["start"]:
        raise ToolError(INVALID_REQUEST, f"Session {sid} is already at {shown}; nothing to change.")
    if new_start <= now:
        raise ToolError(INVALID_REQUEST, f"The new time {shown} is in the past (now is {to_ist_iso(now)}).")
    if new_start - now < RESCHEDULE_NOTICE:
        raise ToolError(FORBIDDEN, f"The new time {shown} is less than 12 hours from now. Choose a time at "
                                   "least 12 hours ahead.")
    if in_winter_break(new_start):
        raise ToolError(FORBIDDEN, f"{shown} is in the winter break (30 Dec - 3 Jan), when no sessions "
                                   "are held. Choose another date.")
    if not within_session_hours(new_start):
        raise ToolError(FORBIDDEN, f"{shown} is outside session hours. Sessions start between 08:00 and "
                                   "21:00 IST.")

    for other in store.sessions.values():
        if other["session_id"] == sid or other["status"] != "scheduled":
            continue
        if not overlaps(new_start, session["duration_min"], other["start"], other["duration_min"]):
            continue
        if other["student_id"] == session["student_id"]:
            raise ToolError(FORBIDDEN, f"{shown} overlaps the student's other session {other['session_id']} at "
                                       f"{to_ist_iso(other['start'])}. Choose another time.")
        if session["mentor_id"] and other["mentor_id"] == session["mentor_id"]:
            raise ToolError(FORBIDDEN, f"The mentor ({session['mentor_name']}) already has a session at "
                                       f"{to_ist_iso(other['start'])}, which overlaps {shown}. Choose another time.")

    previous = to_ist_iso(session["start"])
    moved = dict(session, start=new_start)
    result = {"session": session_view(store, moved)}
    _commit(ctx, "reschedule_session", {"session_id": sid, "new_datetime": shown}, result,
            previous_start=previous)
    return result


# ---------- escalate_to_coach / log_feedback ----------

def _created(ctx, tool: str) -> list[dict]:
    """Actions of this kind that created a record (repeats of an earlier call excluded)."""
    return [a for a in ctx.store.actions_of(tool) if "duplicate_of" not in a]


def _repeat_of(ctx, tool: str, args: dict):
    """The earlier record if this exact caller already sent this exact request."""
    for action in _created(ctx, tool):
        if (action["caller_id"] == ctx.caller.caller_id and action["student_id"] == ctx.student_id
                and action["args"] == args):
            return action
    return None


def _create_once(ctx, tool: str, args: dict, build_result) -> dict:
    """Create a record, or, if this request repeats an earlier one, return that record.

    Every successful call is still logged; a repeat is logged with duplicate_of, so
    a retrying model cannot open a second task for the same request.
    """
    earlier = _repeat_of(ctx, tool, args)
    if earlier:
        result = dict(earlier["result"], duplicate=True)
        _commit(ctx, tool, args, result, duplicate_of=earlier["seq"])
        return result
    result = build_result(len(_created(ctx, tool)) + 1)
    _commit(ctx, tool, args, result)
    return result


def escalate_to_coach(ctx, args):
    if ctx.caller.role == "coach":
        raise ToolError(FORBIDDEN, "Coaches cannot escalate to themselves. This tool is for teens and parents "
                                   "who need their coach's attention.")
    coach_id = ctx.store.students[ctx.student_id]["coach_id"]
    if not coach_id:
        raise ToolError(NOT_FOUND, f"{ctx.student_id} has no assigned coach, so no task can be created.")
    clean = {"student_id": ctx.student_id, "reason": args["reason"].strip(), "summary": args["summary"].strip()}
    return _create_once(ctx, "escalate_to_coach", clean, lambda n: {"task": {
        "task_id": f"T-{n:04d}", "student_id": ctx.student_id, "coach_id": coach_id, "reason": clean["reason"]}})


def log_feedback(ctx, args):
    clean = {"student_id": ctx.student_id, "text": args["text"].strip()}
    return _create_once(ctx, "log_feedback", clean, lambda n: {"feedback": {
        "feedback_id": f"FB-{n:04d}", "student_id": ctx.student_id}})
