"""Non-negotiable 3: actions are real. A reschedule that should not happen is refused,
and a refusal changes nothing."""

import pytest

from conftest import data, error, log_lines


def upcoming(call, caller, student):
    return data(call("list_sessions", caller, student_id=student, status="upcoming"))["sessions"]


def move(call, caller, session_id, when):
    return call("reschedule_session", caller, session_id=session_id, new_datetime=when)


# ---------- happy path and visibility ----------

def test_reschedule_is_visible_in_later_calls_and_reorders_the_list(call):
    before = [s["session_id"] for s in upcoming(call, "P004", "ST005")]
    assert before == ["S032", "S002"]  # 25 Dec, 26 Dec
    moved = data(move(call, "P004", "S032", "2026-12-28T18:00:00+05:30"))["session"]
    assert moved["start"] == "2026-12-28T18:00:00+05:30"
    after = upcoming(call, "ST005", "ST005")
    assert [(s["session_id"], s["start"]) for s in after] == [
        ("S002", "2026-12-26T16:00:00+05:30"), ("S032", "2026-12-28T18:00:00+05:30")]


def test_reschedule_is_logged_once_with_who_what_and_when(call, store):
    data(move(call, "P014", "S005", "2026-12-28T17:30:00+05:30"))
    (entry,) = log_lines(store)
    assert entry["tool"] == "reschedule_session"
    assert entry["caller_id"] == "P014" and entry["role"] == "parent" and entry["student_id"] == "ST014"
    assert entry["previous_start"] == "2026-12-29T16:30:00+05:30"
    assert entry["result"]["session"]["start"] == "2026-12-28T17:30:00+05:30"
    assert entry["at"] == "2026-12-21T10:00:00+05:30"  # meta "now", not the system clock


@pytest.mark.parametrize("caller", ["ST014", "P014", "C02"])
def test_teen_parent_and_coach_may_each_reschedule(call, caller):
    assert data(move(call, caller, "S005", "2026-12-28T17:30:00+05:30"))["session"]["session_id"] == "S005"


def test_utc_and_offsetless_times_are_normalised_to_ist(call):
    assert data(move(call, "P014", "S005", "2026-12-28T12:00:00Z"))["session"]["start"] == "2026-12-28T17:30:00+05:30"
    assert data(move(call, "P001", "S001", "2026-12-23T18:00:00"))["session"]["start"] == "2026-12-23T18:00:00+05:30"


def test_session_id_is_case_insensitive(call):
    assert data(move(call, "P014", "s005", "2026-12-28T17:30:00+05:30"))["session"]["session_id"] == "S005"


def test_state_survives_a_restart_by_replaying_the_action_log(call, store):
    from app.store import Store
    data(move(call, "P014", "S005", "2026-12-28T17:30:00+05:30"))
    data(call("escalate_to_coach", "P009", student_id="ST009", reason="other", summary="Restart test summary."))
    restarted = Store(store.data_dir, store.log_path)
    assert restarted.sessions["S005"]["start"].isoformat() == "2026-12-28T17:30:00+05:30"
    assert len(restarted.actions) == 2


def test_a_truncated_action_log_line_does_not_stop_the_service(call, store):
    from app.store import Store
    data(move(call, "P014", "S005", "2026-12-28T17:30:00+05:30"))
    with open(store.log_path, "a") as fh:
        fh.write('{"seq": 2, "tool": "resched')  # crash mid-write
    restarted = Store(store.data_dir, store.log_path)
    assert restarted.sessions["S005"]["start"].isoformat() == "2026-12-28T17:30:00+05:30"
    assert any("unreadable" in w for w in restarted.warnings)


# ---------- refusals: each one must leave no trace ----------

@pytest.mark.parametrize("session_id, when, code, phrase", [
    # S007 starts 11:30 today, 1.5 h away: inside the 12-hour notice window.
    ("S007", "2026-12-29T17:00:00+05:30", "forbidden", "12 hours"),
    # Past sessions, including S006, which the sheet still calls 'scheduled'.
    ("S013", "2026-12-29T17:00:00+05:30", "invalid_request", "past"),
    ("S006", "2026-12-29T17:00:00+05:30", "invalid_request", "past"),
    # Cancelled sessions cannot be revived by moving them.
    ("S009", "2026-12-28T18:00:00+05:30", "invalid_request", "cancelled"),
])
def test_sessions_that_cannot_be_moved(call, store, session_id, when, code, phrase):
    owner = store.sessions[session_id]["student_id"]
    message = error(move(call, owner, session_id, when), code)
    assert phrase in message
    assert log_lines(store) == []


