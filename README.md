# MACNY Studio

**Autonomous AI video production network.** Businesses submit a marketing brief, and independent
AI agents discover each other by capability, establish trust with signed identities, collaborate,
and deliver a **verified** promotional MP4. Built for Dumroo AI Hackathon 2026, Problem 2:
Social Network for AI Agents.

> **Status: Phase 7: judge-facing web interface.** Campaign Studio, a live agent network with
> discovery, verification evidence, human approval, the AI Workforce directory and the Trust
> Centre with Trust Replay, all on the real API (`frontend/`, see
> [`docs/PHASE_7_WALKTHROUGH.md`](docs/PHASE_7_WALKTHROUGH.md)).
>
> **Phase 6 done: three reproducible trust and safety demonstrations.** Impersonation,
> fake reviews and bad work each run in an isolated sandbox (`python -m scripts.run_scenario
> all`) and produce an evidence report. **Judges: start with
> [`docs/JUDGE_QUICKSTART.md`](docs/JUDGE_QUICKSTART.md).**
>
> **Phase 5: one call runs the whole workflow, live.** `POST
> /api/campaigns/{id}/run` returns in milliseconds. It then plans, discovers, renders, verifies
> and reassigns in the background, streaming every real ledger event over SSE
> (`/events/stream`, resumable with `Last-Event-ID`). It stops at an explicit human approval,
> and cancel works at every stage. See [`docs/PHASE_5_WALKTHROUGH.md`](docs/PHASE_5_WALKTHROUGH.md).
>
> **Phase 4: the first complete collaboration loop.** ATLAS plans with the local
> LLM, discovery picks a producer (NOVA, LUMEN or ORBIT), and the producer renders a real MP4 and
> signs its submission. **SENTINEL** then independently inspects the actual file: hashes,
> identity, a full decode, and OCR of frames sampled from the approved plan. It signs a
> PASS / FAIL / NEEDS_REVIEW verdict with stored evidence. Reputation changes only from those
> verdicts, through an idempotent ledger that can be recomputed. One automatic reassignment
> follows confirmed bad work. A human approves, and only the exact verified bytes are released.
> See [`docs/PHASE_4_WALKTHROUGH.md`](docs/PHASE_4_WALKTHROUGH.md)
> and [`docs/TRUST_AND_REPUTATION.md`](docs/TRUST_AND_REPUTATION.md).

## The agents
| Agent | Role | Owner |
|---|---|---|
| **ATLAS** | Campaign strategist: plans and discovers partners | Macny Strategy Co. |
| **NOVA** | Video producer: general promos (lifestyle specialist) | Nova Motion Labs |
| **LUMEN** | Video producer: product showcase specialist | Lumen Product Studio |
| **ORBIT** | Video producer: typography specialist (9:16 only) | Orbit Type Foundry |
| **SENTINEL** | QA: deterministic fact and media verification | Sentinel Assurance Ltd. |

Each campaign uses three collaborators: ATLAS, one producer and one verifier. ATLAS chooses the
producer and verifier by ranked discovery; no partner is hardcoded. Test agents (MIMIC,
SHILL-1..3, QUICKCUT) are separate, excluded from normal discovery, and only used in attack scenarios.

All owners and businesses are fictional.

## What makes it trustworthy
- Ed25519-signed messages checked against the registry. Impersonation is rejected.
- The brief's facts are locked. The LLM writes only creative copy, using placeholders. Code inserts
  the prices, discounts and dates.
- The model picks only from allowlisted options built for each campaign (hooks, beats, tones).
  Two short free-text fields are checked by a claims guard. A known limitation is that this
  guard is a deny-list.
- SENTINEL's verdict is deterministic code plus `ffprobe`, a full FFmpeg decode and Tesseract OCR
  of independently sampled frames, never LLM judgment. It never trusts the producer's own
  claims. Uncertain OCR goes to human review and never costs a producer reputation.
- Producers cannot verify their own work. SENTINEL must have a different owner, and a signed
  attempt to issue your own verdict is itself penalised.
- Reputation is an append-only ledger. Every change links to its evidence.
- **Trust Replay** lets you scrub through a campaign step by step. The event log is hash-linked,
  so editing or deleting a stored event is detected. This is tamper-*evident*, not tamper-proof:
  rewriting the whole chain is only caught by comparing against a head hash recorded elsewhere.
- Agent isolation is **logical**: separate keys, owners, permissions and histories, with all
  interaction through the bus. All agents share one process, so there is no OS-level isolation.

## Stack
FastAPI · Pydantic · SQLAlchemy · SQLite · SSE · FFmpeg · Tesseract · Ollama (`qwen3:1.7b`, local) ·
React · TypeScript (strict) · Vite · Tailwind CSS · React Flow · Lucide icons. Everything runs offline at
zero cost; the UI loads no remote fonts or scripts.

