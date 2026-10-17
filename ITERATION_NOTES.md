# Iteration notes

What I heard or measured, what I changed, and whether it helped.

## Round 1: console test (mic, refill scenario), 2026-10-15

**Measured:** response latency (end of receptionist speech → patient starts speaking) was 971–1465 ms, median ~1.2 s.
Breakdown: STT ~270 ms, end-of-turn decision ~600 ms, LLM first token 280–750 ms, TTS first byte 120–280 ms.
The cloud turn detector (`turn-detector-v1`) held correctly through a mid-sentence pause
("I can fix the appointment… this Friday": end-of-turn probability 0.10, so it kept waiting).

| Problem | Cause | Change | Result |
|---|---|---|---|
| 4.1 s silence after "Hope you have a great day." | Turn model unsure (p=0.49 < 0.56), so it waited the full `max_delay` of 3.0 s | `max_delay` 3.0 → 2.0 s | worst case is now ~2.6 s; to confirm on next run |
| "Okay. It looks…" got the reply "Sorry, I didn't catch that. Could you please repeat?" | Turn committed early on "Okay." (p=0.83); patient asked to repeat instead of letting them continue | Prompt rule with examples: unfinished sentence → "Sorry, go ahead." | Text test 5/5 fragments → "Sorry, go ahead."; complete sentences unaffected |
| Endless "Goodbye." / "Goodbye." loop | A pipeline agent replies to every turn; nothing hangs up | Prompt rule against repeated goodbyes (partial fix); `end_call` tool moved from Stage 4 → Stage 2 | Text test: one goodbye, then small talk; real fix pending |

**Kept as-is:** the patient steered back to the refill twice when pushed toward an appointment. That's the behaviour we want.

## Round 2: console re-test with a scripted receptionist, 2026-10-15

**Confirmed fixed:** the closing phrase now gets a reply in 1.2 s (was 4.1 s), and the goodbye now gets a single "Bye!" (no loop).
**Confirmed good:** held through a mid-sentence pause and three long "thinking" pauses (end-of-turn p = 0.007–0.3);
"Let me check" → "Sure." then silence through a 16 s hold; steered back to urgency ("only about three pills left").

| Problem | Cause | Change | Result |
|---|---|---|---|
| "Hello?" after goodbye made the patient restart the call ("Hi, this is Maria Lopez…") | No rule for line checks | Prompt: introduce yourself only once; "Hello?" / "Are you still there?" → "Yes, I'm still here." | Text test 9/9 answer "Yes, I'm still here" with no reintroduction |
| Receptionist said "Sorry, go ahead" → patient volunteered "My pharmacy is the Walgreens." | Model invented something to say | Prompt: if not mid-sentence → "Oh, no, you go ahead." | Text test 3/3 |

**Watching, not changing yet:** a clear question ("…on Thursday. Will that work for you?") scored only p=0.098, so the patient waited the full 2.0 s.
That came from a human voice on a laptop mic. I'll re-check it on real phone audio from the AI receptionist before tuning.

## Round 3: console re-test, full 9-step script, 2026-10-15

All 9 steps passed. Response latency 851–1471 ms on normal turns.
- **Cut-off fragment (first voice test):** "Okay. It looks…" got p=0.004, so it waited the 2.0 s cap, then said "Sorry, go ahead." ✅
- **Barge-in (first voice test):** patient was cut off mid-reply ("No, that's all. Thanks for— [interrupted]"),
  stopped immediately, and then answered the new question ("No, I don't have any allergies."). ✅
- **Goodbye:** after the final "Goodbye." the patient stayed silent, with no loop at all. ✅
- **Steering:** "Oh, I was just calling for a refill. Do I need an appointment for that?" ✅

Stage 1 is complete. The next tuning rounds happen on real phone calls.

## Round 4: hang-up behaviour (text tests, before the first real call), 2026-10-15

Added LiveKit's built-in `EndCallTool` so the goodbye loop ends by actually hanging up.

| Problem | Change | Result |
|---|---|---|
| When to hang up | Prompt: wait until the receptionist wraps up; never hang up mid-information | 12/12 correct: hung up after "anything else?" / "goodbye"; stayed on while they were still talking or working |
| 4/6 hang-ups were silent (tool call with no words) | Prompt: always say a short spoken goodbye in the same reply as `end_call` | 5/6 spoken; the one silent case came after the receptionist had already said goodbye. Watching on real calls |

## Round 5: first real phone calls (explore scenario ×2), 2026-10-16

**Getting connected:** three Twilio rejections before the first ring, all fixed in Twilio settings (no code changes):
`403 Forbidden / 32202 bad credentials` (SIP username mismatch) → `403 No International Permission` (US geo permission off) → connected.
Code fix found along the way: a call that never connects no longer leaves an empty folder in `calls/`.

**Verified:** stereo recording (left = receptionist, right = patient). Speech in each channel lines up with the transcript
timestamps within ~1 s, so the built-in recorder is enough and no Egress fallback is needed. Response latency 0.9–1.5 s on the phone.
`end_call` worked in both calls (spoken goodbye, then hang-up).

**What the line does:** recording notice → "Would you like to create a demo patient profile? I just need your first and last name"
→ assigns DOB "July fourth, two thousand, for demo purposes" → "How may I help you today?"

| Problem (heard on the calls) | Cause | Change | Result (text test vs. the real flow) |
|---|---|---|---|
| Asked only for her name, the patient gave name + both questions in one long turn, and their agent talked over her | Persona said "after the greeting, say who you are and why you're calling" | Answer only the question asked, with a concrete example ("Sure, it's Maria Lopez.") | 6/6 name only (was 3/6) |
| "Oh, I think you got me mixed up with someone else", arguing with the demo DOB | Scenario DOB (1985) conflicted with the system-assigned DOB | Scenario DOB set to July 4, 2000, plus a rule to accept demo details | 6/6 confirm "July fourth, two thousand" (was 0/6) |

