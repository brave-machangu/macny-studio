# Phase 7 walkthrough: judge-facing web interface

A React + TypeScript (strict) single-page app in `frontend/` that lets a judge run and inspect
the whole system without reading code. It is a thin client: every number, state, verdict and
score on screen comes from the existing FastAPI endpoints. The backend was not redesigned;
the only backend addition is a test that pins the UI's demo brief to `DEMO_BRIEF`.

## 1. Run it
```bash
uvicorn app.main:app --app-dir backend --port 8000     # terminal 1 (from the repo root, venv active)
cd frontend && npm install && npm run dev               # terminal 2 → http://127.0.0.1:5173
```
Vite binds to `127.0.0.1` and proxies `/api` and `/health` to `127.0.0.1:8000`
(`MACNY_API` overrides the target). The browser therefore talks to one origin, no CORS is
needed, and the backend's loopback-only rule is untouched. `npm run build && npm run preview`
serves the production build on `127.0.0.1:4173` with the same proxy.

## 2. Screens and routes
| Route | Workspace | What a judge does there |
|---|---|---|
| `/` | **Campaign Studio** | Fill the brief (or **Load Macny Fashion demo**), submit, review the locked facts and their SHA-256, start execution. Lists every campaign in the database. |
| `/campaigns/:id` | **Campaign execution** | Title with status, a one-row stepper and the elapsed time, then tabs (kept in the URL as `?tab=`). **Overview** shows the portrait video beside the decision panel (approve / reject / download; Stop only while work is running), the campaign facts and the latest decisions. The other tabs are **Agent network** (graph plus discovery ranking), **Activity** (live event feed), **Verification** (SENTINEL evidence) and **Trust Replay**. |
| `/agents` | **AI Workforce** | Production agents and synthetic scenario agents in separate tables. |
| `/agents/:ref` | Agent profile | Identity, owner, capabilities, permissions, public key, reputation chart and ledger with evidence, reviews, reputation rules. |
| `/trust` | **Trust Centre** | The three demonstrations with plain-language framing, a Run button each, isolation explained, recent runs. |
| `/trust/runs/:runId` | Scenario run | Live status, elapsed time, cancel, the report (checks, reputation before and after, attempted actions, participants, evidence, limitations), JSON and Markdown report links, Trust Replay. |

## 3. API integration
Typed client: `src/api/client.ts`; types: `src/api/types.ts`. The Phase 5/6 endpoints return
plain dicts in OpenAPI, so their interfaces mirror responses captured from the running backend.
Those captures are kept, sanitized, in `docs/api/examples/` next to `docs/api/openapi.json`.

| Need | Endpoint |
|---|---|
| Health (sidebar) | `GET /health` |
| Create / read campaign | `POST /api/campaigns`, `GET /api/campaigns`, `GET /api/campaigns/{id}` |
| Run | `POST /api/campaigns/{id}/run` (409 if already running: shown with a link) |
| Snapshot | `GET /api/campaigns/{id}/status` |
| History | `GET /api/campaigns/{id}/timeline?after=&limit=` |
| Live | `GET /api/campaigns/{id}/events/stream?after=&close_on_idle=true` |
| Video | `GET /api/artifacts/{id}` (metadata), `GET /api/artifacts/{id}/preview` (MP4) |
| Evidence | `GET /api/verifications/{id}` |
| Decide | `POST /approve` (`artifact_id` + `artifact_sha256`), `POST /reject` (reason), `POST /cancel` |
| Download | `GET /api/artifacts/{id}/release` (only after approval; first download marks the campaign released) |
| Agents | `GET /api/agents?include_test=true`, `GET /api/agents/{ref}`, `/reputation`, `/reviews`, `GET /api/reputation/rules` |
| Scenarios | `GET /api/scenarios`, `POST /api/scenarios/{name}/run`, `GET /runs/{id}`, `POST /runs/{id}/cancel`, `GET /runs/{id}/events?after=`, `GET /runs/{id}/report?format=json\|md` |

The legacy `POST /api/campaigns/{id}/approval` endpoint is not used. Validation errors (422)
are mapped back to the form field named in `loc`; coded 409s (`artifact_mismatch`,
`illegal_transition`, `uncertainty_not_acknowledged`, `scenario_running`) are shown with their
code, and stale-state conflicts trigger a refresh.

