"""Milestone 5: End-to-end Upwork Job Scout & Proposal CLI with [y/N] submit gate."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from typing import Any

from src.drafter import (
    MOCK_JOB_DETAILS,
    ProposalDraft,
    fetch_job_details,
    generate_draft,
    save_draft_markdown,
)
from src.mcp_client import open_upwork_session
from src.scorer import (
    MOCK_JOBS,
    _extract_tool_json,
    _select_freelancer_org_uid,
    fetch_live_jobs,
    load_profile,
    print_ranked_table,
    score_jobs,
)

CANCEL_MESSAGE = "Cancelled — nothing was sent to Upwork."


def _prompt_confirm(prompt: str) -> bool:
    """Prompt for explicit [y/N] confirmation; defaults to False."""
    try:
        answer = input(prompt).strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def _default_bid_amount(job: dict[str, Any], profile: dict[str, Any]) -> float:
    """Infer a sensible default bid amount from job budget or profile target_rate."""
    budget_text = str(job.get("budget") or job.get("hourly_rate") or "")
    match = re.search(r"(\d+(?:\.\d+)?)", budget_text.replace(",", ""))
    if match:
        return float(match.group(1))
    target = profile.get("target_rate") or {}
    return float(target.get("hourly_preferred") or target.get("hourly_min") or 75.0)


def _prompt_bid_amount(default_amount: float) -> float:
    """Let the user accept the default bid amount or enter a custom number."""
    raw = input(f"Bid / rate amount [{default_amount:g}]: ").strip()
    if not raw:
        return default_amount
    return float(raw)


def _build_create_payload(
    org_uid: str,
    job_id: str,
    draft: ProposalDraft,
    charged_amount: float,
) -> dict[str, Any]:
    """Build the exact upwork__manage_proposals(action='create') payload."""
    params: dict[str, Any] = {
        "job_reference": job_id,
        "cover_letter": draft.cover_letter[:5000],
        "charged_amount": charged_amount,
    }
    if draft.screening_answers:
        params["answers"] = [
            {"question": item.question, "answer": item.answer}
            for item in draft.screening_answers
        ]
    return {
        "action": "create",
        "org_uid": org_uid,
        "params": params,
    }


async def _resolve_live_org_uid() -> str:
    """Fetch the freelancer org_uid from upwork__list_accounts."""
    async with open_upwork_session() as session:
        res = await session.call_tool("upwork__list_accounts", {})
        return _select_freelancer_org_uid(_extract_tool_json(res))


async def _call_manage_proposals(payload: dict[str, Any]) -> dict[str, Any]:
    """Invoke upwork__manage_proposals with the given payload."""
    async with open_upwork_session() as session:
        res = await session.call_tool("upwork__manage_proposals", payload)
        data = _extract_tool_json(res)
        return data if isinstance(data, dict) else {"raw": data}


def _needs_policy_acknowledgment(preview: dict[str, Any]) -> bool:
    """Return True if Upwork requires acknowledge_policy before creating a preview."""
    return not _extract_preview_id(preview) and "acknowledge_policy" in json.dumps(preview).lower()


async def _call_confirm_preview(org_uid: str, preview_id: str) -> dict[str, Any]:
    """Invoke upwork__confirm_preview to finalize a previewed proposal."""
    confirm_payload = {
        "action": "confirm",
        "org_uid": org_uid,
        "params": {
            "type": "proposal",
            "preview_id": preview_id,
        },
    }
    async with open_upwork_session() as session:
        res = await session.call_tool("upwork__confirm_preview", confirm_payload)
        data = _extract_tool_json(res)
        return data if isinstance(data, dict) else {"raw": data}


def _select_job_interactive(scored_jobs: list[Any]) -> str | None:
    """Prompt the user to pick a ranked job or quit."""
    if not scored_jobs:
        print("No jobs available to select.")
        return None
    while True:
        choice = input(f"\nSelect job rank (1-{len(scored_jobs)}) or 'q' to quit: ").strip().lower()
        if choice in {"q", "quit", "exit", ""}:
            return None
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(scored_jobs):
                return str(scored_jobs[idx - 1].job_id)
        print(f"Please enter a number between 1 and {len(scored_jobs)}, or 'q'.")


def _extract_preview_id(preview: dict[str, Any]) -> str:
    """Extract preview_id from an Upwork MCP preview response."""
    if preview.get("preview_id"):
        return str(preview["preview_id"])
    for key in ("preview", "data", "result"):
        inner = preview.get(key)
        if isinstance(inner, dict) and inner.get("preview_id"):
            return str(inner["preview_id"])
    return ""


def main() -> int:
    """Interactive CLI: discover -> score -> select -> draft -> review -> confirm."""
    parser = argparse.ArgumentParser(description="Upwork Job Scout & Proposal Agent.")
    parser.add_argument("--query", type=str, default=None, help="Search query override.")
    parser.add_argument("--limit", type=int, default=5, help="Max jobs to fetch (1-10).")
    parser.add_argument(
        "--smart",
        action="store_true",
        help="Use Upwork smart_search recommendations.",
    )
    parser.add_argument(
        "--job-id",
        type=str,
        default=None,
        help="Skip discovery and draft/review directly for a specific job ID.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run the entire flow offline with mock data (never touches Upwork).",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip Gemini calls and use local heuristic/template immediately.",
    )
    args = parser.parse_args()

    profile = load_profile()

    if args.job_id:
        selected_job_id = args.job_id
    else:
        jobs = (
            MOCK_JOBS
            if args.mock
            else asyncio.run(
                fetch_live_jobs(
                    profile=profile,
                    query=args.query,
                    limit=max(1, min(10, args.limit)),
                    smart_search=args.smart,
                )
            )
        )
        scored = score_jobs(
            jobs=jobs,
            profile=profile,
            use_mock=args.mock,
            no_llm=args.no_llm,
        )
        print_ranked_table(scored)
        selected_job_id = _select_job_interactive(scored)
        if not selected_job_id:
            print(CANCEL_MESSAGE)
            return 0

    if args.mock:
        job = {**MOCK_JOB_DETAILS, "id": selected_job_id}
        org_uid = "mock-org-uid"
    else:
        job = asyncio.run(fetch_job_details(selected_job_id))
        org_uid = asyncio.run(_resolve_live_org_uid())

    draft = generate_draft(
        job=job,
        profile=profile,
        use_mock=args.mock,
        no_llm=args.no_llm,
    )
    saved_path = save_draft_markdown(job_id=selected_job_id, job=job, draft=draft)

    print(f"\nDraft saved to: {saved_path}")
    print("\n=== Drafted Proposal ===")
    print(draft.cover_letter)
    if draft.screening_answers:
        print("\n=== Screening Answers ===")
        for idx, qa in enumerate(draft.screening_answers, start=1):
            print(f"Q{idx}: {qa.question}\nA{idx}: {qa.answer}\n")

    charged_amount = _prompt_bid_amount(_default_bid_amount(job, profile))
    payload = _build_create_payload(
        org_uid=org_uid,
        job_id=str(job.get("id") or selected_job_id),
        draft=draft,
        charged_amount=charged_amount,
    )

    print("\n=== Exact Proposal Payload ===")
    print(json.dumps(payload, indent=2))

    if not _prompt_confirm("\nCreate Upwork proposal preview? [y/N]: "):
        print(CANCEL_MESSAGE)
        return 0

    if args.mock:
        preview: dict[str, Any] = {
            "mock": True,
            "preview_id": "mock-preview-001",
            "connects_cost": 12,
            "connects_balance": 80,
            "status": "PREVIEW_CREATED",
        }
    else:
        preview = asyncio.run(_call_manage_proposals(payload))
        if _needs_policy_acknowledgment(preview):
            policy_text = (
                preview.get("raw_text")
                or preview.get("message")
                or json.dumps(preview, indent=2)
            )
            print("\n=== Upwork Policy Acknowledgment Required ===")
            print(policy_text)
            if not _prompt_confirm("\nI understand Upwork's policies. Acknowledge? [y/N]: "):
                print(CANCEL_MESSAGE)
                return 0
            ack_res = asyncio.run(
                _call_manage_proposals(
                    {"action": "acknowledge_policy", "org_uid": org_uid}
                )
            )
            print("\nPolicy acknowledged. Retrying proposal preview...")
            print(json.dumps(ack_res, indent=2))
            preview = asyncio.run(_call_manage_proposals(payload))

    print("\n=== Proposal Preview Returned ===")
    print(json.dumps(preview, indent=2))

    preview_id = _extract_preview_id(preview)
    if not preview_id:
        print("No preview_id returned; cannot proceed to confirm_preview.")
        print(CANCEL_MESSAGE)
        return 1

    if not _prompt_confirm(
        f"\nSubmit proposal via confirm_preview (preview_id={preview_id})? [y/N]: "
    ):
        print(CANCEL_MESSAGE)
        return 0

    if args.mock:
        result = {
            "mock": True,
            "type": "proposal",
            "preview_id": preview_id,
            "status": "MOCK_SUBMITTED",
        }
    else:
        result = asyncio.run(_call_confirm_preview(org_uid=org_uid, preview_id=preview_id))

    print("\n=== Submission Result ===")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
