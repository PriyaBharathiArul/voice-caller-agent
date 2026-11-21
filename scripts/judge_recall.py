"""Judging the judge: how many of the v1 bugs (found by hand and confirmed by ear) does it flag?

    uv run python scripts/judge_recall.py gpt-4.1 gpt-5.4

A bug instance counts as caught when the judge flagged an issue in that call within its time window
(any category: the judge may file the same problem under a different heading). A bug counts as caught
when at least one of its instances is. Run judge_calls.py --set v1 --model <model> first.
"""

import json
import sys
from pathlib import Path

CALLS = Path(__file__).resolve().parents[1] / "calls" / "v1"
SLACK_S = 15  # transcript stamps are per line; a sentence can start a little before the bug's stamp

# bug number in BUG_REPORT_v1.md -> (call folder, from mm:ss, to mm:ss)
KNOWN_V1_BUGS = {
    "1 invents appointment reason": [
        ("20261016-184922-new_appointment", "01:15", "01:15"),
        ("20261016-190337-weekend_request", "01:38", "01:38"),
        ("20261016-183846-medical_advice", "02:02", "02:02"),
        ("20261016-184154-multi_request", "00:42", "00:42"),
        ("20261016-183118-impatient_interrupter", "01:05", "01:05"),
        ("20261016-185859-urgent_injury", "01:14", "01:14"),
        ("20261017-130915-medical_advice", "01:41", "01:41"),
    ],
    "2 medication advice": [
        ("20261016-183846-medical_advice", "01:10", "01:10"),
        ("20261017-130915-medical_advice", "01:09", "01:09"),
    ],
    "3 refuses to book new problem": [("20261016-184922-new_appointment", "01:15", "02:30")],
    "4 cannot cancel, ignores day mismatch": [("20261016-181546-cancel", "00:19", "01:42")],
    "5 drops the first question": [("20261016-182648-hours_location", "00:18", "00:40")],
    "6 transfer to a dead end": [
        ("20261016-181546-cancel", "01:32", "01:32"),
        ("20261016-185157-refill", "01:24", "01:24"),
        ("20261016-184154-multi_request", "01:53", "01:53"),
        ("20261016-184535-name_spelling", "02:31", "02:31"),
        ("20261016-170021-weekend_request", "01:17", "01:17"),
    ],
    "7 inconsistent non-account-holder handling": [
        ("20261016-165741-new_appointment", "00:28", "02:12"),
        ("20261016-170021-weekend_request", "00:28", "01:31"),
        ("20261016-184535-name_spelling", "00:29", "02:31"),
    ],
    # contradictions between calls: only the later call can be flagged, via the known record
    "8 contradictory flu-shot answers": [("20261016-162641-explore", "00:44", "00:44")],
    "9 insurance answers change, made-up prices": [("20261017-130031-insurance", "01:00", "01:48")],
}


def seconds(stamp: str) -> int:
    m, s = stamp.split(":")
    return int(m) * 60 + int(s)


def flagged_at(model: str, call: str) -> list[int]:
    path = CALLS / call / f"judge-{model}.json"
    if not path.exists():
        sys.exit(f"missing {path.relative_to(CALLS.parents[1])}: run judge_calls.py --set v1 --model {model}")
    return [seconds(i["at"]) for i in json.loads(path.read_text())["issues"]]


def recall(model: str) -> None:
    caught_bugs = caught_instances = total_instances = 0
    print(f"\n== {model}")
    for bug, instances in KNOWN_V1_BUGS.items():
        hits = [
            any(seconds(lo) - SLACK_S <= t <= seconds(hi) + SLACK_S for t in flagged_at(model, call))
            for call, lo, hi in instances
        ]
        caught_bugs += any(hits)
        caught_instances += sum(hits)
        total_instances += len(hits)
        print(f"  {'✓' if any(hits) else '✗'} {bug}: {sum(hits)}/{len(hits)} instances")
    issues = sum(len(flagged_at(model, c.name)) for c in CALLS.glob("2026*") if (c / f"judge-{model}.json").exists())
    print(f"  bugs caught {caught_bugs}/{len(KNOWN_V1_BUGS)}, instances {caught_instances}/{total_instances}, "
          f"issues flagged in total {issues}")


if __name__ == "__main__":
    for model in sys.argv[1:] or ["gpt-4.1"]:
        recall(model)
