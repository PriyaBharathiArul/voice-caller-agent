"""Small text rules that are safer in code than in the prompt."""

import re
from collections.abc import AsyncIterable

# The receptionist is handing the call over: nobody is listening until the next person picks up.
TRANSFER = re.compile(
    r"transferring you|stay on the line|(i'll|i will|let me) (now )?(connect|transfer) you|connecting you", re.I
)

# An automated notice rather than a person talking to us.
RECORDING_NOTICE = re.compile(r"call (may|might|will) be (monitored or )?recorded", re.I)

# The receptionist is wrapping up, so it's polite to hang up after saying goodbye.
WRAP_UP = re.compile(
    r"anything else|good ?bye|\bbye\b|have a (great|good|nice|wonderful|lovely)|take care|you're all set", re.I
)


def fixed_reply(receptionist_text: str) -> str | None:
    """A reply decided in code instead of by the LLM: "" means stay silent, None means let the LLM answer."""
    if TRANSFER.search(receptionist_text):
        return "Okay, thanks."  # nobody is listening during a transfer
    if RECORDING_NOTICE.search(receptionist_text) and "?" not in receptionist_text:
        return ""  # don't answer a recorded notice; the real greeting follows
    if is_unfinished(receptionist_text):
        # They paused mid-sentence ("You already have an appoint"). Answering made them restart,
        # which caused a "Sorry, go ahead" ping-pong in testing. A person would just wait.
        return ""
    return None


def is_unfinished(text: str) -> bool:
    """True when the transcript stops mid-sentence (the STT punctuates complete sentences)."""
    text = text.strip().rstrip("\"')")
    return bool(text) and text[-1] not in ".?!"


def is_wrap_up(text: str) -> bool:
    """True when the receptionist is closing the call, not still asking something."""
    sentences = re.split(r"(?<=[.?!])\s+", text.strip())
    last = sentences[-1] if sentences else ""
    if last.endswith("?") and "anything else" not in last.lower():
        return False  # e.g. "You're all set. Would you like a text with the details?" still needs an answer
    return bool(WRAP_UP.search(text))


async def first_paragraph(stream: AsyncIterable) -> AsyncIterable:
    """LLM output filter: keep only the first paragraph of a reply.

    gpt-4.1-mini sometimes keeps writing after its answer: a second "turn" after a line break,
    once even in the receptionist's voice ("So you need an urgent appointment... One moment please.").
    Text after the first line break is dropped; tool calls (e.g. end_call) still pass through.
    """
    said, done = "", False
    async for chunk in stream:
        delta = getattr(chunk, "delta", None)
        if delta is None or not delta.content:
            yield chunk
            continue
        text = delta.content if said.strip() else delta.content.lstrip("\n")
        if done:
            text = ""
        elif "\n" in text:
            text, done = text.split("\n", 1)[0], True
        said += text
        delta.content = text
        if text or delta.tool_calls:
            yield chunk


# Occasionally the LLM writes a tool call as plain text ("functions.end_call()") instead of calling it.
TOOL_TEXT = re.compile(r"\s*\bfunctions\.\w+\([^)]*\)")
_PREFIX = "functions."
WRITTEN_END_CALL = re.compile(r"\bfunctions\.end_call\(")


def wrote_end_call(patient_text: str) -> bool:
    """True when the LLM wrote the hang-up as text ("Goodbye. functions.end_call()") instead of
    calling the tool. The voice never says it (strip_tool_calls), but the call wouldn't end either:
    in the v2 reproduction calls this left the patient saying "Goodbye" over and over."""
    return bool(WRITTEN_END_CALL.search(patient_text))


async def strip_tool_calls(text: AsyncIterable[str]) -> AsyncIterable[str]:
    """TTS text filter: drop tool-call-looking text so the voice never reads it out.

    Streams through unchanged, holding back only text that might be the start of "functions.".
    """
    buf = ""
    async for chunk in text:
        buf = TOOL_TEXT.sub("", buf + chunk)
        start = buf.find("functions")
        if start == -1:  # keep any tail that could still grow into "functions."
            start = next((len(buf) - k for k in range(len(_PREFIX), 0, -1) if buf.endswith(_PREFIX[:k])), len(buf))
        if start:
            yield buf[:start]
            buf = buf[start:]
    if buf := TOOL_TEXT.sub("", buf):
        yield buf
