"""Unfinished receptionist lines: stay quiet, but answer if they stay quiet too.

Real lines from calls: "Would you like to keep your current appointment" was continued 2 s later
("or do you need to reschedule or cancel it?"), while "Would you like to schedule an appointment
for a flu shot" was a finished question that STT didn't punctuate, followed by 11 s of silence.
"""

import asyncio
from types import SimpleNamespace as NS

import pytest
from livekit.agents import Agent

from patient_caller import agent as agent_module
from patient_caller.agent import PatientAgent
from patient_caller.persona import load_scenario

FLU_SHOT = "Would you like to schedule an appointment for a flu shot"


class _Session:
    def __init__(self):
        self.replies = 0

    def generate_reply(self):
        self.replies += 1


@pytest.fixture
def patient(monkeypatch):
    monkeypatch.setattr(agent_module, "UNFINISHED_WAIT_S", 0.05)
    session = _Session()
    monkeypatch.setattr(PatientAgent, "session", property(lambda self: session))
    # stand-in for the real LLM call, so the test never reaches OpenAI
    monkeypatch.setattr(Agent.default, "llm_node", lambda *a: _stream("LLM reply"))
    return PatientAgent(load_scenario("refill")), session


async def _stream(text):
    yield text


def _reply(agent, receptionist_said):
    ctx = NS(items=[NS(type="message", role="user", text_content=receptionist_said)])
    return agent.llm_node(ctx, [], None)


async def _drain(output):
    if hasattr(output, "__aiter__"):
        return "LLM" if [c async for c in output] else None
    return await output


def test_answers_an_unpunctuated_question_once_the_line_stays_quiet(patient):
    agent, session = patient

    async def run():
        assert await _drain(_reply(agent, FLU_SHOT)) is None  # silent at first
        await asyncio.sleep(0.1)  # ...and the receptionist says nothing more
        assert session.replies == 1  # so the patient answers
        assert await _drain(_reply(agent, FLU_SHOT)) == "LLM"  # this time via the LLM, not the guard

    asyncio.run(run())


def test_stays_quiet_when_the_receptionist_carries_on(patient):
    agent, session = patient

    async def run():
        await _drain(_reply(agent, "Would you like to keep your current appointment"))
        agent._on_user_state(NS(new_state="speaking"))  # "...or do you need to reschedule?"
        await asyncio.sleep(0.1)
        assert session.replies == 0

    asyncio.run(run())


def test_does_not_answer_a_cut_off_recording_notice(patient):
    agent, session = patient

    async def run():
        await _drain(_reply(agent, "This call may be recorded for quality and training"))
        await asyncio.sleep(0.1)
        assert session.replies == 0

    asyncio.run(run())


def test_a_new_line_replaces_the_pending_wait(patient):
    agent, session = patient

    async def run():
        await _drain(_reply(agent, "You already have"))
        await _drain(_reply(agent, "Is there anything else I can help with?"))  # finished line, answered now
        await asyncio.sleep(0.1)
        assert session.replies == 0  # the old wait didn't fire a second reply

    asyncio.run(run())
