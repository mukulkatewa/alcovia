"""search_faqs: keyword ranking with stemming and a small synonym list.

Rules:
  * Only FAQs the caller may read are searched. Internal FAQs are for coaches only.
  * Superseded duplicates were already removed when the data was loaded.
  * A result must clear a relevance bar. Returning a weak match would present a
    guess as an answer, so an unanswerable query returns an empty list.
"""

import math
import re

STOPWORDS = set("""
a an the is are am was were be been do does did done i im i'm my me mine we our us you your yours he she
his her they them their it its this that these those can could would should will shall may might must
how what when where which who whom why to of in on for at by from with and or if any there here get got
go about please tell know want need much many some more most also just than then so as into up out over
after before day days week weeks month months year years time times son daughter child childs children kid kids happen happens happened
during back rule rules policy policies way ways allowed allow possible okay ok like still really exactly
""".split())

SYNONYMS = {
    "reschedule": "reschedule move shift postpone prepone rebook rearrange",
    "session": "session class meeting lesson appointment",
    "long": "long duration length",
    "refund": "refund refunds reimburse reimbursement money",
    "payment": "payment pay paying instalment instalments installment installments emi upi card",
    "fee": "fee fees",
    # No FAQ states a price. Keeping these apart from "payment" means "how much does
    # it cost?" returns nothing instead of the payment-methods FAQ.
    "price": "price prices cost costs charge charges",
    "discount": "discount offer concession rebate",
    "sibling": "sibling siblings brother sister",
    "pause": "pause freeze hold suspend defer",
    "break": "break holiday holidays vacation christmas december january",
    "coach": "coach counsellor counselor",
    "contact": "contact reach message talk speak",
    "app": "app download install android ios",
    "certificate": "certificate certification diploma",
    "workshop": "workshop workshops seminar masterclass",
    "university": "university universities college colleges admission admissions application applications",
    "privacy": "privacy private data protect protected safe secure security confidential",
    "visible": "visible see view access",
    "support": "support helpline whatsapp",
    "hours": "hours timings",
    "progress": "progress performance",
    "track": "track tracked tracking monitor monitored",
    "roadmap": "roadmap plan",
    "miss": "miss missed misses absent skip skipped",
    "programme": "programme program course",
}

QUESTION_WEIGHT = 3.0
ANSWER_WEIGHT = 1.0
MIN_RELEVANCE = 0.35   # share of the query's weight that a result must match
# A query word that no visible FAQ uses is a strong sign the topic is not covered
# ("retention discount" must not return the sibling discount), so it weighs double.
UNKNOWN_TERM_FACTOR = 2.0
RELATIVE_CUTOFF = 0.5  # drop results scoring below half of the best one
MAX_RESULTS = 5


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


_CANON = {_stem(w): _stem(canon) for canon, words in SYNONYMS.items() for w in words.split()}


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))
    out = []
    for word in words:
        stem = _stem(word)
        if word in STOPWORDS or stem in STOPWORDS or word.isdigit():
            continue
        out.append(_CANON.get(stem, stem))
    return out


def search(faqs: list[dict], query: str, is_coach: bool) -> list[dict]:
    visible = [f for f in faqs if f["audience"] == "all" or (is_coach and f["audience"] == "internal")]
    docs = [(f, set(tokens(f["question"])), set(tokens(f["answer"] + " " + f["category"]))) for f in visible]
    terms = set(tokens(query))
    if not terms or not docs:
        return []

    total = len(docs)
    df = {t: sum(1 for _, q, a in docs if t in q or t in a) for t in terms}
    unknown_idf = UNKNOWN_TERM_FACTOR * math.log(1 + total)
    idf = {t: math.log(1 + total / df[t]) if df[t] else unknown_idf for t in terms}
    best_possible = sum(QUESTION_WEIGHT * idf[t] for t in terms)

    scored = []
    for faq, q_terms, a_terms in docs:
        score = sum(idf[t] * (QUESTION_WEIGHT if t in q_terms else ANSWER_WEIGHT if t in a_terms else 0)
                    for t in terms)
        relevance = score / best_possible
        if relevance >= MIN_RELEVANCE:
            scored.append((relevance, faq))
    if not scored:
        return []
    scored.sort(key=lambda pair: (-pair[0], pair[1]["faq_id"]))
    top = scored[0][0]
    return [
        {k: faq[k] for k in ("faq_id", "question", "answer", "updated_at")}
        for relevance, faq in scored[:MAX_RESULTS]
        if relevance >= top * RELATIVE_CUTOFF
    ]


def search_faqs(ctx, args):
    query = args["query"].strip()
    return {"results": search(ctx.store.faqs, query, ctx.caller.role == "coach")}
