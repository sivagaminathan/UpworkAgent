# Upwork Job Scout & Proposal Agent — Build Plan

A personal CLI agent in Python that connects to Upwork's official remote MCP server (`https://mcp.upwork.com/mcp`) via Streamable HTTP + OAuth 2.1, and uses the `google-genai` SDK (Interactions API with `gemini-4-hydrogen`) for job scoring and proposal drafting.

## Strict Project Rules

1. **No Secrets in Git:** Never store API keys, client secrets, or OAuth tokens in git. Use `.env` (gitignored) for environment variables and `.tokens/` (gitignored) for local OAuth token storage.
2. **Mandatory Human-in-the-Loop:** Never auto-submit a proposal or send a client message without explicit interactive confirmation (`[y/N]`) displaying the exact payload first.
3. **One Milestone at a Time:** Do not scaffold or implement future milestones until the current milestone is verified.

---

## Milestones

### Milestone 1: Repo Scaffold & Environment Check
- **Goal:** Set up the Python virtual environment, install dependencies, verify `GEMINI_API_KEY` loads from `.env`, and run a smoke test calling Gemini via `google-genai` (`client.interactions.create` with `gemini-4-hydrogen`).
- **Deliverables:** `PLAN.md`, `.gitignore`, `requirements.txt`, `README.md`, `src/smoke_test.py`.
- **Verification:** `python src/smoke_test.py` loads `.env` and prints a valid response from `gemini-4-hydrogen`.
- **Status Note:** `.env` loading and `client.models.list()` succeeded; `generate_content` hit a temporary server-side `504 DEADLINE_EXCEEDED`. Re-verify `src/smoke_test.py` once the API recovers.

### Milestone 2: Upwork MCP Connection & OAuth 2.1 Handshake
- **Goal:** Implement a minimal Streamable HTTP MCP client (`src/mcp_client.py`) targeting `https://mcp.upwork.com/mcp`, handle OAuth 2.1 login, cache tokens locally in `.tokens/`, and run `tools/list` to inspect the exact tools and schemas Upwork exposes.
- **Deliverables:** `src/mcp_client.py`.
- **Verification:** Running the client completes OAuth 2.1 login, caches the token in `.tokens/`, and prints the full list of Upwork MCP tools and input schemas.

### Milestone 3: Job Discovery & Scoring Loop
- **Goal:** Create `src/scorer.py` with a Pydantic schema (`score`, `red_flags`, `estimated_connects_worth`, `reasoning`). Use Gemini to invoke the read-only job search tool discovered in Milestone 2, filter results against `profile.yaml` (skills, target rate, exclusions), and print a ranked table.
- **Deliverables:** `src/scorer.py`, `profile.yaml` (user-configured).
- **Verification:** Running the scorer fetches live jobs via MCP, scores them against `profile.yaml`, and prints a ranked table.

### Milestone 4: Proposal Drafting
- **Goal:** Create `src/drafter.py` that takes a selected job ID from Milestone 3, fetches full job details via MCP, and drafts a concise, tailored proposal referencing background from `profile.yaml`. Save drafts as Markdown files under `drafts/`.
- **Deliverables:** `src/drafter.py`, `drafts/<job_id>.md`.
- **Verification:** Selecting a job ID produces a tailored Markdown draft in `drafts/` without submitting anything.

### Milestone 5: Human-in-the-Loop Submit Gate
- **Goal:** Wire up the CLI review loop (`src/main.py`) that displays the drafted proposal and exact submission payload, prompts for explicit `[y/N]` approval, and only invokes the Upwork MCP submit/draft tool if confirmed.
- **Deliverables:** `src/main.py`.
- **Verification:** Declining (`N` or Enter) aborts cleanly without any write call; confirming (`y`) executes the exact displayed payload.