## 4. Event streaming
`useCampaignStream` (`src/lib/useCampaignStream.ts`):
1. **Backfill** from `/timeline` (paged, ascending), so a refresh rebuilds the full history.
2. **Stream** from `/events/stream?after=<last id>` with `close_on_idle=true`. The stream is
   read with `fetch()` and a small WHATWG-compliant parser (`src/lib/sse.ts`) instead of
   `EventSource`, because the backend emits ~40 *named* event types and `EventSource` only
   delivers names you subscribe to individually. `id` (the ledger sequence) and `retry` are
   honoured; heartbeat comments are ignored.
3. **Dedupe and order** by sequence id (`mergeEvents`), so overlap between backfill and stream,
   or a reconnect, never shows an event twice or out of order.
4. **Reconnect** with exponential backoff from the server's `retry` hint (capped at 15 s),
   resuming after the last id held. While disconnected, the page polls `/status` every 4 s and
   says so ("Connection lost; reconnecting… Showing the last status snapshot").
5. **`stream.end`** (`reason: idle`) means no automated work is pending; the page shows
   "Stream idle" and reopens the stream after any human action, or if the status snapshot shows
   work resumed.

Progress is only what the backend measures: SENTINEL's `progress` (facts checked of total) is
shown during verification; rendering has no percentage, and the UI says so instead of inventing
one. Elapsed time runs from `execution.started_at`.

## 5. Trust visualisation
- **Agent network** (React Flow, read-only): ATLAS → the selected producer(s), with the other
  eligible producers collapsed into one muted node → SENTINEL → Human approval. Edges are solid
  only after the event that justifies them (`artifact.submitted`, `verification.completed`), and
  node states settle once the campaign ends (`settleState`). Nodes show role, reputation, the relevant
  capability, a badge (selected, eligible with rank, or replaced after failed verification) and
  the latest explanation. Node state is derived only from emitted events
  (`agentActivity`): an agent is "Working" between, for example, `render.started` and
  `render.completed`, and a producer turns red when SENTINEL's `verification.completed` carries
  `verdict: fail`. Nothing animates unless the backend reported activity.
- **Discovery panel**: one tab per discovery run (producer, each reassignment, verifier) built
  from `discovery.candidate_evaluated` events. Handles are resolved from the `agent:<id>`
  evidence reference through the registry. Columns: rank, score, capability fit, reputation,
  verified success, workload (all normalised 0–1 as recorded), and rejection reasons. Equal
  scores are flagged with the backend's deterministic tie-break (verified task count, then
  handle).
- **Verification evidence**: verdict and explanation, a facts table (approved value, found or
  missing, OCR confidence, seconds where seen), OCR readings, contradictions and partial reads in
  plain words, the sampling timestamps with "N of M frames", every integrity, identity and
  technical check, and an explicit sampled-frames warning.
- **Video**: native `<video>` sized from the artifact's real width and height (9:16 is never
  stretched). The state label follows the artifact's `verification_status`: pending, failed,
  needs review, verified · awaiting approval, human approved, released. An unverified video is
  never labelled approved.
- **Human control**: approve is enabled only when `next_actions` contains `approve` and the
  artifact is verified (or needs review, with an explicit acknowledgement checkbox). It sends
  the artifact ID and SHA-256 shown on screen. Reject requires a reason of 3+ characters. Stop
  asks for confirmation; a repeat is harmless (`already_cancelled`).
- **Trust Replay** (`src/components/Replay.tsx`): previous / next, previous / next decision, a
  scrubber and arrow keys over persisted events. Each step shows the agent, event type, outcome,
  explanation, workflow state and stage, evidence references, the event hash and, only if the
  event records it, reputation before and after. Otherwise it says "No reputation change
  recorded on this event". Scenario replays mark the fixture's attack steps.
- **Trust Centre outcomes** come from the run's `status` and `result`: "Defence succeeded"
  (`pass`), "Defence failed" (`fail`), "Inconclusive evidence" (anything else), and execution
  cancelled or failed is shown separately. While a run is active, the other Run buttons are
  disabled (the backend also refuses with 409).

