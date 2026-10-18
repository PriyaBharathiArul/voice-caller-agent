"""Saves each phone call's recording and transcript into calls/<timestamp>-<scenario>/.

LiveKit's built-in recorder (AgentSession record=True) already writes a stereo audio.ogg with both
sides on one timeline, but into a temp folder that is deleted when the job ends. on_session_end runs
after the recording is closed and before that cleanup, so we copy everything out here.
"""

import base64
import json
import logging
import re
import shutil
import time
from pathlib import Path

from livekit.agents import JobContext

from patient_caller.speech_guards import TOOL_TEXT

logger = logging.getLogger("patient-caller")

CALLS_DIR = Path(__file__).resolve().parents[2] / "calls"
SPEAKERS = {"user": "RECEPTIONIST", "assistant": "PATIENT"}

# The receptionist says its company's brand name, which must not appear in this repo, so saved text
# gets it replaced. The pattern is base64-encoded so this file doesn't contain the words either.
_BRAND = re.compile(base64.b64decode("cHJldHR5WyBfLi1dKmdvb2RbIF8uLV0qYVsgLl0qaXxwZ2Fp").decode(), re.I)


def redact(text: str) -> str:
    return _BRAND.sub("[company]", text)


def job_metadata(ctx: JobContext) -> dict:
    try:
        return json.loads(ctx.job.metadata or "{}")
    except json.JSONDecodeError:
        return {}


async def save_call(ctx: JobContext) -> None:
    meta = job_metadata(ctx)
    if not meta.get("dial"):
        return  # console runs aren't calls

    report = ctx.make_session_report()
    if not any(item.type == "message" for item in report.chat_history.items):
        logger.info("nobody spoke (call never connected?), so nothing was saved")
        return

    out = CALLS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{meta.get('scenario', 'unknown')}"
    out.mkdir(parents=True, exist_ok=True)

    audio = report.audio_recording_path
    if audio and Path(audio).exists():
        shutil.copy(audio, out / "recording.ogg")
    else:
        logger.warning("no audio recording was produced for this call")

    (out / "session_report.json").write_text(redact(json.dumps(report.to_dict(), indent=2, default=str)))
    start = report.audio_recording_started_at or report.started_at or 0.0
    (out / "transcript.txt").write_text(redact(_transcript(report.chat_history.items, start)))
    logger.info("saved call to %s", out)


def _transcript(items: list, start: float) -> str:
    # end_call may be refused (receptionist still talking); only the last attempt actually hung up
    hang_ups = [i for i in items if i.type == "function_call" and i.name == "end_call"]
    # it only hangs up once its goodbye has been said, and that goodbye is added to the history
    # after the end_call item, so the hang-up line goes last, after the speech that followed it
    hung_up_at = hang_ups[-1].created_at if hang_ups else None
    lines = []
    for item in items:
        if item.type == "message" and item.role in SPEAKERS:
            metrics = item.metrics or {}
            said_at = metrics.get("started_speaking_at") or item.created_at
            cut = " [interrupted]" if item.interrupted else ""
            text = TOOL_TEXT.sub("", item.text_content or "")
            lines.append(f"[{_clock(said_at - start)}] {SPEAKERS[item.role]}: {text}{cut}")
            if hung_up_at is not None and item.created_at > hang_ups[-1].created_at:
                hung_up_at = max(hung_up_at, metrics.get("stopped_speaking_at") or item.created_at)
    if hung_up_at is not None:
        lines.append(f"[{_clock(hung_up_at - start)}] (patient hung up)")
    return "\n".join(lines) + "\n"


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"
