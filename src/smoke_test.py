"""Milestone 1 smoke test: verify .env loading and Gemini generate_content API."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

MODEL = "gemini-4-hydrogen"
TIMEOUT_MS = 45_000


def main() -> int:
    """Load GEMINI_API_KEY from .env and run a minimal generate_content check."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(env_path, override=True)

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(
            "Error: GEMINI_API_KEY is not set. Add it to .env in the project root.",
            file=sys.stderr,
        )
        return 1

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=TIMEOUT_MS),
    )

    print(f"Calling {MODEL} via generate_content (timeout={TIMEOUT_MS}ms)...", flush=True)
    response = client.models.generate_content(
        model=MODEL,
        contents="Reply with exactly: Milestone 1 smoke test passed.",
    )

    print(f"Model: {MODEL}")
    print(f"Response: {response.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
