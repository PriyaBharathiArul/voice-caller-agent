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
