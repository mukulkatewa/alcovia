"""The tool table and the dispatcher.

The dispatcher runs the same steps for every call, so no tool can skip them:
  1. authenticate the caller
  2. validate args against the tool's published schema
  3. resolve and authorize the student or session the call is about
  4. run the tool
Tool handlers receive only students and sessions the caller is allowed to use.
"""

from dataclasses import dataclass
from typing import Callable, Optional

from .auth import Caller, authenticate, authorize_session, authorize_student
from .errors import INVALID_REQUEST, NOT_FOUND, ToolError
from .schema import validate_args
from .store import Store
from .tools import actions, faq, read

COMMON = (
    " Times are ISO-8601 in IST (+05:30). Errors: 'forbidden' means this user may not see this data or the "
    "action is not allowed: tell the user and do not retry with other ids. 'not_found' means the id does not "
    "exist. 'invalid_request' means fix the arguments. 'needs_clarification' means ask the user the question "
    "in the message; do not guess."
)
STUDENT_ID = {
    "type": "string",
    "description": "Student id such as 'ST012', from list_students. May be omitted only if the user is linked "
                   "to exactly one student; otherwise you get needs_clarification.",
}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    handler: Callable
    scope: Optional[str] = None  # "student" or "session": what the dispatcher must authorize


@dataclass
class Context:
    store: Store
    caller: Caller
    student_id: Optional[str] = None
    session: Optional[dict] = None


