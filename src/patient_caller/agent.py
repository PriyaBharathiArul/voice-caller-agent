"""The patient bot: a LiveKit Agents worker running a STT -> LLM -> TTS pipeline.

Local test (you play the receptionist through your mic):
    uv run python -m patient_caller.agent console          # SCENARIO=<name> picks a scenario
Real calls: run the worker with `... agent dev`, then dispatch with run_calls.py.
"""

import asyncio
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

from dotenv import load_dotenv
from livekit import api
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    ConversationItemAddedEvent,
    JobContext,
    JobProcess,
    ModelSettings,
    RunContext,
    UserStateChangedEvent,
    cli,
    function_tool,
    inference,
    llm,
    room_io,
)
from livekit.agents.voice.speech_handle import SpeechHandle
from livekit.plugins import deepgram, openai, silero

from patient_caller.call_files import job_metadata, save_call
from patient_caller.dialer import RECEPTIONIST_IDENTITY, place_call
from patient_caller.persona import build_instructions, load_scenario
from patient_caller.speech_guards import first_paragraph, fixed_reply, is_wrap_up, strip_tool_calls

load_dotenv()
logger = logging.getLogger("patient-caller")

LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4.1-mini")
GREETING_WAIT_S = 5.0  # if the line is silent this long after answering, the patient says "Hello?"
SILENCE_HANGUP_S = 30.0  # both sides silent this long -> hang up


class PatientAgent(Agent):
    def __init__(self, scenario: dict) -> None:
        super().__init__(instructions=build_instructions(scenario))
        # No on_enter greeting: we are the caller, so we wait for the receptionist to speak first.

    def llm_node(self, chat_ctx: llm.ChatContext, tools: list[llm.Tool], model_settings: ModelSettings):
        # A few replies must be exact, so they're decided here instead of by the LLM. Prompting for
        # them failed in testing (e.g. it kept talking through a transfer 4/6 times). Returning from
        # llm_node keeps the receptionist's line in the history, so the transcript stays complete.
        last = chat_ctx.items[-1] if chat_ctx.items else None
        if getattr(last, "type", None) == "message" and last.role == "user":
            reply = fixed_reply(last.text_content or "")
            if reply is not None:
                logger.info("fixed reply instead of LLM: %r", reply)
                return self._say_fixed(reply)
        return first_paragraph(Agent.default.llm_node(self, chat_ctx, tools, model_settings))

    async def _say_fixed(self, reply: str) -> str | None:
        return reply or None  # None = stay silent

    @function_tool
    async def end_call(self, context: RunContext) -> None:
        """Hang up the phone. Use it in the same reply as your spoken goodbye, only after the
        receptionist has wrapped up (asked if there's anything else, or said goodbye)."""
        last = next(
            (i.text_content or "" for i in reversed(context.session.history.items)
             if getattr(i, "type", None) == "message" and i.role == "user"),
            "",
        )
        if not is_wrap_up(last):
            # The LLM sometimes hangs up right after accepting a slot, before it's confirmed.
            # Returning nothing means no reply either: replying made it say goodbye again (4x loops).
            logger.info("end_call refused; receptionist hasn't wrapped up: %r", last[-80:])
            return None
        session = context.session

        def hang_up(handle: SpeechHandle) -> None:
            # The LLM occasionally calls end_call without saying goodbye (1 in ~5 in testing).
            # Hanging up silently is rude, so say a short goodbye first in that case.
            said = any(
                getattr(i, "type", None) == "message" and i.role == "assistant" and (i.text_content or "").strip()
                for i in handle.chat_items
            )
            logger.info("patient is hanging up%s", "" if said else " (adding a goodbye first)")
            if said:
                session.shutdown()
            else:
                session.say("Okay, thanks. Bye!").add_done_callback(lambda _: session.shutdown())

        context.speech_handle.add_done_callback(hang_up)
        return None  # nothing more to say


