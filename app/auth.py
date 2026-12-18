"""Who is calling, and which students they may act for. Every access rule lives here.

  teen   -> only themselves
  parent -> children linked to them
  coach  -> students assigned to them

A link counts only if both sides of the data agree (for example, the parent lists
the student AND the student lists the parent). If the files ever drift apart,
access fails closed.
"""

from dataclasses import dataclass

from .errors import FORBIDDEN, INVALID_REQUEST, NEEDS_CLARIFICATION, NOT_FOUND, ToolError
from .store import Store, norm_id

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    caller_id: str
    role: str
    student_ids: frozenset


def authenticate(store: Store, caller_id, role) -> Caller:
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError(INVALID_REQUEST, "caller_id is required and must be a non-empty string.")
    if not isinstance(role, str) or not role.strip():
        raise ToolError(INVALID_REQUEST, "role is required and must be one of: teen, parent, coach.")
    cid = caller_id.strip()
    if role not in ROLES:
        raise ToolError(FORBIDDEN, f"Unknown role {role!r}. Only teen, parent and coach callers are allowed.")

    if role == "teen" and cid in store.students:
        students = {cid}
    elif role == "parent" and cid in store.parents:
        students = {s for s in store.parents[cid]
                    if s in store.students and cid in store.students[s]["parent_ids"]}
    elif role == "coach" and cid in store.coaches:
        students = {s for s in store.coaches[cid]
                    if s in store.students and store.students[s]["coach_id"] == cid}
    else:
        raise ToolError(FORBIDDEN, f"Caller {cid!r} is not a known {role}. The request is refused.")
    return Caller(cid, role, frozenset(students))


def _describe(store: Store, student_ids) -> str:
    return ", ".join(f"{s} ({store.students[s]['name']})" for s in sorted(student_ids))


def authorize_student(store: Store, caller: Caller, student_id) -> str:
    """Return the canonical student_id the caller may act for, or raise.

    If student_id is omitted, use the caller's only student; if they have
    several, ask which one instead of guessing.
    """
    if student_id is None:
        if len(caller.student_ids) == 1:
            return next(iter(caller.student_ids))
        if not caller.student_ids:
            raise ToolError(FORBIDDEN, "This caller is not linked to any student.")
        raise ToolError(
            NEEDS_CLARIFICATION,
            "student_id is required because this caller can act for more than one student: "
            f"{_describe(store, caller.student_ids)}. Ask the user which student they mean.",
        )
    sid = norm_id(student_id)
    if sid not in store.students:
        raise ToolError(NOT_FOUND, f"No student with id {sid!r}. Use list_students to see valid ids.")
    if sid not in caller.student_ids:
        raise ToolError(FORBIDDEN, f"This caller is not allowed to see or act for student {sid}.")
    return sid


def authorize_session(store: Store, caller: Caller, session_id) -> dict:
    sid = norm_id(session_id)
    session = store.sessions.get(sid)
    if session is None:
        raise ToolError(NOT_FOUND, f"No session with id {sid!r}. Use list_sessions to see valid ids.")
    if session["student_id"] not in caller.student_ids:
        raise ToolError(FORBIDDEN, f"This caller is not allowed to see or act on session {sid}.")
    return session
