"""Latency before/after: how fast the patient answers once the receptionist stops talking.

    uv run python scripts/latency_report.py                        # v1 (October) vs v2 (all runs since the change)
    uv run python scripts/latency_report.py "before=logs/worker-20261120-105345.log" "after=logs/worker-20261120-110534.log"

Reads the per-turn numbers the worker writes to logs/worker-*.log (logs/ stays local, not committed):
  response   receptionist stops -> patient starts speaking (what the caller hears as the pause)
  stt        speech-to-text finishing the receptionist's last words
  eot        end-of-turn decision (waiting to be sure they're done)
  llm_ttft   LLM first token
  tts_ttfb   text-to-speech first audio
"""

import glob
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METRICS = ["response", "stt", "eot", "llm_ttft", "tts_ttfb"]
V2_FROM = "worker-20261120-110534"  # first worker with the v2 turn-taking (VAD silence 0.55 -> 0.3 s)


def default_groups() -> dict[str, list[str]]:
    logs = sorted(glob.glob(str(ROOT / "logs" / "worker-*.log")))
    return {
        "v1": [p for p in logs if Path(p).name.startswith("worker-202610")],
        "v2": [p for p in logs if Path(p).name >= V2_FROM],
    }


def values(paths: list[str], metric: str) -> list[int]:
    return sorted(int(v) for p in paths for v in re.findall(rf"\b{metric}=(\d+)ms", Path(p).read_text()))


def p90(xs: list[int]) -> int:
    return xs[int(0.9 * (len(xs) - 1))]


def main() -> None:
    groups = dict(arg.split("=", 1) for arg in sys.argv[1:]) if sys.argv[1:] else None
    groups = {k: sorted(glob.glob(str(ROOT / v))) for k, v in groups.items()} if groups else default_groups()
    names = list(groups)
    header = f"{'':10}" + "".join(f"{n + ' median':>16}{n + ' p90':>14}" for n in names)
    print(header + "\n" + "-" * len(header))
    for metric in METRICS:
        row = f"{metric:10}"
        for name in names:
            xs = values(groups[name], metric)
            row += f"{f'{statistics.median(xs):.0f} ms':>16}{f'{p90(xs)} ms':>14}" if xs else f"{'-':>16}{'-':>14}"
        print(row)
    print("\nturns measured: " + ", ".join(f"{n} {len(values(groups[n], 'response'))}" for n in names))


if __name__ == "__main__":
    main()
