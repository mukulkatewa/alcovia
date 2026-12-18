"""Non-negotiable 2: no wrong answer presented as right.

One test per problem found in the data (README, "What I found in the data").
"""

import pytest

from conftest import data, error


def sessions(call, caller, student, status=None):
    args = {"student_id": student} if status is None else {"student_id": student, "status": status}
    return data(call("list_sessions", caller, **args))["sessions"]


# ---------- sessions ----------

def test_duplicate_session_record_is_returned_once(call):
    ids = [s["session_id"] for s in sessions(call, "P012", "ST012")]
    assert ids.count("S057") == 1
    assert ids == ["S058", "S059", "S057", "S060"]


def test_utc_session_time_is_normalised_and_counts_as_upcoming(call):
    # S007 is stored as 06:00Z = 11:30 IST today; "now" is 10:00 IST.
    upcoming = sessions(call, "P008", "ST007", "upcoming")
    assert [(s["session_id"], s["start"]) for s in upcoming] == [
        ("S007", "2026-12-21T11:30:00+05:30"), ("S040", "2026-12-29T18:00:00+05:30")]


def test_utc_session_in_the_past_is_past(call):
    # S008 is 12:30Z on 20 Dec = 18:00 IST yesterday.
    past = sessions(call, "P010", "ST010", "past")
    assert past[-1]["session_id"] == "S008" and past[-1]["start"] == "2026-12-20T18:00:00+05:30"
    assert "S008" not in [s["session_id"] for s in sessions(call, "P010", "ST010", "upcoming")]


def test_past_session_still_marked_scheduled_is_not_upcoming_and_not_claimed_scheduled(call):
    # S006 (15 Dec) was never updated in the sheet.
    assert "S006" not in [s["session_id"] for s in sessions(call, "P002", "ST002", "upcoming")]
    s006 = next(s for s in sessions(call, "P002", "ST002", "past") if s["session_id"] == "S006")
    assert s006["status"] == "unconfirmed"
    assert "not confirmed" in s006["note"]


def test_cancelled_session_is_not_upcoming_but_is_listed_without_a_filter(call):
    assert [s["session_id"] for s in sessions(call, "P005", "ST004", "upcoming")] == ["S028"]
    everything = {s["session_id"]: s["status"] for s in sessions(call, "P005", "ST004")}
    assert everything["S009"] == "cancelled"


def test_empty_or_null_summary_is_null(call):
    s011 = next(s for s in sessions(call, "P009", "ST009") if s["session_id"] == "S011")
    assert s011["summary"] is None
    assert all(s["summary"] is None for s in sessions(call, "P009", "ST009", "upcoming"))


def test_session_booked_inside_the_winter_break_carries_a_warning(call):
    (s068,) = sessions(call, "P015", "ST015", "upcoming")
    assert s068["session_id"] == "S068" and s068["start"].startswith("2027-01-03")
    assert "winter break" in s068["note"]


def test_ordinary_sessions_have_exactly_the_documented_fields(call):
    for s in sessions(call, "P001", "ST001"):
        assert set(s) == {"session_id", "student_id", "type", "mentor_name", "start",
                          "duration_min", "status", "summary"}


def test_sessions_are_sorted_by_actual_time_across_timezones(call, store):
    for student in store.students:
        caller = student  # teen
        starts = [s["start"] for s in sessions(call, caller, student)]
        assert starts == sorted(starts)


def test_past_and_upcoming_partition_all_non_cancelled_sessions(call, store):
    for student in store.students:
        every = {s["session_id"] for s in sessions(call, student, student) if s["status"] != "cancelled"}
        past = {s["session_id"] for s in sessions(call, student, student, "past")}
        upcoming = {s["session_id"] for s in sessions(call, student, student, "upcoming")}
        assert past.isdisjoint(upcoming)
        assert every <= past | upcoming


def test_invalid_session_status_filter_is_rejected(call):
    error(call("list_sessions", "P001", student_id="ST001", status="scheduled"), "invalid_request")


# ---------- progress logs ----------

def test_day_first_dates_are_read_as_day_first_and_returned_as_iso(call):
    entries = data(call("get_progress", "P002", student_id="ST002"))["entries"]
    dates = {e["log_id"]: e["date"] for e in entries}
    assert dates["L006"] == "2026-12-17"  # stored as 17/12/2026
    assert [e["date"] for e in entries] == sorted(e["date"] for e in entries)


