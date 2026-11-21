"""Cut a short clip out of a call recording, to check a transcript line by ear.

    python scripts/clip.py 184922 01:15            # 10 s from 01:13 (2 s lead-in), both sides
    python scripts/clip.py 184922 01:15 20 --side receptionist --play

The call can be given as its folder name or any unique part of it. Recordings are stereo:
left = receptionist, right = patient. Clips are written to clips/ as .wav (gitignored).
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALLS_DIR = ROOT / "calls"
CLIPS_DIR = ROOT / "clips"
LEAD_IN = 2  # start a little early so the line isn't cut mid-word
CHANNEL = {"both": None, "receptionist": "c0", "patient": "c1"}


def find_call(name: str) -> Path:
    matches = [p for p in CALLS_DIR.rglob("recording.ogg") if name in p.parent.name]
    if len(matches) != 1:
        found = ", ".join(sorted(p.parent.name for p in matches)) or "none"
        sys.exit(f"'{name}' must match exactly one call folder (matched: {found})")
    return matches[0]


def to_seconds(stamp: str) -> int:
    minutes, _, seconds = stamp.rpartition(":")
    return int(minutes or 0) * 60 + int(seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("call", help="call folder name, or a unique part of it")
    parser.add_argument("at", help="transcript timestamp, mm:ss")
    parser.add_argument("seconds", nargs="?", type=int, default=10, help="clip length (default 10)")
    parser.add_argument("--side", choices=CHANNEL, default="both", help="which speaker to keep")
    parser.add_argument("--play", action="store_true", help="play the clip after cutting it (macOS)")
    args = parser.parse_args()

    recording = find_call(args.call)
    start = max(0, to_seconds(args.at) - LEAD_IN)
    CLIPS_DIR.mkdir(exist_ok=True)
    out = CLIPS_DIR / f"{recording.parent.name}_{args.at.replace(':', '')}_{args.side}.wav"

    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(args.seconds), "-i", str(recording)]
    if CHANNEL[args.side]:
        cmd += ["-af", f"pan=mono|c0={CHANNEL[args.side]}"]
    subprocess.run([*cmd, str(out)], check=True)
    print(out.relative_to(ROOT))

    if args.play and shutil.which("afplay"):
        subprocess.run(["afplay", str(out)], check=False)


if __name__ == "__main__":
    main()
