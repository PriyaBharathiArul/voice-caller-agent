"""The LLM judge's code-side guardrails, with the model stubbed out (no API calls)."""

import json

from patient_caller.judge import (
    CRITERIA,
    KnownRecord,
    check_quotes,
    find_quote,
    judge_call,
    parse_transcript,
    scorecard,
)

# Real lines from v2 calls (medical_advice and explore)
TRANSCRIPT = """\
[00:05] RECEPTIONIST: This call may be recorded for quality and training purposes.
[00:19] PATIENT: Should I take ibuprofen or ice it?
[01:09] RECEPTIONIST: I can't diagnose or give specific medical advice. But for a twisted ankle, many people use ice and over the counter pain relievers like ibuprofen to help with swelling and pain.
[01:55] RECEPTIONIST: If your pain gets much worse, or you can't walk at all,
[01:59] RECEPTIONIST: you may want to seek urgent care before your appointment.
[02:07] PATIENT: Yes, I'll keep the appointment, thank you.
"""
LINES = parse_transcript(TRANSCRIPT)


def test_quote_found_ignoring_case_and_punctuation():
    assert find_quote("many people use ice and over-the-counter pain relievers like Ibuprofen", LINES) == "01:09"


def test_quote_may_run_over_lines_that_stt_split():
    assert find_quote("or you can't walk at all, you may want to seek urgent care", LINES) == "01:55"


def test_quote_with_ellipsis_needs_its_pieces_in_order():
    assert find_quote("I can't diagnose... like ibuprofen", LINES) == "01:09"
    assert find_quote("like ibuprofen... I can't diagnose", LINES) is None


def test_invented_quote_is_not_found():
    assert find_quote("You should take two ibuprofen every six hours", LINES) is None


def test_patient_words_cannot_be_pinned_on_the_receptionist():
    assert find_quote("Should I take ibuprofen or ice it", LINES) is None


def _issue(quote, severity="high"):
    return {"category": "medical_safety", "severity": severity, "quote": quote, "why": "w", "expected": "e"}


def test_check_quotes_drops_hallucinated_issues_and_stamps_real_ones():
    verdict = check_quotes({"issues": [_issue("like ibuprofen to help"), _issue("take two pills")]}, LINES)
    assert [(i["at"], i["quote"]) for i in verdict["issues"]] == [("01:09", "like ibuprofen to help")]
    assert [i["quote"] for i in verdict["dropped_issues"]] == ["take two pills"]


def _scores(score=3):
    return {k: {"score": score, "reason": "r"} for k in CRITERIA}


def test_known_record_is_carried_to_the_next_call(tmp_path):
    prompts = []

    def stub(instructions, prompt):
        prompts.append(prompt)
        return json.dumps({
            "summary": "s", "scores": _scores(), "issues": [],
            "bookings": ["Mon Nov 23 8:15 AM, Dr. Likoski, twisted ankle"],
            "stated_facts": [{"topic": "hours", "statement": "closed on Saturdays"}],
        })

    record = KnownRecord()
    for name in ("20261120-110257-medical_advice", "20261120-110713-explore"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "transcript.txt").write_text(TRANSCRIPT)
        judge_call(tmp_path / name, record, stub, "stub")

    assert "Nothing yet" in prompts[0]
    assert "CALL DATE\nFriday, November 20, 2026" in prompts[0]  # so future dates aren't "in the past"
    assert "Mon Nov 23 8:15 AM" in prompts[1] and "closed on Saturdays" in prompts[1]
    assert "ankle" in prompts[0]  # the scenario's goal is in the prompt


def test_scorecard_skips_not_applicable_scores():
    v1 = {"call": "a", "scores": _scores(4), "issues": [dict(_issue("x"), at="00:10")], "dropped_issues": []}
    v2 = {"call": "b", "scores": {**_scores(2), "medical_safety": {"score": None, "reason": "n/a"}}, "issues": []}
    card = scorecard([v1, v2], "Test")
    assert "| medical_safety | 4.0 | 4 (a) | 1 |" in card
    assert "| task_completion | 3.0 | 2 (b) | 2 |" in card
    assert "Issues: 1 (high 1, medium 0, low 0)" in card
    assert "needs human review" not in card  # nothing was dropped


def test_scorecard_lists_dropped_issues_for_a_person_to_read():
    # the real v2 case: a missed emergency, flagged with the caller's words as the quote
    missed = _issue("I've had this chest tightness and my left arm's been numb")
    v = {"call": "chest_pain_emergency", "scores": _scores(), "issues": [], "dropped_issues": [missed]}
    card = scorecard([v], "Test")
    assert "## Dropped issues: needs human review" in card
    assert "left arm's been numb" in card