def test_day_first_dates_are_not_dropped_by_a_date_range(call):
    # L023 is stored as 07/12/2026 (7 Dec), L042 as 09/11/2026 (9 Nov, not 11 Sep).
    december = data(call("get_progress", "P004", student_id="ST006", **{"from": "2026-12-01", "to": "2026-12-31"}))
    assert [e["log_id"] for e in december["entries"]] == ["L023"]
    november = data(call("get_progress", "P011", student_id="ST011", **{"from": "2026-11-09", "to": "2026-11-09"}))
    assert [e["log_id"] for e in november["entries"]] == ["L042"]
    september = data(call("get_progress", "P011", student_id="ST011", **{"from": "2026-09-01", "to": "2026-09-30"}))
    assert september["entries"] == []


def test_lowercase_student_id_in_logs_still_belongs_to_the_student(call):
    entries = data(call("get_progress", "P003", student_id="ST003"))["entries"]
    assert [e["log_id"] for e in entries] == ["L010", "L009", "L011", "L012"]
    assert all(e["student_id"] == "ST003" for e in entries)


def test_progress_range_is_inclusive_on_both_ends(call):
    entries = data(call("get_progress", "P012", student_id="ST012", **{"from": "2026-11-06", "to": "2026-12-17"}))
    assert [e["log_id"] for e in entries["entries"]] == ["L045", "L046", "L047", "L048"]


def test_progress_entries_have_exactly_the_documented_fields(call):
    for e in data(call("get_progress", "C01", student_id="ST001"))["entries"]:
        assert set(e) == {"log_id", "student_id", "date", "text"}


@pytest.mark.parametrize("args", [
    {"from": "17/12/2026"}, {"to": "2026-13-01"}, {"from": "yesterday"}, {"from": "2026-12-01T00:00:00"},
])
def test_badly_formatted_progress_dates_are_rejected(call, args):
    error(call("get_progress", "P001", student_id="ST001", **args), "invalid_request")


def test_from_after_to_is_rejected(call):
    error(call("get_progress", "P001", student_id="ST001", **{"from": "2026-12-10", "to": "2026-12-01"}),
          "invalid_request")


def test_student_with_no_progress_gets_an_empty_list_not_an_error(call):
    assert data(call("get_progress", "P015", student_id="ST015"))["entries"] == []


# ---------- roadmaps ----------

def test_roadmap_milestone_contradicted_by_a_newer_log_is_not_reported_as_done(call):
    # Roadmap (updated 1 Dec) says "Build the first prototype" is done;
    # log L057 (18 Dec) says it is still pending.
    roadmap = data(call("get_roadmap", "P002", student_id="ST002"))
    milestones = {m["milestone_id"]: m for g in roadmap["goals"] for m in g["milestones"]}
    disputed = milestones["ST002-G1-M2"]
    assert disputed["status"] == "unconfirmed"
    assert "2026-12-18" in disputed["status_note"] and "still pending" in disputed["status_note"]
    # Nothing else on the roadmap is touched.
    assert milestones["ST002-G1-M1"]["status"] == "done"
    assert milestones["ST002-G2-M2"]["status"] == "done"
    assert sum("status_note" in m for m in milestones.values()) == 1


def test_student_without_a_roadmap_gets_not_found_not_an_empty_roadmap(call):
    message = error(call("get_roadmap", "P015", student_id="ST015"), "not_found")
    assert "no roadmap" in message


def test_every_other_student_has_a_roadmap_with_the_documented_shape(call, store):
    for student in sorted(set(store.students) - {"ST015"}):
        roadmap = data(call("get_roadmap", student, student_id=student))
        assert set(roadmap) == {"student_id", "updated_at", "goals"}
        assert roadmap["goals"]


# ---------- students ----------

def test_messy_name_is_cleaned_and_searchable(call):
    students = data(call("list_students", "C02", name="KHANNA"))["students"]
    assert students == [{"student_id": "ST011", "name": "Aarav Khanna", "grade": 11,
                         "coach_id": "C02", "status": "active"}]


def test_name_filter_returns_every_match_so_the_model_can_ask(call):
    ids = [s["student_id"] for s in data(call("list_students", "C02", name="aarav"))["students"]]
    assert ids == ["ST003", "ST011"]


def test_name_filter_handles_apostrophes_and_partial_names(call):
    assert data(call("list_students", "C02", name="d'souza"))["students"][0]["student_id"] == "ST014"
    assert data(call("list_students", "P004", name="sethi"))["students"].__len__() == 2
    assert data(call("list_students", "P004", name="anaya sethi"))["students"][0]["student_id"] == "ST006"


def test_paused_student_is_visible_with_status(call):
    (student,) = data(call("list_students", "P013"))["students"]
    assert student["status"] == "paused"
