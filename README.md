# MACNY Studio

**Autonomous AI video production network.** Businesses submit a marketing brief, and independent
AI agents discover each other by capability, establish trust with signed identities, collaborate,
and deliver a **verified** promotional MP4. Built for Dumroo AI Hackathon 2026, Problem 2:
Social Network for AI Agents.

> Status: Phase 0 (planning). The application is not implemented yet. See
> [`docs/IMPLEMENTATION_ROADMAP.md`](docs/IMPLEMENTATION_ROADMAP.md).

## The agents
| Agent | Role | Owner |
|---|---|---|
| **ATLAS** | Campaign strategist: plans and discovers partners | Macny Strategy Co. |
| **NOVA** | Video producer: storyboard and FFmpeg render | Nova Motion Labs |
| **SENTINEL** | QA: deterministic fact and media verification | Sentinel Assurance Ltd. |

Test agents (MIMIC, SHILL-1..3, QUICKCUT) are separate and only used in attack scenarios.

## What makes it trustworthy
- Ed25519-signed messages checked against the registry. Impersonation is rejected.
- The brief's facts are locked. The LLM writes only creative copy, using placeholders. Code inserts
  the prices, discounts and dates.
- SENTINEL's verdict is deterministic code plus `ffprobe`, never LLM judgment.
- Reputation is an append-only ledger. Every change links to its evidence.
- **Trust Replay** lets you scrub through a campaign step by step. The event log is hash-chained,
  so tampering is detected.

## Stack
FastAPI · Pydantic · SQLAlchemy · SQLite · SSE · React · TypeScript · Vite · Tailwind · React Flow ·
FFmpeg · Ollama (`qwen3:1.7b`, local). Everything runs offline at zero cost.

## Run (once implemented)
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
python -m scripts.reset_db
uvicorn app.main:app --app-dir backend --port 8000
cd frontend && npm install && npm run dev      # http://localhost:5173
pytest -q -m "not llm"                         # offline tests
python -m scripts.run_scenario impersonation   # or fake_reviews | bad_work
```
Requires Ollama running at `http://localhost:11434` with `qwen3:1.7b`.

## Docs
[Product requirements](docs/PRODUCT_REQUIREMENTS.md) · [Architecture](docs/SYSTEM_ARCHITECTURE.md) ·
[Agent protocol](docs/AGENT_PROTOCOL.md) · [Trust & reputation](docs/TRUST_AND_REPUTATION.md) ·
[Security tests](docs/SECURITY_TEST_PLAN.md) · [Database](docs/DATABASE_DESIGN.md) ·
[API](docs/API_SPECIFICATION.md) · [Roadmap](docs/IMPLEMENTATION_ROADMAP.md) ·
[Judging matrix](docs/JUDGING_CRITERIA_MATRIX.md) · [AI log](docs/AI_LOG.md)

## Safety
Synthetic businesses only (`.example` domains). No real transactions, no posting, no outbound
network calls other than to local Ollama. No secrets in Git.
