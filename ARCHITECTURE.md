# Architecture

**How it works.** `run_calls.py` starts a LiveKit Agents worker and, for each scenario, creates a LiveKit Cloud room with the
scenario name in the job metadata. The worker starts listening, then dials the one allowed number through LiveKit SIP and a
Twilio Elastic SIP trunk. The call joins the room as a participant, and an `AgentSession` runs the pipeline: Silero VAD and
LiveKit's audio end-of-turn model decide when the receptionist has finished, Deepgram Nova-3 transcribes them,
`gpt-4.1-mini` answers as the patient described in a scenario YAML (goal, facts, personality, quirks), and Deepgram Aura-2
speaks the reply. The patient hangs up herself through an `end_call` tool once the receptionist wraps up. LiveKit's built-in
recorder writes both sides to one stereo OGG on a shared timeline (left = receptionist, right = patient). When the session
ends, the recording, a timestamped transcript and the full event report are copied to `calls/`. Measured over 200 patient
turns in 27 calls, the gap from the receptionist finishing to the patient speaking is **1.15 s median, 1.62 s p90**
(STT 220 ms + end-of-turn 578 ms + LLM first token 506 ms + TTS first audio 186 ms).

**Why it's built this way.** Every choice favours the thing graders hear first: a natural, coherent conversation with
human pacing. That's why latency drove the model choices (fast streaming STT and TTS, a non-reasoning LLM), and why
turn-taking uses a model rather than a fixed silence timer: AI receptionists pause mid-sentence while they "look things up",
and a timer either cuts them off or adds lag. The most important lesson came from listening to the calls: **behaviour that
must be exact belongs in code, not in the prompt.** Prompting the patient to "say only *okay* during a transfer" failed 4
of 6 times (once it even played the support agent), so transfers, mid-sentence fragments, recorded notices, and when it is
polite to hang up are decided in [`speech_guards.py`](src/patient_caller/speech_guards.py), with tests. The prompt handles
what an LLM is good at: personality, wording and steering toward the goal. [ITERATION_NOTES.md](ITERATION_NOTES.md) records
nine rounds of hearing a problem, finding the cause, changing one thing and measuring again.

## Decisions and alternatives

| Area | Choice | Alternatives considered | Why |
|---|---|---|---|
| Phone | Twilio Elastic SIP trunk → LiveKit Cloud SIP | Telnyx (cheaper per minute), LiveKit Phone Numbers | Twilio is LiveKit's best-documented trunk. LiveKit Phone Numbers only supports **inbound** calls today. Cost differences are cents at this volume |
| Media server | LiveKit Cloud (free tier) | Self-hosted LiveKit + SIP | No NAT/UDP setup. Includes SIP, dispatch, the turn-detector model and the session recorder |
| STT | Deepgram Nova-3, streaming | OpenAI `gpt-4o-transcribe`, AssemblyAI | ~220 ms to a final transcript on 8 kHz phone audio. Punctuated output, which the fragment rule relies on |
| LLM | OpenAI `gpt-4.1-mini`, temperature 0.8 | `gpt-5.4-mini` (reasoning), Claude Haiku, Llama on Groq | Non-reasoning model: ~0.5 s to first token, with reliable tool calls and role-play. Reasoning models add time before the first word. Temperature keeps repeated scenarios from sounding scripted |
| TTS | Deepgram Aura-2 (13 different voices across scenarios) | Cartesia Sonic, ElevenLabs Flash, OpenAI TTS | ~190 ms to first audio and natural phone voices, on the same key as STT. Cartesia was the first choice, but its sign-up was down; swapping is one line |
| Turn detection | Silero VAD + LiveKit `turn-detector-v1` (audio model). Endpointing 0.5 s min, 2.0 s max | Fixed silence timeout; Deepgram endpointing | Waits through "let me check…" pauses, then answers quickly after a real question. `max_delay` was lowered from 3.0 s after a 4 s silence was heard in testing |
| Interruptions | Interruption needs ≥0.5 s and ≥2 words. False-interruption resume on. Preemptive LLM generation on | Interruptions off | The patient stops when talked over, ignores "mm-hm" and line noise, and starts thinking before the turn is confirmed. The `impatient_interrupter` scenario flips this to reply at the first pause, to test the receptionist's barge-in handling |
| Exact behaviours | An `llm_node` override returns fixed replies; a custom `end_call` refuses to hang up until the receptionist wraps up | Prompt rules only; `StopResponse` | Deterministic and testable. `StopResponse` was tried first, but it dropped the receptionist's line from the transcript |
| Recording | LiveKit's built-in session recorder (stereo, one timeline) | Egress to a storage bucket; Twilio trunk recording | No extra account. Sync verified on the first call (speech per channel matches transcript timestamps within ~1 s) |
| Safety | The number is a constant, with no way to pass another; 5-minute SIP cap; any job end deletes the room (hangs up) | — | A bug in our code can't call anyone else or leave a call running |

## Known limits
- The receptionist identifies callers by caller ID and keeps their appointments between calls. All calls come from one
  number, so later calls see bookings made by earlier ones. That was useful for finding bugs, but it means calls aren't independent.
- Bugs come from transcripts plus listening. The transcript is our STT's hearing of the receptionist, so names and dates
  are confirmed by ear before they go in the report.
