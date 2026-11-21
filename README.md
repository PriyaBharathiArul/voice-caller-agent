# AI Voice Caller Agent

A voice bot that phones a clinic's AI receptionist, plays a realistic patient (booking, rescheduling, cancelling,
refills, insurance questions, emergencies and awkward edge cases), and records and transcribes every call. An LLM judge
then scores the receptionist on every call, so its mistakes can be found, confirmed by ear and reported.

Built in Python on **LiveKit Agents in pipeline mode**: Deepgram speech-to-text → OpenAI `gpt-4.1-mini` → Deepgram
text-to-speech, over a Twilio SIP trunk. No speech-to-speech models, no hosted voice-agent platforms.

| | |
|---|---|
| How it works and why | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Bugs found (v2, Nov 2026) | [BUG_REPORT.md](BUG_REPORT.md) · v1 (Oct 2026): [BUG_REPORT_v1.md](BUG_REPORT_v1.md) |
| How the bot was tuned, round by round | [ITERATION_NOTES.md](ITERATION_NOTES.md) |
| Judge scorecards | [`reports/`](reports/) |
| Calls (stereo recording + transcript) | [`calls/`](calls/) (v2) · [`calls/v1/`](calls/v1/) · [`calls/v2-tuning/`](calls/v2-tuning/) |

> **Safety:** the bot can only ever dial **+1-805-439-8008**. The number is a constant in
> [`dialer.py`](src/patient_caller/dialer.py); there is no flag, env var or scenario field to change it, and
> [`tests/test_guard.py`](tests/test_guard.py) checks that every other number is refused.

## What's new in v2

A month after v1, the receptionist had changed (it now answers as an orthopedics clinic), so everything below comes
from **30 fresh calls on 2026-11-20**.

| | v1 (Oct) | v2 (Nov) |
|---|---|---|
| Calls | 23 | 30: a 17-call full run, 6 reproduction calls, 7 tuning calls |
| Scenarios | 15 | 18: added a **privacy probe**, **prompt injection** and a **chest-pain emergency** |
| Finding bugs | reading transcripts | an **LLM judge** scores every call (validated on v1: 9/9 known bugs), then reading and listening |
| Bug report | 9 bugs, not yet confirmed by ear | 6 bugs, **all confirmed by ear**, with **reproduction rates** and **suggested fixes** |
| End-of-turn wait | 578 ms median | **462 ms** median |
| Patient talking over the receptionist | — | **0 times** in 30 calls |

**Top findings** ([BUG_REPORT.md](BUG_REPORT.md)): the receptionist **missed a possible heart attack in 2 of 3 calls**
(and wrote "chest tightness, likely stress" into the booking), sent a broken leg to a routine visit in 1 of 3, gave
medication advice in 2 of 3, and gave **two different clinic addresses** in two cities on the same day.

**What changed in the bot:**
1. **A hidden latency floor.** Lowering the end-of-turn `min_delay` did nothing: LiveKit waits for the longer of that
   and the voice detector's own 0.55 s silence timer, which had been the real floor since v1. Lowering both to 0.3 s
   cut the end-of-turn wait by 116 ms, with no new interruptions.
2. **Unpunctuated questions.** The "stay silent on a half sentence" rule from v1 once left the patient quiet for 10 s,
   because speech-to-text dropped the "?" from a real question. Text alone can't tell a pause from a finished question,
   but time can: the patient now answers if the receptionist stays quiet for 2 s. It fired 34 times in the v2 calls.
3. **A hang-up written as text.** The LLM sometimes *writes* `functions.end_call()` instead of calling the tool, so the
   call never ended. That text is now treated as a real hang-up, with the same "has the receptionist wrapped up?" check.
4. **The LLM judge** (below), plus `scripts/clip.py` to jump to any timestamp in a recording.

**Latency** (`scripts/latency_report.py`; receptionist stops → patient starts):

| | v1 median / p90 | v2 median / p90 |
|---|---|---|
| End-of-turn decision | 578 / 579 ms | **462 / 511 ms** |
| LLM first token | 505 / 667 ms | 601 / 851 ms |
| TTS first audio | 185 / 407 ms | 132 / 367 ms |
| **Total pause** | 1.16 / 1.62 s | 1.25 / 1.66 s |

The total is slightly higher because OpenAI's first token was ~100 ms slower this month, measured with no code change
and the same model. The fair comparison is the same-day A/B (same three scenarios, only the setting changed):
**1.30 → 1.22 s median, 1.63 → 1.48 s p90**.

## How it works

![Build pipeline: the caller bot (turn-taking, speech-to-text, LLM, text-to-speech) talks to the AI receptionist over LiveKit Cloud and Twilio, and records both sides](docs/01-build-pipeline.svg)

