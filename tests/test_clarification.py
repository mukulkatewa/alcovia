"""When the request is ambiguous, the tool asks instead of guessing."""

import pytest

from conftest import data, error


@pytest.mark.parametrize("tool", ["get_roadmap", "list_sessions", "get_progress"])
def test_parent_of_two_must_say_which_child(call, tool):
    message = error(call(tool, "P004"), "needs_clarification")
    assert "ST005 (Kabir Sethi)" in message and "ST006 (Anaya Sethi)" in message


@pytest.mark.parametrize("tool", ["get_roadmap", "list_sessions", "get_progress"])
def test_coach_must_say_which_student(call, tool):
    error(call(tool, "C01"), "needs_clarification")


@pytest.mark.parametrize("caller, student", [("P001", "ST001"), ("ST007", "ST007"), ("P006", "ST008")])
def test_caller_with_a_single_student_does_not_need_to_name_them(call, caller, student):
    assert data(call("get_roadmap", caller))["student_id"] == student
    assert all(s["student_id"] == student for s in data(call("list_sessions", caller))["sessions"])


def test_explicit_null_optional_arguments_are_treated_as_omitted(call):
    sessions = data(call("list_sessions", "P001", student_id="ST001", status=None))["sessions"]
    assert len(sessions) == 5
    entries = data(call("get_progress", "P001", student_id="ST001", **{"from": None, "to": None}))["entries"]
    assert len(entries) == 4


def test_clarification_never_lists_students_outside_the_callers_reach(call):
    message = error(call("get_roadmap", "C01"), "needs_clarification")
    for other in ("ST003", "ST004", "ST006", "ST007"):
        assert other not in message
