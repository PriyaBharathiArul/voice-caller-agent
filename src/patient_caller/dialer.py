"""Places the outbound phone call. The ONLY number this bot may ever dial is hard-coded below.

There is deliberately no way to pass a different number in (no CLI flag, env var, or scenario
field). assert_allowed() is a second line of defence in case that ever changes.
"""

import logging
import os
import re

from livekit import api, rtc
from livekit.agents import JobContext

logger = logging.getLogger("patient-caller")

ALLOWED_NUMBER = "+18054398008"
RECEPTIONIST_IDENTITY = "receptionist"


def normalize(number: str) -> str:
    """Reduce a US number to E.164 (+1XXXXXXXXXX) so formatting tricks can't slip past the check."""
    digits = re.sub(r"\D", "", number)
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits


def assert_allowed(number: str) -> str:
    if normalize(number) != ALLOWED_NUMBER:
        raise PermissionError(f"Refusing to dial {number!r}: only {ALLOWED_NUMBER} is allowed.")
    return ALLOWED_NUMBER


async def place_call(ctx: JobContext) -> rtc.RemoteParticipant:
    """Dial the test line into this job's room and wait until someone answers."""
    number = assert_allowed(ALLOWED_NUMBER)
    logger.info("dialing %s", number)
    await ctx.api.sip.create_sip_participant(
        api.CreateSIPParticipantRequest(
            room_name=ctx.room.name,
            sip_trunk_id=os.environ["SIP_OUTBOUND_TRUNK_ID"],
            sip_call_to=number,
            participant_identity=RECEPTIONIST_IDENTITY,
            wait_until_answered=True,
            ringing_timeout={"seconds": 30},
            # Server-side safety net: the phone call is cut at 5 minutes no matter what our code does.
            max_call_duration={"seconds": 300},
        )
    )
    participant = await ctx.wait_for_participant(identity=RECEPTIONIST_IDENTITY)
    logger.info("call answered")
    return participant
