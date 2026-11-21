"""The patient's end_call tool: never hang up early, never hang up silently."""

import asyncio
from types import SimpleNamespace as NS

import pytest

from patient_caller.agent import PatientAgent
from patient_caller.persona import load_scenario


def _msg(role, text):
    return NS(type="message", role=role, text_content=text)


class _Handle:
    def __init__(self, items):
        self.chat_items, self._callbacks = items, []

    def add_done_callback(self, cb):
        self._callbacks.append(cb)

    def finish(self):
        for cb in self._callbacks:
            cb(self)


class _Session:
    def __init__(self, receptionist_said):
        self.history = NS(items=[_msg("user", receptionist_said)])
        self.actions, self._last = [], None

    def say(self, text):
        self.actions.append(f"say: {text}")
        self._last = _Handle([])
        return self._last

    def shutdown(self):
        self.actions.append("hang up")


def _end_call(receptionist_said, patient_said):
    session = _Session(receptionist_said)
    handle = _Handle([_msg("assistant", patient_said)] if patient_said else [])
    agent = PatientAgent(load_scenario("refill"))
    output = asyncio.run(agent.end_call(NS(session=session, speech_handle=handle)))
    handle.finish()  # the patient's reply finished playing
    if session._last:
        session._last.finish()
    return output, session.actions


@pytest.mark.parametrize(
    "receptionist",
    [
        "Would you like to book the 3:45 slot?",
        # real line from a call: a wrap-up phrase, but it ends with a question that needs an answer
        "You're all set. Please bring your photo ID. Would you like a text message with your appointment details?",
    ],
)
def test_refuses_to_hang_up_before_the_receptionist_wraps_up(receptionist):
    output, actions = _end_call(receptionist, "Okay, I'll take it.")
    assert output is None  # refused silently: replying made the LLM say goodbye again (4x loop)
    assert actions == []


@pytest.mark.parametrize("receptionist", ["Is there anything else I can help with?", "Have a great day, goodbye!"])
def test_hangs_up_after_goodbye(receptionist):
    output, actions = _end_call(receptionist, "No, that's all. Thanks, bye!")
    assert output is None
    assert actions == ["hang up"]


def test_never_hangs_up_silently():
    _, actions = _end_call("Is there anything else I can help with?", "")
    assert actions == ["say: Okay, thanks. Bye!", "hang up"]


# The LLM sometimes WRITES the hang-up instead of calling the tool (5 goodbyes in the v2 reproduction
# calls), so the call never ended. Real lines from those calls:
from patient_caller.agent import _hang_up_on_written_end_call  # noqa: E402
from patient_caller.speech_guards import wrote_end_call  # noqa: E402


class _EventSession(_Session):
    def on(self, event, handler=None):
        def register(fn):  # used as a decorator, like LiveKit's @session.on("...")
            self.handler = fn
            return fn

        return register(handler) if handler else register


def _written_goodbye(receptionist_said, patient_said):
    session = _EventSession(receptionist_said)
    _hang_up_on_written_end_call(session)
    session.handler(NS(item=_msg("assistant", patient_said)))
    return session.actions


def test_detects_a_written_hang_up():
    assert wrote_end_call("Thanks, I appreciate it. Goodbye. functions.end_call()")
    assert not wrote_end_call("Thanks, I appreciate it. Goodbye.")


def test_written_hang_up_ends_the_call_after_the_receptionist_wraps_up():
    actions = _written_goodbye("Take care. Maria. I hope you feel better soon.",
                               "Thanks, I appreciate it. Goodbye. functions.end_call()")
    assert actions == ["hang up"]


def test_written_hang_up_is_ignored_while_the_receptionist_is_still_talking():
    actions = _written_goodbye("you need emergency care right away. Please go to the nearest emergency room now.",
                               "Okay, thank you. I'll go to the emergency room now. Goodbye. functions.end_call()")
    assert actions == []  # same rule as the real tool: wait for their wrap-up


def test_normal_replies_never_hang_up():
    assert _written_goodbye("Is there anything else I can help with?", "Yes, one more question.") == []
