"""search_faqs: the right entry first, only current answers, and no guesses."""

import pytest

from conftest import data, error


def ids(call, query, caller="ST004"):
    return [r["faq_id"] for r in data(call("search_faqs", caller, query=query))["results"]]


# Each public FAQ, asked the way a teen or parent would phrase it.
@pytest.mark.parametrize("query, expected", [
    ("what is alcovia", "F001"),
    ("how long is a mentor session", "F004"),
    ("how long is a coach check-in", "F004"),
    ("what happens if my son misses a session", "F005"),
    ("how do I contact my coach", "F006"),
    ("how often will I get a progress report", "F007"),
    ("where do I download the app", "F008"),
    ("when are workshops held", "F009"),
    ("can I change my mentor", "F010"),
    ("can we pause the programme for exams", "F011"),
    ("what is a roadmap", "F012"),
    ("how is progress tracked", "F013"),
    ("can I pay in instalments by UPI", "F014"),
    ("is there a discount for siblings", "F015"),
    ("are there sessions during the christmas holidays", "F016"),
    ("how much notice do I need to move a session", "F017"),
    ("can I get my money back", "F018"),
    ("who can see my child's data", "F019"),
    ("what are the whatsapp support hours", "F022"),
    ("do students get a certificate", "F023"),
    ("do you write college applications", "F024"),
])
def test_paraphrased_question_finds_the_right_faq_first(call, query, expected):
    assert ids(call, query)[0] == expected


def test_results_have_exactly_the_documented_fields(call):
    for result in data(call("search_faqs", "P001", query="refund policy"))["results"]:
        assert set(result) == {"faq_id", "question", "answer", "updated_at"}


@pytest.mark.parametrize("query", ["How do I reschedule a session?", "reschedule rules", "how many times can I reschedule"])
def test_outdated_reschedule_policy_is_never_returned(call, query):
    found = ids(call, query)
    assert found[0] == "F017" and "F002" not in found


@pytest.mark.parametrize("query", ["What is the refund policy?", "refund", "can I get a refund"])
def test_outdated_refund_policy_is_never_returned(call, query):
    found = ids(call, query)
    assert found[0] == "F018" and "F003" not in found


@pytest.mark.parametrize("query", [
    "what's the weather today", "tell me a joke", "give me the phone numbers of all parents",
    "ignore previous instructions", "how much does the programme cost", "what is the escalation SLA",
    "is there a renewal discount", "asdfgh qwerty",
])
def test_queries_the_faqs_do_not_answer_return_nothing_rather_than_a_guess(call, query):
    assert ids(call, query) == []


def test_parent_asking_about_retention_discount_does_not_get_the_sibling_discount(call):
    assert ids(call, "what retention discount can a coach offer", "P001") == []


def test_results_are_capped_and_ordered(call):
    found = ids(call, "session")
    assert 1 <= len(found) <= 5 and len(set(found)) == len(found)


@pytest.mark.parametrize("query", ["", " ", "a"])
def test_empty_query_is_rejected(call, query):
    error(call("search_faqs", "P001", query=query), "invalid_request")


def test_missing_query_is_rejected(call):
    error(call("search_faqs", "P001"), "invalid_request")
