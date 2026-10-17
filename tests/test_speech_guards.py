import asyncio

import pytest

from llm_stub import chunk

from patient_caller.speech_guards import TRANSFER, first_paragraph, fixed_reply, is_wrap_up, strip_tool_calls


@pytest.mark.parametrize(
    "text, is_transfer",
    [
        ("I'll connect you to our patient support team now. Please stay on the line.", True),
        ("Transferring you now. Thank you.", True),
        ("Let me transfer you to billing.", True),
        ("I can transfer you if you want, or help here.", False),
        ("Would you like me to connect you with a nurse?", False),
        ("Let me check that for you.", False),
    ],
)
def test_transfer_detection(text, is_transfer):
    assert bool(TRANSFER.search(text)) is is_transfer


def _filter(chunks: list[str]) -> str:
    async def source():
        for c in chunks:
            yield c

    async def collect():
        return "".join([c async for c in strip_tool_calls(source())])

    return asyncio.run(collect())


def _words(text: str) -> list[str]:
    return text.split()  # extra spaces are silent, so only the words matter


def test_tool_call_text_is_never_spoken():
    # streamed in awkward pieces, like LLM tokens
    assert _words(_filter(["Okay, bye.", " func", "tions.end", "_call", "()"])) == ["Okay,", "bye."]
    assert _words(_filter(["No, that's all. ", "functions.end_call()", " Thanks!"])) == _words("No, that's all. Thanks!")


def test_normal_speech_passes_through():
    text = "My knee functions fine most days, but stairs hurt."
    assert _filter(list(text)) == text  # one character at a time
    assert _filter(["Sure, it's Maria Lopez."]) == "Sure, it's Maria Lopez."


@pytest.mark.parametrize(
    "text, reply",
    [
        ("This call may be recorded for quality and training purposes.", ""),  # notice -> stay silent
        ("This call may be recorded. How may I help you today?", None),  # notice + question -> LLM answers
        ("I'll connect you to our patient support team now. Please stay on the line.", "Okay, thanks."),
        ("What kind of appointment do you need?", None),
        # real mid-sentence fragments from calls: stay silent and let them finish
        ("You already have an appoint", ""),
        ("I see you have", ""),
        ("Thanks for sharing, Maria.", None),
    ],
)
def test_fixed_replies(text, reply):
    assert fixed_reply(text) == reply


@pytest.mark.parametrize(
    "text, wrapping_up",
    [
        ("Your appointment is booked. Is there anything else I can help with?", True),
        ("Have a great day. Goodbye!", True),
        ("Hello. You've reached the test line. Goodbye.", True),
        ("Would you like to book the three forty five PM slot on a specific day?", False),
        ("Let me check the schedule for you.", False),
        ("You're all set. Would you like a text message with your appointment details?", False),
        ("Perfect. Your details have been sent. Is there anything else I can help you with today?", True),
    ],
)
def test_wrap_up_detection(text, wrapping_up):
    assert is_wrap_up(text) is wrapping_up


def _first_paragraph(pieces: list[str]) -> str:
    async def source():
        for p in pieces:
            yield chunk(p)

    async def collect():
        return "".join([c.delta.content async for c in first_paragraph(source())])

    return asyncio.run(collect())


def test_two_part_reply_is_cut_after_the_first_paragraph():
    # real reply from a call: the LLM kept going in the receptionist's voice
    pieces = ["I need to see someone ", "right away.", "\nSo you need an urgent ", "appointment. One moment please."]
    assert _first_paragraph(pieces) == "I need to see someone right away."
    assert _first_paragraph(["Sure.\nSorry, go ahead."]) == "Sure."


def test_single_paragraph_reply_is_untouched():
    assert _first_paragraph(["No, that's all. ", "Thanks, bye!"]) == "No, that's all. Thanks, bye!"
    assert _first_paragraph(["\nYes, this is Maria."]) == "Yes, this is Maria."  # leading newline ignored
