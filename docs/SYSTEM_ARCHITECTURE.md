# System Architecture

## 1. Overview
```
 React (Vite, Tailwind, React Flow)
   │  REST (JSON)            ▲ SSE /api/campaigns/{id}/events
   ▼                         │
 FastAPI ────────────────────┴───────────────────────────────┐
   │ api/ routers                                             │
   │ orchestrator (asyncio task per campaign, cancel token)   │
   │ message bus  ── verify signature ── policy check ── persist ── deliver
   │   ▲                                                      │
   │   ├── ATLAS     (strategist)      ┐ each: own Ed25519 key,│
   │   ├── NOVA      (producer)        │ owner, capabilities,  │
   │   ├── SENTINEL  (QA)              │ permissions, history  │
   │   └── test agents: MIMIC, SHILL-1..3, QUICKCUT (adversarial only)
   │ core/: identity, policy, discovery, reputation, eventlog (hash chain)
   │ llm/: Ollama client (qwen3:1.7b, think=false, JSON schema)
   │ app/render/: storyboard → ffmpeg drawtext/xfade → MP4 ; ffprobe
   └── SQLite (SQLAlchemy)   files: data/output/{campaign}/*.mp4, data/.keys/
```

## 2. Key components
| Component | Responsibility | Deterministic? |
|---|---|---|
| `core/identity.py` | Ed25519 key generation, sign/verify envelopes, fingerprints | Yes |
| `core/policy.py` | `(agent, action, resource) → allow/deny` from permission scopes + agent status | Yes |
| `core/discovery.py` | Capability query → filter → rank → return candidates with score breakdown | Yes |
| `core/reputation.py` | Rule table of deltas, apply with evidence, recompute from ledger | Yes |
| `core/eventlog.py` | Append-only events with `prev_hash` → `hash` (SHA-256), verify chain | Yes |
| `core/facts.py` | Normalise brief into `CampaignFacts`; extract & compare claims (%, $, dates) | Yes |
| `llm/ollama.py` | `generate(schema, prompt) → validated Pydantic model`, 2 retries, logs latency + prompt hash | No (creative) |
| `agents/atlas.py` | Creative angle/audience via LLM; discovery; task offers; coordination | Mixed |
| `producers/nova.py` (+ `lumen.py`, `orbit.py`) | Studio code: template, palette, layout and motion decisions from the validated plan; **facts injected by code; no LLM text rendered** | Yes |
| `agents/sentinel.py` | Fact checks, claim policy (no "guaranteed", "free" unless in brief…), ffprobe checks, **OCR of rendered frames (tesseract)**, verdict pass / fail / needs_review | Yes (LLM optional for tone notes only) |
| `backend/app/render/` (planned as top-level `renderer/`) | `engine.render(storyboard, …)` → MP4 + timings; studios in `producers/`, jobs in `production/` | Yes |
| `orchestrator.py` | Campaign state machine, cancellation, human approval gate | Yes |

## 3. Campaign state machine
```
SUBMITTED → PLANNING(ATLAS) → DISCOVERING → PRODUCING(NOVA) → VERIFYING(SENTINEL)
   → { REJECTED → (retry ≤1 with re-discovery) → PRODUCING }  |  AWAITING_HUMAN → RELEASED
Any state → CANCELLED (operator)   Any state → FAILED (error, recorded)
```

## 4. Independence of agents (addresses "they share one model")
**Scope of the claim:** these are **logical isolation boundaries**, not operating-system isolation.
All agents run in one Python process with the same file-system and database access; a bug or a
malicious code change in that process could bypass the boundaries. What we do guarantee is that
every *inter-agent action* passes the bus checks (signature, replay, permission) and is recorded.
- Separate identity (keypair), owner, permission scopes, reputation, history.
- Agents interact **only** via signed envelopes on the bus; no direct calls.
- SENTINEL's pass/fail is deterministic code against the brief, so its verdict does not depend on
  the same LLM that produced the content. Producer and verifier must have **different owners**
  (conflict-of-interest rule in discovery).

## 5. Concurrency & cancellation
**Single-worker limitation:** run exactly one uvicorn worker. The ledger's append lock and the
in-process message bus are per-process; several workers could interleave ledger appends (the
unique `hash` column would reject a fork, but requests would fail). The API has no
authentication and must only be bound to localhost (uvicorn's default `127.0.0.1`); never expose it.

- One `asyncio.Task` per campaign; a `CancelToken` checked between steps.
- LLM calls via `httpx.AsyncClient` with timeout 60 s; FFmpeg via `asyncio.create_subprocess_exec`
  whose process is killed on cancel. Target: cancel acknowledged < 5 s.
- SSE: in-process `asyncio.Queue` per subscriber fed by `eventlog.append()`; replay from DB on
  connect (`?after_seq=`) so reconnects never lose events.

## 6. Video pipeline (FFmpeg-first, Remotion deferred)
Storyboard (4–6 scenes) → per-scene `color`/gradient source + `drawtext` (DejaVu fonts, already
installed) + optional asset image → `xfade` transitions → silent AAC track (`anullsrc`) →
`libx264 yuv420p`, **720x1280 default** (development), 30 fps. 1080x1920 is an optional final
export setting enabled only after benchmarking on the T500 laptop. All price/discount/date strings are formatted by
`core/facts.py`, not by the LLM. Remotion is optional (needs a headless Chromium download).

## 7. Technology decisions
| Choice | Reason |
|---|---|
| In-process agents + persisted bus | Fits 24 h; independence enforced by protocol, not processes. OP-3 upgrades to processes |
| Ed25519 (`cryptography` lib) | Real, cheap impersonation defence; demonstrable |
| SQLite + SQLAlchemy 2.0 | Zero-ops, file-based, easy reset |
| SSE over WebSockets | One-way feed is all we need; native `EventSource` |
| FFmpeg over Remotion | Already installed, deterministic, no browser download |
| Hash-chained event log | Makes Trust Replay tamper-evident — the original-thinking hook |

## 8. Python dependencies (to install in Phase 1, all free)
Installed and pinned in `backend/requirements.txt` (full lock: `backend/requirements.lock`):
`fastapi uvicorn[standard] pydantic pydantic-settings sqlalchemy httpx cryptography pytest pytest-asyncio ruff`.
System (verified 2026-12-27): FFmpeg 6.1.1, Tesseract 5.3.4 (`eng`, `osd`), Ollama 0.40.26 with
`qwen3:1.7b`. `GET /health` reports `ffmpeg`, `tesseract` and `ollama`.
Frontend: `react react-dom typescript vite tailwindcss @xyflow/react vitest @testing-library/react jsdom`.
