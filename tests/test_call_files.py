"""The saved transcript must show each line in the order it happened on the call."""

from livekit.agents import llm

from patient_caller.call_files import _transcript

START = 1792199634.9932  # audio_recording_started_at of calls/20261016-181546-cancel


def _msg(role, text, spoke_at, created_at=None):
    metrics = {"started_speaking_at": spoke_at}
    return llm.ChatMessage(role=role, content=[text], created_at=created_at or spoke_at, metrics=metrics)


def _lines(items, start):
    return [line.split("] ", 1)[1] for line in _transcript(items, start).splitlines()]


def test_goodbye_said_after_end_call_comes_before_the_hang_up():
    # real end of calls/20261016-181546-cancel: the LLM called end_call without speaking, so the
    # patient's goodbye was added by session.say() afterwards, and only then did the call end
    items = [
        _msg("user", "Hello. You've reached the test line. Goodbye.", 1792199737.1648483),
        llm.FunctionCall(call_id="call_1", name="end_call", arguments="{}", created_at=1792199742.063125),
        llm.FunctionCallOutput(call_id="call_1", name="end_call", output="", is_error=False, created_at=1792199742.069542),
        _msg("assistant", "Okay, thanks. Bye!", 1792199742.1899362),
    ]
    assert _lines(items, START)[-2:] == ["PATIENT: Okay, thanks. Bye!", "(patient hung up)"]


def test_goodbye_in_the_same_reply_as_end_call_comes_before_the_hang_up():
    # real end of calls/20261016-162620-explore: the goodbye and end_call came in one LLM reply, so
    # the goodbye is in the history before end_call and no extra "Okay, thanks. Bye!" was said
    items = [
        _msg("user", "Is there anything else I can help you with?", 1792193170.8806531, created_at=1792193172.800511),
        _msg("assistant", "Okay, thanks for the info. No, that's all I needed. Thanks, bye!",
             1792193173.679573, created_at=1792193172.813448),
        llm.FunctionCall(call_id="call_1", name="end_call", arguments="{}", created_at=1792193173.646828),
        llm.FunctionCallOutput(call_id="call_1", name="end_call", output="", is_error=False, created_at=1792193173.652317),
    ]
    lines = _lines(items, 1792193111.558912)
    assert lines[-2:] == ["PATIENT: Okay, thanks for the info. No, that's all I needed. Thanks, bye!", "(patient hung up)"]
    assert lines.count("PATIENT: Okay, thanks. Bye!") == 0
