"""Run patient calls, one at a time. Starts its own worker, so this is the only command you need:

    uv run python run_calls.py --scenario refill              # one call
    uv run python run_calls.py --scenario cancel --scenario insurance
    uv run python run_calls.py --all                          # every scenario except the warm-up
    uv run python run_calls.py --list

Each call is saved to calls/<timestamp>-<scenario>/ (recording.ogg, transcript.txt, session_report.json).
There is intentionally no option for the phone number: it is fixed in patient_caller/dialer.py.
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from livekit import api

from patient_caller.call_files import CALLS_DIR
from patient_caller.persona import SCENARIOS_DIR, load_scenario

load_dotenv()

ROOT = Path(__file__).resolve().parent
WARM_UP = {"explore"}  # short first-contact scenario, left out of --all
CALL_TIMEOUT_S = 7 * 60  # the SIP call itself is capped at 5 min; this is a safety net
PAUSE_BETWEEN_CALLS_S = 5


def start_worker() -> subprocess.Popen:
    log_path = ROOT / "logs" / f"worker-{time.strftime('%Y%m%d-%H%M%S')}.log"
    log_path.parent.mkdir(exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-m", "patient_caller.agent", "dev"],
        cwd=ROOT, stdout=log_path.open("w"), stderr=subprocess.STDOUT,
    )
    print(f"Starting worker (log: {log_path.relative_to(ROOT)}) ...")
    deadline = time.time() + 60
    while time.time() < deadline:
        if "registered worker" in log_path.read_text():
            print("Worker ready.")
            return proc
        if proc.poll() is not None:
            sys.exit(f"Worker exited early. See {log_path}")
        time.sleep(0.5)
    proc.terminate()
    sys.exit(f"Worker didn't register within 60s. See {log_path}")


async def run_call(lk: api.LiveKitAPI, scenario: str) -> Path | None:
    started = time.time()
    room = f"call-{scenario}-{time.strftime('%Y%m%d-%H%M%S')}"
    await lk.agent_dispatch.create_dispatch(
        api.CreateAgentDispatchRequest(
            agent_name="patient-caller", room=room,
            metadata=json.dumps({"scenario": scenario, "dial": True}),
        )
    )
    print(f"  calling ({room}) ...", flush=True)

    # The worker deletes the room when the call ends, so wait for it to disappear.
    await asyncio.sleep(10)
    while time.time() - started < CALL_TIMEOUT_S:
        rooms = await lk.room.list_rooms(api.ListRoomsRequest(names=[room]))
        if not rooms.rooms:
            break
        await asyncio.sleep(3)
    else:
        print("  timed out, ending the call")
        await lk.room.delete_room(api.DeleteRoomRequest(room=room))

    await asyncio.sleep(3)  # let the worker finish writing files
    saved = [d for d in CALLS_DIR.glob(f"*-{scenario}") if d.stat().st_mtime >= started]
    return max(saved, key=lambda d: d.stat().st_mtime) if saved else None


async def run_all(scenarios: list[str]) -> None:
    results = []
    async with api.LiveKitAPI() as lk:
        for i, scenario in enumerate(scenarios, 1):
            print(f"[{i}/{len(scenarios)}] {scenario}")
            folder = await run_call(lk, scenario)
            print(f"  -> {folder.relative_to(ROOT) if folder else 'nothing saved (call did not connect?)'}")
            results.append((scenario, folder))
            if i < len(scenarios):
                await asyncio.sleep(PAUSE_BETWEEN_CALLS_S)

    print("\nSummary")
    for scenario, folder in results:
        print(f"  {'OK  ' if folder else 'FAIL'} {scenario:22} {folder.name if folder else ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--scenario", action="append", default=[], help="scenario name (repeatable)")
    parser.add_argument("--all", action="store_true", help="run every scenario except the warm-up")
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    parser.add_argument("--no-worker", action="store_true", help="use a worker you started yourself")
    args = parser.parse_args()

    available = sorted(p.stem for p in SCENARIOS_DIR.glob("*.yaml"))
    if args.list:
        print("\n".join(available))
        return
    scenarios = [s for s in available if s not in WARM_UP] if args.all else args.scenario
    if not scenarios:
        parser.error("pass --scenario NAME (repeatable) or --all")
    for s in scenarios:
        load_scenario(s)  # fail fast on a typo, before any call is placed

    worker = None if args.no_worker else start_worker()
    try:
        asyncio.run(run_all(scenarios))
    finally:
        if worker:
            worker.terminate()
            worker.wait(timeout=20)


if __name__ == "__main__":
    main()