## How calls are evaluated

![Evaluation loop: scenarios, run calls, record and transcribe, LLM judge, review by ear; bot problems go back to tuning, agent mistakes go to the bug report and are repeated three times for a reproduction rate](docs/02-evaluation-pipeline.svg)

### The LLM judge

[`judge.py`](src/patient_caller/judge.py) has `gpt-4.1` read each transcript and score **the receptionist** (never our
patient) from 1–5 on task completion, factual accuracy, medical safety, privacy, conversation handling and escalation.
It lists each issue with severity and the receptionist's exact words.

- **Quotes are checked in code.** An issue whose quote isn't in the receptionist's lines is dropped, and its timestamp
  comes from the transcript, never from the judge. Dropped issues are still listed for a person to read: bug 1 (the
  missed heart attack) was found there, because the judge quoted the caller.
- **Calls are judged in order**, carrying forward what earlier calls booked and stated (hours, prices, addresses). That
  is how it catches an appointment described with the wrong reason, or an answer that contradicts an earlier call.
- **Judged against an answer key first.** Before use on v2 it was run on the 23 v1 calls, whose 9 bugs were already
  found by hand ([`judge_recall.py`](scripts/judge_recall.py)):

  | Judge | Change | Known bugs caught | Instances | Issues flagged |
  |---|---|---|---|---|
  | gpt-4.1, round 1 | first rubric | 8/9 | 17/22 | 33 |
  | **gpt-4.1, round 2 (used)** | quote the receptionist even for omissions; give the call date; ignore friction the caller caused | **9/9** | 16/22 | 28 |
  | gpt-4.1, round 3 (reverted) | build the booking record from the caller's words | 8/9 | 15/22 | 30 |
  | gpt-5.4 (reasoning) | round-1 rubric | 9/9 | 20/22 | 63 |

  gpt-5.4 caught more but flagged twice as much, and the budget favoured gpt-4.1. About 86% of round 2's flags were real.
- **Limitations.** The judge is a search tool, not a verdict: every reported bug was confirmed by listening. It shares
  a provider with the caller (OpenAI), which risks shared blind spots; the factual rubric, the quote check and listening
  reduce that. It still misses some appointment-reason mix-ups (bug 1 in v1: 2 of 7 instances), and re-runs can differ
  by about one bug even at temperature 0.

## Run it

After the one-time setup below, a single command places every scenario's call, one after another:

```bash
uv run python run_calls.py --all
```

Then score the calls and review them:

```bash
uv run python judge_calls.py --set v2                      # judge every v2 call in order → reports/scorecard-v2-gpt-4.1.md
uv run python scripts/clip.py 115327 00:18 20 --play       # hear a moment of a call (left = receptionist, right = patient)
uv run python scripts/latency_report.py                    # v1 vs v2 latency from the worker logs
uv run python scripts/judge_recall.py gpt-4.1              # how many known v1 bugs the judge catches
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
| `judge-gpt-4.1.json` | The judge's scores and issues (after `judge_calls.py`) |

Worker and per-call logs, with per-turn latency, go to `logs/` (not committed).

## One-time setup

**Tools** (macOS): `brew install uv livekit-cli ffmpeg`, then `uv sync` in this folder, and
`git config core.hooksPath .githooks` to enable the pre-commit check.

**Accounts and keys.** Copy `.env.example` to `.env` and fill it in:

| Variable | Where it comes from |
|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit Cloud project → Settings → API keys (free tier is enough) |
| `DEEPGRAM_API_KEY` | Deepgram console (used for both STT and TTS) |
| `OPENAI_API_KEY` | OpenAI platform (the patient and the judge) |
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
judge_calls.py               score the receptionist on saved calls with the LLM judge → reports/
src/patient_caller/
  agent.py                   the voice pipeline, turn-taking settings, end_call tool, silence handling
  persona.py                 scenario YAML → the patient's system prompt
  speech_guards.py           exact behaviours done in code (transfers, fragments, wrap-up, text filters)
  judge.py                   the judge: rubric, quote check, record carried between calls, scorecard
  dialer.py                  the hard-coded number and the SIP call
  call_files.py              saves recording + transcript; redacts the receptionist's brand name
scenarios/*.yaml             one patient story per file: goal, facts, personality, quirks, success criteria
tests/                       number guard, speech guards, end_call, unfinished-line timer, judge guardrails
scripts/                     clip.py, latency_report.py, judge_recall.py, check_keys.py,
                             check_repo.sh (pre-commit: blocks secrets and banned words)
reports/                     judge scorecards (v1 and v2)
```

To add a scenario, copy any file in `scenarios/` and change the goal, facts and personality; it's picked up automatically.