def _schema(properties: dict, required=()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


TOOLS = [
    Tool(
        "list_students",
        "List the students the current user can act for: a teen sees only themselves, a parent sees their "
        "children, a coach sees their assigned students. Call this first to turn a name ('my son', 'Aarav') into "
        "a student_id. Returns student_id, name, grade, coach_id and status ('active' or 'paused'). If a name "
        "matches more than one student, ask the user which one. An empty list means no student this user can "
        "access has that name; never assume someone else's id." + COMMON,
        _schema({"name": {"type": "string", "maxLength": 100,
                          "description": "Optional part of a name, case-insensitive (e.g. 'zoya')."}}),
        read.list_students,
    ),
    Tool(
        "get_roadmap",
        "Get a student's roadmap: yearly goals, each broken into milestones with status ('done', 'in_progress', "
        "'not_started') and due_date. Use for 'what's left on the roadmap?' or 'what is she working on?'. "
        "'updated_at' is when the roadmap was last updated. A milestone with status 'unconfirmed' has a "
        "'status_note': newer records contradict the roadmap, so do not report it as done. not_found means the "
        "student has no roadmap yet; say so and do not invent goals." + COMMON,
        _schema({"student_id": STUDENT_ID}),
        read.get_roadmap,
        scope="student",
    ),
    Tool(
        "list_sessions",
        "List a student's mentor sessions, earliest first. status='upcoming' returns only sessions that are still "
        "going ahead (scheduled, in the future); use it for 'when is my next session?' and take the first item. "
        "status='past' returns sessions that have already started or finished. Omit status for everything, "
        "including cancelled sessions. Each session has session_id (needed for reschedule_session), mentor_name, "
        "start, duration_min, status and a family-facing summary (null if there is none). A status of "
        "'unconfirmed' means the time passed but the record was never updated. If a session has a 'note', pass "
        "that caveat on to the user." + COMMON,
        _schema({"student_id": STUDENT_ID,
                 "status": {"type": "string", "enum": ["upcoming", "past"],
                            "description": "Optional filter: 'upcoming' or 'past'. Omit for all sessions."}}),
        read.list_sessions,
        scope="student",
    ),
    Tool(
        "get_progress",
        "Get a student's dated progress entries, written by the coach after check-ins, earliest first. Use for "
        "'how is he doing?' or 'what happened this month?'. 'from' and 'to' are optional and inclusive. Resolve "
        "relative dates ('last month') yourself, using today's date. An empty list means nothing was logged in "
        "that period; say that instead of guessing." + COMMON,
        _schema({"student_id": STUDENT_ID,
                 "from": {"type": "string", "description": "Optional start date, YYYY-MM-DD, inclusive."},
                 "to": {"type": "string", "description": "Optional end date, YYYY-MM-DD, inclusive."}}),
        read.get_progress,
        scope="student",
    ),
    Tool(
        "search_faqs",
        "Search the programme FAQs (sessions, rescheduling rules, payments and refunds, breaks, the app, "
        "support). Pass the user's question in plain words. Results are best match first; answer from the first "
        "result and mention its updated_at date if the policy matters. Only current answers are returned; "
        "outdated versions are hidden. An empty list means the FAQs do not cover this: say you don't know and "
        "offer escalate_to_coach. Do not answer from memory." + COMMON,
        _schema({"query": {"type": "string", "minLength": 2, "maxLength": 300,
                           "description": "The question, e.g. 'how long is a mentor session'."}}, ["query"]),
        faq.search_faqs,
    ),
    Tool(
        "reschedule_session",
        "Move one upcoming session to a new date and time. This changes a real family's calendar, so call it "
        "only after the user has clearly confirmed the exact new date and time. Rules (any breach is refused "
        "and nothing changes): the session must be upcoming and scheduled; it must start at least 12 hours from "
        "now; the new time must be at least 12 hours ahead, between 08:00 and 21:00 IST, outside the winter "
        "break (30 Dec - 3 Jan), and must not clash with the student's or the mentor's other sessions; at most "
        "3 reschedules per student per calendar month. Get session_id from list_sessions. Returns the updated "
        "session. A 'forbidden' error names the rule that blocked it: explain it to the user and offer "
        "escalate_to_coach." + COMMON,
        _schema({"session_id": {"type": "string", "description": "Session id such as 'S005', from list_sessions."},
                 "new_datetime": {"type": "string",
                                  "description": "New start, ISO-8601 with offset, e.g. '2026-12-28T17:30:00+05:30'. "
                                                 "Without an offset it is read as IST."}},
                ["session_id", "new_datetime"]),
        actions.reschedule_session,
        scope="session",
    ),
    Tool(
        "escalate_to_coach",
        "Create a task for the student's coach when the user needs a human: a mentor change, a scheduling "
        "problem the tools can't fix, a concern about wellbeing or progress, billing, or a complaint that needs "
        "action. For teens and parents (coaches are refused). The coach is found automatically. The summary is "
        "what the coach will read, so make it complete: who asked, what they want, and any preferences. Sending "
        "the identical request again returns the existing task instead of opening a second one (marked "
        "duplicate: true). Returns task_id and coach_id." + COMMON,
        _schema({"student_id": STUDENT_ID,
                 "reason": {"type": "string", "minLength": 3, "maxLength": 50,
                            "examples": ["mentor_change", "scheduling", "academic_concern", "wellbeing",
                                         "billing", "complaint", "other"],
                            "description": "Short snake_case category. Prefer one of: mentor_change, scheduling, "
                                           "academic_concern, wellbeing, billing, complaint, other."},
                 "summary": {"type": "string", "minLength": 10, "maxLength": 2000,
                             "description": "A self-contained summary for the coach, 10-2000 characters."}},
                ["reason", "summary"]),
        actions.escalate_to_coach,
        scope="student",
    ),
    Tool(
        "log_feedback",
        "Record feedback or a complaint about the programme (a session, a workshop, a mentor, the app) in the "
        "user's own words. It is stored for the team and triggers no reply. If the user needs someone to act, "
        "use escalate_to_coach instead or as well. Sending identical feedback again returns the existing record "
        "(duplicate: true). Returns feedback_id." + COMMON,
        _schema({"student_id": STUDENT_ID,
                 "text": {"type": "string", "minLength": 3, "maxLength": 2000,
                          "description": "The feedback, close to the user's own words, 3-2000 characters."}},
                ["text"]),
        actions.log_feedback,
        scope="student",
    ),
]

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}


def describe_tools() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in TOOLS]


def call_tool(store: Store, name: str, body) -> dict:
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        raise ToolError(NOT_FOUND, f"Unknown tool {name!r}. Available: {', '.join(TOOLS_BY_NAME)}.")
    if not isinstance(body, dict):
        raise ToolError(INVALID_REQUEST, "The request body must be a JSON object with caller_id, role and args.")

    with store.lock:
        caller = authenticate(store, body.get("caller_id"), body.get("role"))
        args = validate_args(tool.schema, body.get("args") if body.get("args") is not None else {})
        ctx = Context(store, caller)
        if tool.scope == "student":
            ctx.student_id = authorize_student(store, caller, args.get("student_id"))
        elif tool.scope == "session":
            ctx.session = authorize_session(store, caller, args["session_id"])
            ctx.student_id = ctx.session["student_id"]
        return tool.handler(ctx, args)
