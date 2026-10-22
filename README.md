# AI Voice Caller Agent

A voice bot that phones a clinic's AI receptionist, plays a realistic patient (booking, rescheduling, cancelling,
refills, insurance questions, emergencies and awkward edge cases), and records and transcribes every call so the
receptionist's mistakes can be found.

Built in Python on **LiveKit Agents in pipeline mode**: Deepgram speech-to-text → OpenAI `gpt-4.1-mini` → Deepgram
text-to-speech, over a Twilio SIP trunk. No speech-to-speech models, no hosted voice-agent platforms.

| | |
|---|---|
| How it works and why | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Bugs found | [BUG_REPORT.md](BUG_REPORT.md) |
| How the bot was tuned, round by round | [ITERATION_NOTES.md](ITERATION_NOTES.md) |
| Calls (stereo recording + transcript) | [`calls/`](calls/) |

> **Safety:** the bot can only ever dial **+1-805-439-8008**. The number is a constant in
> [`dialer.py`](src/patient_caller/dialer.py); there is no flag, env var or scenario field to change it, and
> [`tests/test_guard.py`](tests/test_guard.py) checks that every other number is refused.

## How it works

![Build pipeline: the caller bot (turn-taking, speech-to-text, LLM, text-to-speech) talks to the AI receptionist over LiveKit Cloud and Twilio, and records both sides](docs/01-build-pipeline.svg)

## How calls are evaluated

![Evaluation loop: scenarios, run calls, record and transcribe, review; bot problems go back to tuning, agent mistakes go to the bug report](docs/02-evaluation-pipeline.svg)

## Run it

After the one-time setup below, a single command places every scenario's call, one after another:

```bash
uv run python run_calls.py --all
```

Other options:

```bash
uv run python run_calls.py --list                                   # show scenarios
uv run python run_calls.py --scenario refill                        # one call
uv run python run_calls.py --scenario cancel --scenario insurance   # a few calls
SCENARIO=refill uv run python -m patient_caller.agent console       # talk to the patient yourself, no phone
uv run pytest                                                       # tests
```

`run_calls.py` starts its own worker, dials, waits for each call to finish, and prints a summary. Each call is saved to
`calls/<timestamp>-<scenario>/`:

| File | Contents |
|---|---|
| `recording.ogg` | Stereo Opus recording: **left = receptionist, right = patient**, on one timeline |
| `transcript.txt` | Both sides with `mm:ss` timestamps matching the recording |
| `session_report.json` | Full event log from LiveKit (turns, timings, model usage) |

Worker and per-call logs, with per-turn latency, go to `logs/` (not committed).

## One-time setup

**Tools** (macOS): `brew install uv livekit-cli ffmpeg`, then `uv sync` in this folder, and
`git config core.hooksPath .githooks` to enable the pre-commit check.

**Accounts and keys.** Copy `.env.example` to `.env` and fill it in:

| Variable | Where it comes from |
|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit Cloud project → Settings → API keys (free tier is enough) |
| `DEEPGRAM_API_KEY` | Deepgram console (used for both STT and TTS) |
| `OPENAI_API_KEY` | OpenAI platform |
| `SIP_OUTBOUND_TRUNK_ID`, `CALLER_ID` | From the phone setup below |

Check the keys (prints OK/FAIL only, never the keys): `uv run python scripts/check_keys.py`

**Phone line (Twilio → LiveKit).**
1. In Twilio, upgrade from trial (trial accounts can't call unverified numbers), buy one US local number with Voice, and
   enable **United States** under Voice → Settings → Geo permissions.
2. Elastic SIP Trunking → create a trunk. On **Termination**, set a SIP URI (`<name>.pstn.twilio.com`) and attach a
   credential list (username + password). On **Numbers**, add your number.
3. Create the LiveKit side. This prompts for the values, so the password isn't typed on the command line:
   ```bash
   read "SIP_URI?Termination URI: " && read "SIP_USER?SIP username: " && read -s "SIP_PASS?SIP password: " && echo && lk sip outbound create --name twilio-outbound --address "$SIP_URI" --numbers +1XXXXXXXXXX --auth-user "$SIP_USER" --auth-pass "$SIP_PASS"
   ```
4. Put the printed `ST_…` ID in `SIP_OUTBOUND_TRUNK_ID`, and your Twilio number in `CALLER_ID`.

If a call fails with `403`, Twilio's **Monitor → Debugger** shows the reason. `32202` means the SIP username or password
doesn't match; `No International Permission` means US geo permission is off.

## Repository layout

```
run_calls.py                 one command: start worker, place calls in sequence, summarise
src/patient_caller/
  agent.py                   the voice pipeline, turn-taking settings, end_call tool, silence handling
  persona.py                 scenario YAML → the patient's system prompt
  speech_guards.py           exact behaviours done in code (transfers, fragments, wrap-up, text filters)
  dialer.py                  the hard-coded number and the SIP call
  call_files.py              saves recording + transcript; redacts the receptionist's brand name
scenarios/*.yaml             one patient story per file: goal, facts, personality, quirks, success criteria
tests/                       number guard, speech guards, end_call behaviour
scripts/                     check_keys.py, check_repo.sh (pre-commit: blocks secrets and banned words)
```

To add a scenario, copy any file in `scenarios/` and change the goal, facts and personality; it's picked up automatically.
