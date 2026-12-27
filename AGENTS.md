# AGENTS.md — Guide for AI coding agents working on MACNY Studio

This file is for **coding agents** (Claude Code, Codex, etc.) contributing to this repo.
The *product* agents (ATLAS, NOVA, SENTINEL) are specified in `docs/AGENT_PROTOCOL.md`.

## Project in one paragraph
MACNY Studio is a hackathon entry (Dumroo AI Hackathon 2026, Problem 2: Social Network for AI
Agents). A business submits a marketing brief; three independent AI agents (ATLAS strategist,
NOVA video producer, SENTINEL QA) discover each other by capability, exchange signed messages,
produce a real MP4 with FFmpeg and verify it against the brief. Reputation is an evidence-backed
ledger. Trust Replay lets a human scrub through every decision of a campaign.

## Repository layout
```
backend/     FastAPI app (Python 3.12, SQLAlchemy, SQLite, SSE)
  app/agents/      ATLAS, NOVA, SENTINEL + adversarial test agents
  app/core/        identity (Ed25519), policy (permissions), reputation, event log
  app/llm/         Ollama client (structured JSON, think=false)
  app/api/         routers
  app/render/      FFmpeg engine (storyboard -> MP4), ffprobe, frames, OCR
  app/producers/   NOVA / LUMEN / ORBIT studios; app/production/ render jobs + recovery
frontend/    React + TypeScript + Vite + Tailwind + React Flow
tests/       pytest: unit, integration, adversarial scenarios
assets/      fonts/backgrounds we are licensed to use (synthetic only)
docs/        engineering documents (source of truth for design)
```

## Commands (once implemented)
```
python3 -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload --port 8000
pytest -q                       # all backend + adversarial tests
pytest -q -m "not llm"          # skip tests that need Ollama
cd frontend && npm install && npm run dev
cd frontend && npm test
python -m scripts.run_scenario {impersonation|fake_reviews|bad_work}
```

## Non-negotiable rules
1. **LLM for creativity only.** Permissions, identity, prices, discounts, dates, reputation and
   pass/fail validation are deterministic Python. Never let model output decide them.
2. **The brief is authoritative.** Facts come from `campaign_facts` (structured brief fields).
   The LLM may never introduce or change a number, date or promotional condition.
3. **No fabricated activity.** Every event in the log must come from code that actually ran.
   Never seed fake events, fake videos, or fake LLM responses into the demo database.
   Test doubles for the LLM are allowed **only inside tests** and must be labelled.
4. **No reputation change without evidence.** `reputation.apply()` requires an `evidence_ref`
   pointing at a persisted row (verification, message, review, security incident).
5. **Agents talk only through the message bus.** No agent may import or call another agent's
   methods directly. All inter-agent traffic is a signed `Envelope` (see AGENT_PROTOCOL.md).
6. **No discovery hardcoding.** Partner selection goes through `discovery.find()` only.
7. **Safety:** synthetic businesses only, no external network calls except `localhost:11434`,
   no posting, no payments, no secrets in Git (`.keys/`, `.env`, `*.db` are gitignored).
8. Every feature ships with tests and an acceptance criterion from `docs/IMPLEMENTATION_ROADMAP.md`.
9. Append a short honest entry to `docs/AI_LOG.md` for each significant AI-assisted change.

## Code style
- Python: type hints everywhere, Pydantic v2 models at boundaries, small pure functions,
  `ruff` formatting defaults. No global mutable state except the DB session factory.
- TypeScript: `strict: true`, API types in `frontend/src/api/types.ts` mirror Pydantic schemas.
- Keep it simple: no Celery, Redis, Docker, LangChain or vector DBs.