def prewarm(proc: JobProcess) -> None:
    # Loading the VAD model once per process keeps it out of the call's startup time.
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session(agent_name="patient-caller", on_session_end=save_call)
async def entrypoint(ctx: JobContext) -> None:
    # Real calls get {"scenario": ..., "dial": true} from run_calls.py; console mode has no metadata.
    meta = job_metadata(ctx)
    phone_call = bool(meta.get("dial"))
    scenario = load_scenario(meta.get("scenario") or os.getenv("SCENARIO", "refill"))
    _log_to_file(scenario["name"])
    logger.info(
        "scenario=%s llm=%s voice=%s mode=%s",
        scenario["name"], LLM_MODEL, scenario["voice"], "phone" if phone_call else "console",
    )

    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="en-US"),
        llm=openai.LLM(model=LLM_MODEL, temperature=0.8),
        tts=deepgram.TTS(model=scenario["voice"]),
        tts_text_transforms=["filter_markdown", "filter_emoji", strip_tool_calls],
        vad=ctx.proc.userdata["vad"],
        turn_handling={
            **_turn_taking(scenario),
            # Ignore short noises / "mm-hm" so the patient isn't cut off by line noise.
            "interruption": {"min_duration": 0.5, "min_words": 2},
            # Start the LLM before the turn is confirmed to shave latency.
            "preemptive_generation": {"enabled": True},
        },
        user_away_timeout=SILENCE_HANGUP_S,
    )
    _log_turns(session)
    agent = PatientAgent(scenario)

    if not phone_call:
        await session.start(agent=agent, room=ctx.room)
        return

    await ctx.connect()
    # Whatever ends this job (goodbye, their hang-up, silence, a crash), make sure the phone call ends too.
    ctx.add_shutdown_callback(ctx.delete_room)
    session.on("close", lambda _: ctx.shutdown())

    # Start listening BEFORE dialing, so the receptionist's first words aren't missed
    # (and a recording notice that plays the instant they answer still counts as "they spoke").
    start_greeting_timer = _handle_silence(session)
    started = asyncio.create_task(
        session.start(
            agent=agent,
            room=ctx.room,
            room_options=room_io.RoomOptions(participant_identity=RECEPTIONIST_IDENTITY),
        )
    )
    try:
        await place_call(ctx)
    except api.TwirpError as e:
        logger.error("call did not connect: %s (SIP status %s)", e.message, e.metadata.get("sip_status"))
        ctx.shutdown()
        return
    await started
    start_greeting_timer()


def _turn_taking(scenario: dict) -> dict:
    if scenario.get("turn_taking") == "eager":
        # Impatient caller: reply at the first short pause (VAD only, no end-of-turn model),
        # so the patient regularly cuts the receptionist off. Used to test their barge-in handling.
        return {"turn_detection": "vad", "endpointing": {"min_delay": 0.2, "max_delay": 0.6}}
    return {
        # Audio-based end-of-turn model: waits through mid-sentence pauses,
        # answers quickly once the receptionist has actually finished.
        "turn_detection": inference.TurnDetector(),
        # max_delay caps the wait when the model is unsure (e.g. "Hope you have a great day.").
        # 3.0s (default) left a 4s silence in testing; 2.0s keeps it natural.
        "endpointing": {"min_delay": 0.5, "max_delay": 2.0},
    }


def _handle_silence(session: AgentSession) -> Callable[[], None]:
    """Hang up if the line goes quiet for good. Returns a function that, once the call is answered,
    starts a timer: if they haven't said anything by then, the patient says "Hello?"."""
    heard = asyncio.Event()

    @session.on("user_state_changed")
    def _on_state(ev: UserStateChangedEvent) -> None:
        if ev.new_state == "speaking":
            heard.set()
        elif ev.new_state == "away":
            logger.info("line silent for %ss, hanging up", SILENCE_HANGUP_S)
            session.shutdown()

    async def _nudge() -> None:
        for line in ("Hello?", "Hi, is anyone there?"):
            try:
                await asyncio.wait_for(heard.wait(), timeout=GREETING_WAIT_S)
                return
            except asyncio.TimeoutError:
                logger.info("no greeting yet, saying %r", line)
                session.say(line)

    def start_greeting_timer() -> None:
        asyncio.create_task(_nudge())

    return start_greeting_timer


def _log_to_file(scenario_name: str) -> None:
    """Also write this session's log to logs/<time>-<scenario>.log, so runs can be reviewed later."""
    log_dir = Path(__file__).resolve().parents[2] / "logs"
    log_dir.mkdir(exist_ok=True)
    handler = logging.FileHandler(log_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{scenario_name}.log")
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    for name in ("patient-caller", "livekit.agents"):
        logging.getLogger(name).addHandler(handler)


def _log_turns(session: AgentSession) -> None:
    """Print each line of the conversation with its latency numbers, so we can tune by ear and by data."""
    last_user_stop: dict[str, float | None] = {"t": None}

    @session.on("conversation_item_added")
    def _on_item(ev: ConversationItemAddedEvent) -> None:
        item = ev.item
        if getattr(item, "type", None) != "message":
            return
        m = item.metrics or {}
        text = item.text_content or ""
        if item.role == "user":
            last_user_stop["t"] = m.get("stopped_speaking_at")
            logger.info(
                "RECEPTIONIST: %s  [stt=%s eot=%s]",
                text, _ms(m.get("transcription_delay")), _ms(m.get("end_of_turn_delay")),
            )
        elif item.role == "assistant":
            # only meaningful when this line answers a receptionist line
            start, stop = m.get("started_speaking_at"), last_user_stop.pop("t", None)
            response = (start - stop) if (start and stop) else None
            logger.info(
                "PATIENT: %s%s  [response=%s llm_ttft=%s tts_ttfb=%s]",
                text, " [interrupted]" if item.interrupted else "",
                _ms(response), _ms(m.get("llm_node_ttft")), _ms(m.get("tts_node_ttfb")),
            )


def _ms(seconds: float | None) -> str:
    return f"{seconds * 1000:.0f}ms" if seconds is not None else "-"


if __name__ == "__main__":
    cli.run_app(server)