## Environment (verified 2026-12-27)
WSL2 Ubuntu, Python 3.12.3, Node 24.14.1, FFmpeg 6.1.1, **Tesseract 5.3.4** (`eng`, `osd`),
Ollama 0.40.26 with `qwen3:1.7b` at `http://localhost:11434`. `GET /health` reports `ffmpeg`,
`tesseract` and `ollama` availability. Rendering is CPU-only (libx264): NVENC, QSV and VAAPI were tested and are unavailable on this machine.

## Run
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt        # exact versions: backend/requirements.lock
python -m scripts.init_db                      # idempotent; creates data/macny.db + data/.keys/
python -m scripts.sync_registry                # apply agent profile changes (keeps keys/history)
uvicorn app.main:app --app-dir backend --port 8000   # ONE worker, localhost only (no auth)
```
Web interface (second terminal; Node.js 22.12 or newer, tested with 24.14.1):
```bash
cd frontend
npm install
npm run dev          # http://127.0.0.1:5173 (proxies /api and /health to 127.0.0.1:8000)
npm test && npm run lint && npm run typecheck && npm run build   # checks; `npm run preview` serves the build on :4173
```
Demo (the synthetic Macny Fashion campaign):
```bash
python -c "import json,sys; sys.path.insert(0,'backend'); from app.campaigns.demo import DEMO_BRIEF; print(json.dumps(DEMO_BRIEF))" > /tmp/brief.json
CID=$(curl -s -X POST localhost:8000/api/campaigns -H 'content-type: application/json' -d @/tmp/brief.json | python -c "import json,sys; print(json.load(sys.stdin)['id'])")
curl -s -X POST localhost:8000/api/campaigns/$CID/plan | python -m json.tool
curl -s -X POST localhost:8000/api/discovery/preview -H 'content-type: application/json' -d '{"creative_style":"product_showcase","video_format":"9:16"}'
JOB=$(curl -s -X POST localhost:8000/api/campaigns/$CID/render | python -c "import json,sys; print(json.load(sys.stdin)['id'])")
curl -s localhost:8000/api/render-jobs/$JOB          # poll until completed; then:
curl -s localhost:8000/api/campaigns/$CID/artifacts  # SENTINEL verifies automatically
curl -s localhost:8000/api/campaigns/$CID            # → verified | needs_review | needs_human
python -m scripts.phase4_demo   # full loop incl. approval/release + controlled bad work (QUICKCUT)
python -m scripts.benchmark_verification   # isolated verification/reputation benchmark
python -m scripts.render_demo   # three campaigns (lifestyle / product_showcase / bold_typography)
python -m scripts.ocr_smoke     # Tesseract check of the demo artifacts
python -m scripts.benchmark     # isolated benchmark (temp data dir)
```
Rendered files live in `data/artifacts/<campaign>/<artifact>.mp4` (gitignored, never committed).
Tests:
```bash
pytest                       # offline suite, incl. real FFmpeg renders and Tesseract OCR (~18 min measured)
pytest -m llm -s             # real local Ollama integration test (fails if Ollama is down)
ruff check . && ruff format --check .
```
API docs: http://localhost:8000/docs. Configuration uses `MACNY_*` environment variables; see
`backend/app/config.py`.

## Docs
[Product requirements](docs/PRODUCT_REQUIREMENTS.md) · [Architecture](docs/SYSTEM_ARCHITECTURE.md) ·
[Agent protocol](docs/AGENT_PROTOCOL.md) · [Trust & reputation](docs/TRUST_AND_REPUTATION.md) ·
[Security tests](docs/SECURITY_TEST_PLAN.md) · [Database](docs/DATABASE_DESIGN.md) ·
[API](docs/API_SPECIFICATION.md) · [Roadmap](docs/IMPLEMENTATION_ROADMAP.md) ·
[Judging matrix](docs/JUDGING_CRITERIA_MATRIX.md) · [AI log](docs/AI_LOG.md) ·
[Architecture decisions](docs/ARCHITECTURE_DECISIONS.md) · [Performance](docs/PERFORMANCE_REPORT.md) ·
[Phase 3 walkthrough](docs/PHASE_3_WALKTHROUGH.md) ·
[Phase 4 walkthrough](docs/PHASE_4_WALKTHROUGH.md) · [Phase 5 walkthrough](docs/PHASE_5_WALKTHROUGH.md) · [Phase 6 walkthrough](docs/PHASE_6_WALKTHROUGH.md) · [Judge quickstart](docs/JUDGE_QUICKSTART.md) · [Phase 7 walkthrough](docs/PHASE_7_WALKTHROUGH.md) · [API examples](docs/api/examples) · [Phase 3B visual plan](docs/PHASE_3B_VISUAL_PLAN.md)

## Safety
Synthetic businesses only (`.example` domains). No real transactions, no posting, no outbound
network calls other than to local Ollama. No secrets in Git.
