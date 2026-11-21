"""Score the receptionist on saved calls with an LLM judge (see src/patient_caller/judge.py).

    uv run python judge_calls.py --set v2                    # every v2 call, in time order
    uv run python judge_calls.py --set v1 --model gpt-5.4    # the v1 calls, with another judge model

Calls are judged in time order, because each call's confirmed bookings and stated facts are passed
on to the next one. Writes calls/<call>/judge-<model>.json and reports/scorecard-<set>-<model>.md.
The judge's issues are candidates: confirm each one by ear (scripts/clip.py) before reporting it.
"""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from patient_caller.call_files import CALLS_DIR
from patient_caller.judge import KnownRecord, judge_call, openai_complete, save_verdict, scorecard

load_dotenv()

ROOT = Path(__file__).resolve().parent
SETS = {
    "v1": lambda: sorted((CALLS_DIR / "v1").glob("2026*")),
    # the tuning calls come first: they booked appointments the later calls run into
    "v2": lambda: sorted([*(CALLS_DIR / "v2-tuning").glob("2026*"), *CALLS_DIR.glob("2026*")], key=lambda p: p.name),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=SETS, required=True, help="which calls to judge")
    parser.add_argument("--model", default="gpt-4.1", help="OpenAI judge model (default gpt-4.1)")
    parser.add_argument("--report-only", action="store_true",
                        help="rebuild the scorecard from saved judge files, without calling the model")
    args = parser.parse_args()

    calls = [c for c in SETS[args.set]() if (c / "transcript.txt").exists()]
    verdicts = []
    if args.report_only:
        verdicts = [json.loads((c / f"judge-{args.model}.json").read_text())
                    for c in calls if (c / f"judge-{args.model}.json").exists()]
    else:
        complete, record = openai_complete(args.model), KnownRecord()
        for n, call in enumerate(calls, 1):
            verdict = judge_call(call, record, complete, args.model)
            save_verdict(call, verdict, f"judge-{args.model}.json")
            verdicts.append(verdict)
            print(f"[{n}/{len(calls)}] {call.name}: {len(verdict['issues'])} issues"
                  f" ({len(verdict['dropped_issues'])} dropped: quote not found)")

    report = ROOT / "reports" / f"scorecard-{args.set}-{args.model}.md"
    report.parent.mkdir(exist_ok=True)
    report.write_text(scorecard(verdicts, f"Receptionist scorecard: {args.set} calls, judged by {args.model}"))
    print(f"\nScorecard: {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
