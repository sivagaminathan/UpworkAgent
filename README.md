# Upwork Job Scout & Proposal Agent

A personal Python CLI agent that connects to Upwork's official remote MCP server (`https://mcp.upwork.com/mcp`) via Streamable HTTP + OAuth 2.1, and uses the `google-genai` SDK (Interactions API with `gemini-4-hydrogen`) for job scoring and proposal drafting.

## Safety & Design Rules

- **No secrets in git:** API keys live in `.env` and OAuth tokens live in `.tokens/` (both gitignored).
- **Human-in-the-loop gate:** Proposals and client messages are never submitted automatically; every write action requires explicit `[y/N]` confirmation after showing the exact payload.
- **Milestone-driven build:** See [PLAN.md](PLAN.md) for the 5-milestone roadmap.

## Setup (Milestone 1)

1. Create and activate a Python virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Create a `.env` file in the project root with your Gemini API key:
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```
4. Run the Milestone 1 smoke test:
   ```powershell
   python src/smoke_test.py
   ```