## Round 6: first runner calls (new_appointment, weekend_request), 2026-10-16

The one-command runner worked: worker started by itself, two calls in sequence, both saved. new_appointment was a full
2:51 conversation that ended in a confirmed booking.

**What changed on their side:** once our number had made calls, their system identified callers by caller ID
("I see you're calling from the number we have on file. Am I speaking with Maria?"). A caller giving another name was
booked in one call but "not found → transferred to a dead-end line" in the next.

| Problem | Cause | Change | Result |
|---|---|---|---|
| Their agent says its brand name, which ended up in our saved transcripts | We save what we hear | Saved text replaces the brand name with `[company]`; pre-commit pattern widened to spaced variants | 4 files redacted; repo check passes |
| "Hello?" fallback fired over their greeting | Silence listener was attached *after* the recording notice had already played | Listener attached before dialing; timer starts when answered | Unit check: no nudge if they spoke first; two nudges if fully silent |
| Patient kept talking (and once played the support team) during a transfer | Asking an LLM to "say only okay" is unreliable: 4/6 failures | Handled in code: transfer phrases → fixed "Okay, thanks.", LLM skipped (`StopResponse`) | 6 regex tests: real transfers caught, offers ignored |
| LLM once wrote `functions.end_call()` as text (it would be read aloud) | Model occasionally writes the tool call instead of calling it | Streaming TTS text filter strips it; transcript writer too | 2 streaming tests pass, normal speech unchanged |
| Scenarios used different names on one caller ID | One phone number = one patient in their system | 13 scenarios are now Maria Lopez (different reasons and moods, female voices); `name_spelling` deliberately calls as a friend using Maria's phone | Caller-ID flow text test 6/6 |

**Lesson:** behaviour that must be exact (staying silent, never speaking tool syntax) belongs in code. Tone, wording and
goals belong in the prompt.

## Round 7: weekend_request + name_spelling calls, 2026-10-16

Both calls connected (3:04 and 2:06). Median patient response ~1.0 s (fastest 0.66 s).

| Problem | Cause | Change | Result |
|---|---|---|---|
| The receptionist's transfer lines were missing from the transcript | Skipping the turn with `StopResponse` also dropped it from the chat history | Fixed replies now come from an `llm_node` override instead, so the receptionist's line stays in history | Transcript keeps both sides |
| "Hello, this… [interrupted]" at the start of both calls | Not the Hello? timer (0 nudges in the logs): the LLM was answering the recorded "this call may be recorded" notice | `llm_node` returns silence for a notice with no question | Text test 4/4 silent |
| Patient accepted a slot and hung up before the booking was confirmed | LLM decided the goal was done | Own `end_call` tool: refuses unless the receptionist's last line is a wrap-up ("anything else", "goodbye", …) | Unit tests: blocked mid-booking, allowed after wrap-up |
| Occasional silent hang-up (1 in ~5) | LLM calls the tool without speaking | `end_call` says "Okay, thanks. Bye!" itself if the reply had no words | Unit test passes |
| Fake 23–25 s latencies in the log | Latency was measured against an old receptionist line | Only measured when the patient answers a receptionist line | — |

Test suite: 33 tests (number guard, transfer/notice/wrap-up rules, spoken-text filter, end_call behaviour).

## Round 8: full run, 14 scenarios via `run_calls.py --all`, 2026-10-16

14/14 calls connected and completed (1:25–3:39 each), and all 14 ended with the patient hanging up herself. Combined with
earlier calls: 20 calls. Findings in the receptionist are in BUG_REPORT.md (8 bugs + passed checks).

| Problem in our bot | Seen in | Change | Result |
|---|---|---|---|
| Goodbye loop ("No, that's all. Thanks, bye!" ×4) | insurance, weekend_request | A refused `end_call` now returns nothing, so no new reply is triggered | Unit test |
| "Sorry, go ahead" ping-pong: their agent restarted after each fragment and we answered each one | medical_advice (5×) | Prompt rule removed; in code, an unfinished receptionist line (no closing punctuation) gets silence | Tests with real fragments |
| Two replies joined by a line break, once in the receptionist's voice | 9 of 14 calls | `llm_node` output filter keeps only the first paragraph | Tests with real replies; live text test clean |
| Hung up on "You're all set… Would you like a text?" | confused_caller | Wrap-up check now requires the last sentence to not be an open question (except "anything else?") | Unit test |
| Forgot to re-ask a question the agent skipped (the address) | hours_location | Prompt: keep track of your questions and re-ask skipped ones | — |

Tests: 41 passing.

## Round 9: re-ran the 3 calls that had bot glitches, 2026-10-17

`insurance`, `weekend_request` and `medical_advice` again, with the round-8 fixes.

| Problem | Before (round 8 calls) | After (these calls) |
|---|---|---|
| Goodbye loops | 4× "Thanks, bye!" in two calls | 0: one goodbye, then hang-up |
| "Sorry, go ahead" ping-pong | 5× in one call | 0: the bot stayed silent through 22 mid-sentence fragments |
| Two-part replies | 9 of 14 calls | 0 |
| Premature hang-up | — | 1 attempt refused silently, then a proper goodbye after the wrap-up |

The re-runs also reproduced the receptionist's medication-advice bug (2/2 calls) and the appointment-relabelling bug.

**Latency across all phone calls** (200 patient turns, 27 calls; receptionist stops talking → patient starts):
median **1.15 s**, p90 1.62 s. Breakdown (medians): STT 220 ms, end-of-turn decision 578 ms, LLM first token 506 ms,
TTS first audio 186 ms.
