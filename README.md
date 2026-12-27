# MACNY Studio

**Autonomous AI video production network.** Businesses submit a marketing brief, and independent
AI agents discover each other by capability, establish trust with signed identities, collaborate,
and deliver a **verified** promotional MP4. Built for Dumroo AI Hackathon 2026, Problem 2:
Social Network for AI Agents.

> **Status: Phase 1 done.** The agent registry, Ed25519 identities, permission checks, the
> authenticated message bus, the hash-linked event ledger and the read-only API work and are
> tested. There is no campaign, video or UI yet. See
> [`docs/IMPLEMENTATION_ROADMAP.md`](docs/IMPLEMENTATION_ROADMAP.md) and
> [`docs/PHASE_1_WALKTHROUGH.md`](docs/PHASE_1_WALKTHROUGH.md).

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
- **Trust Replay** lets you scrub through a campaign step by step. The event log is hash-linked,
  so editing or deleting a stored event is detected. This is tamper-*evident*, not tamper-proof:
  rewriting the whole chain is only caught by comparing against a head hash recorded elsewhere.
- Agent isolation is **logical**: separate keys, owners, permissions and histories, with all
  interaction through the bus. All agents share one process, so there is no OS-level isolation.

## Stack
FastAPI · Pydantic · SQLAlchemy · SQLite · SSE · React · TypeScript · Vite · Tailwind · React Flow ·
FFmpeg · Ollama (`qwen3:1.7b`, local). Everything runs offline at zero cost.

## Run (Phase 1)
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt        # exact versions: backend/requirements.lock
python -m scripts.init_db                      # idempotent; creates data/macny.db + data/.keys/
uvicorn app.main:app --app-dir backend --port 8000
curl localhost:8000/health
curl localhost:8000/api/agents
curl localhost:8000/api/events/verify
pytest                                         # 67 tests, offline
ruff check . && ruff format --check .
```
API docs: http://localhost:8000/docs. Configuration uses environment variables prefixed `MACNY_`
(e.g. `MACNY_DATA_DIR`, `MACNY_OLLAMA_URL`); see `backend/app/config.py`.

Later phases will add the frontend (`npm run dev`) and the scenario runner
(`python -m scripts.run_scenario …`). Those phases need Ollama at `http://localhost:11434` with
`qwen3:1.7b`. SENTINEL's OCR needs `sudo apt-get install -y tesseract-ocr tesseract-ocr-eng`.

## Docs
[Product requirements](docs/PRODUCT_REQUIREMENTS.md) · [Architecture](docs/SYSTEM_ARCHITECTURE.md) ·
[Agent protocol](docs/AGENT_PROTOCOL.md) · [Trust & reputation](docs/TRUST_AND_REPUTATION.md) ·
[Security tests](docs/SECURITY_TEST_PLAN.md) · [Database](docs/DATABASE_DESIGN.md) ·
[API](docs/API_SPECIFICATION.md) · [Roadmap](docs/IMPLEMENTATION_ROADMAP.md) ·
[Judging matrix](docs/JUDGING_CRITERIA_MATRIX.md) · [AI log](docs/AI_LOG.md)

## Safety
Synthetic businesses only (`.example` domains). No real transactions, no posting, no outbound
network calls other than to local Ollama. No secrets in Git.