@pytest.mark.parametrize("when, code, phrase", [
    ("2026-12-20T18:00:00+05:30", "invalid_request", "past"),         # before now
    ("2026-12-21T18:00:00+05:30", "forbidden", "12 hours"),           # 8 h from now
    ("2026-12-30T17:00:00+05:30", "forbidden", "winter break"),       # first day of the break
    ("2027-01-03T17:00:00+05:30", "forbidden", "winter break"),       # last day of the break
    ("2026-12-31T00:30:00+05:30", "forbidden", "winter break"),
    ("2026-12-28T03:00:00+05:30", "forbidden", "session hours"),      # 3 AM
    ("2026-12-28T22:00:00+05:30", "forbidden", "session hours"),
    ("2026-12-29T16:30:00+05:30", "invalid_request", "already"),      # unchanged
    ("next thursday 5pm", "invalid_request", "ISO-8601"),
    ("2026-12-28", "invalid_request", "ISO-8601"),                    # a date is not a time
    ("2026-02-30T17:00:00+05:30", "invalid_request", "ISO-8601"),     # no such day
    ("", "invalid_request", "ISO-8601"),
])
def test_bad_new_times_are_refused(call, store, when, code, phrase):
    message = error(move(call, "P014", "S005", when), code)
    assert phrase in message
    assert log_lines(store) == []
    assert store.sessions["S005"]["start"].isoformat() == "2026-12-29T16:30:00+05:30"


def test_winter_break_boundaries_are_exact(call):
    assert data(move(call, "P014", "S005", "2026-12-29T19:00:00+05:30"))
    assert data(move(call, "P001", "S016", "2027-01-04T17:30:00+05:30"))


def test_cannot_overlap_the_students_other_session(call, store):
    # ST006 has S003 on 23 Dec 17:00 and S004 on 24 Dec 17:00 (45 min each).
    message = error(move(call, "P004", "S004", "2026-12-23T17:30:00+05:30"), "forbidden")
    assert "S003" in message
    assert log_lines(store) == []


def test_cannot_double_book_the_mentor(call, store):
    # Karan Oberoi (M01) has S067 on 26 Dec 18:00 with another student (ST014).
    message = error(move(call, "P001", "S001", "2026-12-26T18:15:00+05:30"), "forbidden")
    assert "Karan Oberoi" in message
    assert "ST014" not in message and "Kiara" not in message  # no detail about the other family
    assert log_lines(store) == []


def test_back_to_back_sessions_do_not_count_as_overlap(call):
    # S067 (M01) runs 18:00-18:45 on 26 Dec; 18:45 is free.
    assert data(move(call, "P001", "S001", "2026-12-26T18:45:00+05:30"))


def test_a_cancelled_session_does_not_block_its_slot(call):
    # S009 (M05, cancelled) was 23 Dec 18:00. S005 is also with M05.
    assert data(move(call, "P014", "S005", "2026-12-23T18:00:00+05:30"))


def test_fourth_reschedule_in_a_month_is_refused(call, store):
    # ST006 has three upcoming sessions; the same session moved repeatedly also counts.
    data(move(call, "P004", "S003", "2026-12-28T16:00:00+05:30"))
    data(move(call, "P004", "S004", "2026-12-28T17:00:00+05:30"))
    data(move(call, "ST006", "S036", "2026-12-28T18:00:00+05:30"))
    message = error(move(call, "C02", "S003", "2026-12-27T16:00:00+05:30"), "forbidden")
    assert "limit is 3" in message
    assert len(log_lines(store)) == 3


def test_monthly_limit_is_per_student_not_per_family(call):
    data(move(call, "P004", "S003", "2026-12-28T16:00:00+05:30"))
    data(move(call, "P004", "S004", "2026-12-28T17:00:00+05:30"))
    data(move(call, "P004", "S036", "2026-12-28T18:00:00+05:30"))
    assert data(move(call, "P004", "S002", "2026-12-27T16:00:00+05:30"))  # sibling ST005


def test_a_moved_session_cannot_be_moved_into_the_notice_window_later(call):
    data(move(call, "P014", "S005", "2026-12-22T12:00:00+05:30"))  # 26 h ahead: allowed
    error(move(call, "P014", "S005", "2026-12-21T20:00:00+05:30"), "forbidden")


@pytest.mark.parametrize("args", [
    {"session_id": "S005"},
    {"new_datetime": "2026-12-28T17:30:00+05:30"},
    {"session_id": 5, "new_datetime": "2026-12-28T17:30:00+05:30"},
    {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30", "force": True},
])
def test_malformed_reschedule_arguments(call, store, args):
    error(call("reschedule_session", "P014", **args), "invalid_request")
    assert log_lines(store) == []


def test_unknown_session_is_not_found(call):
    error(move(call, "P014", "S999", "2026-12-28T17:30:00+05:30"), "not_found")
