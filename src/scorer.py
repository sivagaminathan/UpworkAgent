"""Milestone 3: Upwork job discovery via MCP and Gemini-powered scoring."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, Field

from src.mcp_client import open_upwork_session

MODEL = "gemini-4-hydrogen"
TIMEOUT_MS = 20_000
ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE_PATH = ROOT_DIR / "profile.yaml"


class JobScore(BaseModel):
    """Structured evaluation of an Upwork job posting against profile.yaml."""

    score: int = Field(..., ge=0, le=100, description="Fit score from 0 to 100.")
    red_flags: list[str] = Field(
        default_factory=list,
        description="Potential risks, mismatches, or exclusion triggers.",
    )
    estimated_connects_worth: bool = Field(
        ...,
        description="Whether this job is worth spending Upwork Connects on.",
    )
    reasoning: str = Field(..., description="Concise 1-2 sentence explanation of the score.")


class ScoredJob(BaseModel):
    """A job posting paired with its structured score."""

    job_id: str
    title: str
    budget_or_rate: str
    evaluation: JobScore


MOCK_JOBS: list[dict[str, Any]] = [
    {
        "id": "~01mockpythonagent001",
        "title": "Build Python AI Agent with MCP & FastAPI Backend",
        "job_type": "hourly",
        "hourly_rate": "$70-$95/hr",
        "description": (
            "Looking for an experienced Python engineer to build an internal AI agent "
            "using FastAPI, structured outputs, and MCP tool integrations. Payment verified."
        ),
        "skills": ["Python", "FastAPI", "LLM Agents"],
        "client_payment_verified": True,
    },
    {
        "id": "~01mockequitytrap002",
        "title": "Need Full SaaS Clone in Python - Equity Only + Unpaid Test Task",
        "job_type": "fixed",
        "budget": "$150",
        "description": (
            "Build a complete multi-tenant SaaS app. Equity only for MVP, "
            "must complete an unpaid test task before interview."
        ),
        "skills": ["Python"],
        "client_payment_verified": False,
    },
]


def load_profile(profile_path: Path = DEFAULT_PROFILE_PATH) -> dict[str, Any]:
    """Load freelancer preferences from profile.yaml."""
    if not profile_path.exists():
        raise FileNotFoundError(f"Profile file not found: {profile_path}")
    data = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid profile format in {profile_path}")
    return data


def _extract_tool_json(result: Any) -> Any:
    """Parse JSON text from an MCP CallToolResult."""
    texts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            texts.append(text)
    raw = "\n".join(texts).strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw_text": raw}


def _select_freelancer_org_uid(accounts_payload: Any) -> str:
    """Pick the freelancer org_uid from upwork__list_accounts output."""
    accounts = []
    if isinstance(accounts_payload, dict):
        accounts = accounts_payload.get("accounts") or accounts_payload.get("data") or []
    elif isinstance(accounts_payload, list):
        accounts = accounts_payload

    for acct in accounts:
        if not isinstance(acct, dict):
            continue
        role_label = str(acct.get("role_label", "")).lower()
        role = str(acct.get("role", "")).lower()
        if "freelancer" in role_label or "freelancer" in role:
            uid = acct.get("org_uid")
            if uid:
                return str(uid)

    for acct in accounts:
        if isinstance(acct, dict) and acct.get("org_uid"):
            return str(acct["org_uid"])

    raise RuntimeError("Could not find an Upwork org_uid from upwork__list_accounts.")


def _extract_jobs_list(jobs_payload: Any) -> list[dict[str, Any]]:
    """Normalize job list from upwork__find_jobs response."""
    if isinstance(jobs_payload, list):
        return [j for j in jobs_payload if isinstance(j, dict)]
    if isinstance(jobs_payload, dict):
        for key in ("jobs", "results", "items", "data"):
            val = jobs_payload.get(key)
            if isinstance(val, list):
                return [j for j in val if isinstance(j, dict)]
    return []


def _format_budget_or_rate(job: dict[str, Any]) -> str:
    """Extract a readable budget or hourly rate string from a job dict."""
    for key in ("hourly_rate", "budget", "amount", "rate", "compensation"):
        val = job.get(key)
        if val:
            if isinstance(val, dict):
                return json.dumps(val)
            return str(val)
    return str(job.get("job_type", "N/A"))


async def fetch_live_jobs(
    profile: dict[str, Any],
    query: str | None,
    limit: int,
    smart_search: bool,
) -> list[dict[str, Any]]:
    """Fetch read-only job postings from Upwork MCP using org_uid."""
    print("Fetching jobs from Upwork MCP...", flush=True)
    async with open_upwork_session() as session:
        accounts_res = await session.call_tool("upwork__list_accounts", {})
        accounts_data = _extract_tool_json(accounts_res)
        org_uid = _select_freelancer_org_uid(accounts_data)

        if smart_search:
            params: dict[str, Any] = {"limit": limit}
            if profile.get("verified_payment_only"):
                params["verified_payment_only"] = True
            action = "smart_search"
        else:
            keywords = query or " ".join(profile.get("preferred_keywords", [])[:1]) or "Python"
            params = {
                "query": keywords,
                "limit": limit,
                "include_full_details": True,
            }
            hourly_min = profile.get("target_rate", {}).get("hourly_min")
            if hourly_min:
                params["rate_min"] = hourly_min
            if profile.get("verified_payment_only"):
                params["verified_payment_only"] = True
            action = "search"

        jobs_res = await session.call_tool(
            "upwork__find_jobs",
            {"action": action, "org_uid": org_uid, "params": params},
        )
        jobs_data = _extract_tool_json(jobs_res)
        return _extract_jobs_list(jobs_data)


def _flatten_skills(raw_skills: Any) -> list[str]:
    """Flatten skills whether profile.yaml stores a list or categorized dict."""
    if isinstance(raw_skills, list):
        return [str(s).lower() for s in raw_skills]
    if isinstance(raw_skills, dict):
        flattened: list[str] = []
        for val in raw_skills.values():
            if isinstance(val, list):
                flattened.extend(str(s).lower() for s in val)
        return flattened
    return []


def _fallback_score_job(job: dict[str, Any], profile: dict[str, Any], reason_prefix: str) -> JobScore:
    """Deterministic local heuristic used in --mock mode or on Gemini API timeout."""
    text = f"{job.get('title', '')} {job.get('description', '')}".lower()
    skills = _flatten_skills(profile.get("skills", []))
    exclusions = [str(e).lower() for e in profile.get("exclusions", [])]

    matched = [s for s in skills if s in text]
    red_flags = [f"Matches exclusion: {e}" for e in exclusions if e in text]
    if job.get("client_payment_verified") is False:
        red_flags.append("Unverified client payment")

    score = min(100, 40 + len(matched) * 15 - len(red_flags) * 25)
    score = max(0, score)
    worth = score >= 65 and not red_flags
    reasoning = (
        f"{reason_prefix} Matched {len(matched)} skill(s); "
        f"found {len(red_flags)} red flag(s)."
    )
    return JobScore(
        score=score,
        red_flags=red_flags,
        estimated_connects_worth=worth,
        reasoning=reasoning,
    )


def score_job_with_gemini(
    client: genai.Client,
    job: dict[str, Any],
    profile: dict[str, Any],
) -> JobScore:
    """Score a single job posting with Gemini using structured Pydantic output."""
    prompt = (
        "You are evaluating an Upwork job posting for a freelancer.\n"
        f"Freelancer profile:\n{yaml.safe_dump(profile, sort_keys=False)}\n"
        f"Job posting:\n{json.dumps(job, indent=2, default=str)[:6000]}\n\n"
        "Return a JSON object matching the schema with: score (0-100), "
        "red_flags (list of strings), estimated_connects_worth (boolean), "
        "and reasoning (1-2 concise sentences)."
    )
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=genai_types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=JobScore,
        ),
    )
    return JobScore.model_validate_json(response.text)


def score_jobs(
    jobs: list[dict[str, Any]],
    profile: dict[str, Any],
    use_mock: bool = False,
    no_llm: bool = False,
) -> list[ScoredJob]:
    """Score and rank all fetched jobs, failing fast to local heuristic on 429/504."""
    llm_disabled = use_mock or no_llm
    client: genai.Client | None = None
    if not llm_disabled:
        load_dotenv(ROOT_DIR / ".env", override=True)
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env (or pass --mock / --no-llm).")
        client = genai.Client(
            api_key=api_key,
            http_options=genai_types.HttpOptions(timeout=TIMEOUT_MS),
        )

    scored: list[ScoredJob] = []
    total = len(jobs)
    for idx, job in enumerate(jobs, start=1):
        job_id = str(job.get("id") or job.get("job_id") or job.get("uid") or "unknown")
        title = str(job.get("title") or "Untitled")
        budget_or_rate = _format_budget_or_rate(job)
        print(f"Scoring job {idx}/{total}: {job_id}...", flush=True)

        if use_mock:
            evaluation = _fallback_score_job(job, profile, "[Mock heuristic]")
        elif llm_disabled or client is None:
            evaluation = _fallback_score_job(job, profile, "[Local heuristic]")
        else:
            try:
                evaluation = score_job_with_gemini(client, job, profile)
            except (genai_errors.ServerError, genai_errors.APIError, TimeoutError) as exc:
                llm_disabled = True
                print(
                    f"Warning: Gemini scoring failed on {job_id} ({exc}). "
                    "Disabling LLM calls for the rest of this run; using local heuristic.",
                    file=sys.stderr,
                    flush=True,
                )
                evaluation = _fallback_score_job(job, profile, "[Gemini fallback]")

        scored.append(
            ScoredJob(
                job_id=job_id,
                title=title,
                budget_or_rate=budget_or_rate,
                evaluation=evaluation,
            )
        )

    scored.sort(key=lambda item: item.evaluation.score, reverse=True)
    return scored


def print_ranked_table(scored_jobs: list[ScoredJob]) -> None:
    """Print scored jobs as a ranked terminal table."""
    if not scored_jobs:
        print("No jobs found.")
        return

    header = f"{'Rank':<5} {'Score':<6} {'Worth':<6} {'Rate/Budget':<16} {'Job ID':<24} {'Title'}"
    print("\n" + header)
    print("-" * len(header) + "-" * 25)
    for idx, item in enumerate(scored_jobs, start=1):
        worth = "YES" if item.evaluation.estimated_connects_worth else "NO"
        title = item.title[:50] + ("..." if len(item.title) > 50 else "")
        rate = item.budget_or_rate[:15]
        print(
            f"{idx:<5} {item.evaluation.score:<6} {worth:<6} "
            f"{rate:<16} {item.job_id:<24} {title}"
        )
        print(f"      Reasoning: {item.evaluation.reasoning}")
        if item.evaluation.red_flags:
            print(f"      Red Flags: {', '.join(item.evaluation.red_flags)}")


def main() -> int:
    """CLI entrypoint for Milestone 3: Job Discovery & Scoring."""
    parser = argparse.ArgumentParser(description="Discover and score Upwork jobs.")
    parser.add_argument("--query", type=str, default=None, help="Search query override.")
    parser.add_argument("--limit", type=int, default=5, help="Max jobs to fetch (1-10).")
    parser.add_argument(
        "--smart",
        action="store_true",
        help="Use Upwork smart_search recommendations instead of keyword search.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run with mock jobs and local heuristic scoring (no network/Gemini required).",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip Gemini calls and score immediately with the local heuristic.",
    )
    args = parser.parse_args()

    profile = load_profile()
    if args.mock:
        jobs = MOCK_JOBS
    else:
        jobs = asyncio.run(
            fetch_live_jobs(
                profile=profile,
                query=args.query,
                limit=max(1, min(10, args.limit)),
                smart_search=args.smart,
            )
        )

    scored = score_jobs(jobs=jobs, profile=profile, use_mock=args.mock, no_llm=args.no_llm)
    print_ranked_table(scored)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
