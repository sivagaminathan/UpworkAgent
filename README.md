# Upwork Job Scout & Proposal Agent

A personal Python CLI agent that connects to Upwork's official remote MCP server (`https://mcp.upwork.com/mcp`) via Streamable HTTP + OAuth 2.1, and uses the `google-genai` SDK (`gemini-4-hydrogen`) for job scoring and proposal drafting.

## Safety & Design Rules

- **No secrets in git:** API keys live in `.env` and OAuth tokens live in `.tokens/` (both gitignored).
- **Mandatory human-in-the-loop gate:** Proposals are never submitted automatically. Every submission requires two explicit `[y/N]` confirmations:
  1. Confirm the exact proposal JSON payload before creating an Upwork preview (`upwork__manage_proposals`).
  2. Confirm the returned preview (Connects cost, balance, `preview_id`) before calling `upwork__confirm_preview`.
- **Milestone-driven build:** See [PLAN.md](PLAN.md) for the 5-milestone roadmap.

## Setup

1. Create and activate a Python virtual environment:
   ```powershell
   uv venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install dependencies:
   ```powershell
   uv pip install -r requirements.txt
   ```
3. Create `.env` in the project root with your Gemini API key:
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```
4. Customize [profile.yaml](profile.yaml) with your skills, target rates, preferred keywords, and exclusions.

## Usage

### Milestone 1 — Gemini Smoke Test
```powershell
.\.venv\Scripts\python.exe src\smoke_test.py
```

### Milestone 2 — Upwork OAuth 2.1 & `tools/list`
```powershell
.\.venv\Scripts\python.exe src\mcp_client.py
```

### Milestone 3 — Job Discovery & Scoring
```powershell
# Offline mock test
.\.venv\Scripts\python.exe -m src.scorer --mock

# Live Upwork search or smart_search
.\.venv\Scripts\python.exe -m src.scorer --limit 5
.\.venv\Scripts\python.exe -m src.scorer --limit 5 --smart
```

### Milestone 4 — Proposal Drafting
```powershell
# Offline mock test
.\.venv\Scripts\python.exe -m src.drafter --mock

# Live job draft saved to drafts/<job_id>.md
.\.venv\Scripts\python.exe -m src.drafter --job-id <job_id>
```

### Milestone 5 — Interactive Review & Submit Gate
```powershell
# Safe offline end-to-end test (never touches Upwork)
.\.venv\Scripts\python.exe -m src.main --mock

# Live interactive flow (discover -> score -> select -> draft -> [y/N] -> preview -> [y/N] -> submit)
.\.venv\Scripts\python.exe -m src.main --limit 5 --smart

# Jump straight to a known job ID
.\.venv\Scripts\python.exe -m src.main --job-id <job_id>
```
