"""Check that every key in .env works, without printing any secret.

Run: uv run python scripts/check_keys.py
"""

import asyncio
import os
import urllib.error
import urllib.request

from dotenv import load_dotenv
from livekit import api

load_dotenv()


def http_status(url: str, auth_header: str) -> int:
    req = urllib.request.Request(url, headers={"Authorization": auth_header})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def check_deepgram() -> str:
    key = os.getenv("DEEPGRAM_API_KEY", "")
    if not key:
        return "missing"
    status = http_status("https://api.deepgram.com/v1/projects", f"Token {key}")
    return "OK" if status == 200 else f"FAIL (HTTP {status})"


def check_openai() -> str:
    key = os.getenv("OPENAI_API_KEY", "")
    if not key:
        return "missing"
    status = http_status("https://api.openai.com/v1/models", f"Bearer {key}")
    return "OK" if status == 200 else f"FAIL (HTTP {status})"


async def check_livekit() -> str:
    url = os.getenv("LIVEKIT_URL", "")
    if not (url and os.getenv("LIVEKIT_API_KEY") and os.getenv("LIVEKIT_API_SECRET")):
        return "missing"
    if not url.startswith("wss://"):
        return "FAIL (LIVEKIT_URL should start with wss://)"
    lk = api.LiveKitAPI()  # reads LIVEKIT_URL / _API_KEY / _API_SECRET from env
    try:
        await lk.room.list_rooms(api.ListRoomsRequest())
        return "OK"
    except Exception as e:
        return f"FAIL ({type(e).__name__})"
    finally:
        await lk.aclose()


def main() -> None:
    results = {
        "LiveKit": asyncio.run(check_livekit()),
        "Deepgram": check_deepgram(),
        "OpenAI": check_openai(),
    }
    for name, result in results.items():
        mark = "✓" if result == "OK" else "✗"
        print(f"{mark} {name:9} {result}")
    raise SystemExit(0 if all(r == "OK" for r in results.values()) else 1)


if __name__ == "__main__":
    main()