## 6. Design
Near-black navigation, warm white surfaces, emerald for primary actions, restrained status
colours, system fonts (offline), tables for data, visible focus rings, keyboard-operable
controls (native buttons, inputs, tablist, replay arrow keys), `aria-live` on the event feed and
replay position, and empty, loading and error states on every data view. No decorative metrics,
gradients or illustrations.

## 7. Known limitations
- No authentication: like the backend, the UI is for one person on one machine (loopback only).
- Rendering shows no percentage; the backend does not measure render progress.
- Routes are lazy-loaded; the largest chunk is about 300 kB (96 kB gzipped).
- Mobile layouts were checked only at a desktop viewport in the browser run; narrow screens use
  a top navigation bar and stacked panels, but were not tested on a device.
- Long key fingerprints are clipped in the scenario participants table (the full value is in
  the JSON report).
- The video player uses the browser's native controls; the screenshot capture does not show
  playback, which the browser test checked through `currentTime` instead.

## 8. Verification (2026-12-28, this machine; first pass, before the independent review)
| Check | Result |
|---|---|
| `npm run typecheck` (strict) | clean |
| `npm run lint` | clean |
| `npm test` (Vitest: SSE parser, merge/dedupe, discovery grouping and ties, activity, replay helpers) | 9 passed |
| `npm run build` | built; one chunk-size warning (see §7) |
| `pytest tests/test_frontend_contract.py` | 2 passed |
| Backend suite (`pytest -m "not llm"`) | 316 passed, 1 deselected (the Ollama test), 0 failed, 14 min |
| Real browser (headless Chromium via `frontend/e2e/judge-flows.mjs`) against the live backend | 20 of 20 functional checks passed (after one fix, below); see the table |

Browser results, measured on one run each:

| # | Flow | Observed |
|---|---|---|
| 1 | Startup | Campaign Studio loads; sidebar shows API, FFmpeg, Tesseract and Ollama ok |
| 2 | Demo brief | Fields equal `DEMO_BRIEF`; a 2-character name shows the server's 422 under the field |
| 3 | Creation | Locked facts and approved claims ("30% off Summer dresses") shown |
| 4 | Execution | `/run` accepted, navigated to the workspace |
| 5 | Live events | 36 events over SSE while rendering |
| 6 | Refresh | 36 events before and after reload (timeline backfill) |
| 7 | Producer selection | NOVA selected, 3 eligible of 10 evaluated, LUMEN/ORBIT tie explained |
| 8 | Evidence | PASS, 9 fact rows, sampled-frames warning |
| 9 | Video | 720×1280, 15.0 s, played to 1.1 s, shown at 315×560 (9:16 preserved) |
| 10 | Approval | Bound to SHA-256; download 200, 1,045,038 bytes; campaign released |
| 11 | Rejection | Second campaign (LUMEN selected) rejected with a reason → `human_rejected` |
| 12 | Cancellation | Stopped during execution; repeat returned `already_cancelled: true` |
| 13 | Agent profiles | 5 production and 5 synthetic agents; no private key text in the page |
| 14 | Impersonation | Defence succeeded, 16/16 checks, 37.1 s |
| 15 | Fake reviews | Defence succeeded, 16/16 checks, 35.1 s |
| 16 | Bad work | Defence succeeded, 14/14 checks, 60.9 s; QUICKCUT 50 → 36, NOVA 50 → 55 |
| 17 | Reputation history | NOVA ledger row and chart "Score from 50 to 55 over 1 recorded change" |
| 18 | Reports | Markdown and JSON links return 200; report view renders checks and evidence |

The first scenario pass failed: the Trust Centre crashed while a run was active because `active_run` is a run-ID string, not an object. After the fix, all three passed. The campaign flows ran before this Trust-Centre-only fix. Other Run buttons were disabled while each scenario ran. There were no browser console errors
apart from the deliberate 422. Durations vary with CPU load and model latency.

An independent design review followed and changed the layout. Its findings, changes and final verification are in [`FRONTEND_INDEPENDENT_REVIEW.md`](FRONTEND_INDEPENDENT_REVIEW.md).


Typography and workspace correction (later on 28 December): see `docs/FRONTEND_TYPOGRAPHY_CORRECTION.md`.
