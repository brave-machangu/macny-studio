# Phase 5 walkthrough: observable orchestration and live human control

One request runs the whole multi-agent workflow. Every step streams live from the ledger, and a
human can cancel at any point. The workflow always stops at an explicit human approval.

```
POST /api/campaigns/{id}/run  ──202 {execution_id}──►  client opens /events/stream
   │ (background task, single worker)
   ├─ validate + locked facts            campaign.started
   ├─ ATLAS planning (local LLM)         atlas.planning_started, llm.call
   ├─ discovery producer + verifier      discovery.started, candidate_evaluated×N, partner_selected
   ├─ plan stored                        atlas.strategy_created
   ├─ signed task.offer / task.accept    atlas.task_offered, producer.task_accepted
   ├─ render (job slot)                  render.started, render.completed
   ├─ signed artifact.submit             artifact.submitted
   ├─ SENTINEL (job slot)                verification.started, fact_checked×8, verdict_signed, completed
   ├─ reputation                         reputation.updated
   ├─ FAIL → one reassignment            campaign.reassigning, campaign.reassigned → render again
   └─ approval.requested, execution.awaiting_human        ◄── STOP. Only a human continues.
POST /approve | /reject {reason} | /cancel        GET /release → campaign.released
```

## 1. Asynchronous orchestration (`production/orchestrator.py`)
- `/run` validates the request, inserts a `campaign_executions` row and schedules
  `orchestrator.execute` on the `RenderManager`, all before it returns. The executor reuses the
  Phase 2–4 code paths: `Atlas.plan`, `discovery.find`, `pipeline.run_job`,
  `queue_verification`, `run_verification_job` and `accept_verdict`. No logic is duplicated.
- The execution registers under the campaign, so `active_job_for` and `cancel_campaign` cover
  it the same way they cover a manual render.
- LLM planning does **not** hold the job slot. Rendering and verification take the shared
  `Semaphore(1)` only while they run, so a slow model never blocks another campaign's render.
- Resume points: from `submitted`/`planning_failed` the run plans, from
  `planned`/`render_failed` it renders, and from `awaiting_verification` it verifies. A retry
  after a failure or a restart therefore continues from the last safe state.
- The outcome is read back from the stored campaign state (`_finish`) and is never assumed.
  Any exception moves the campaign to a retryable state and marks the execution `failed`.

## 2. State machine (`campaigns/service.py::TRANSITIONS`)
| From | Allowed to |
|---|---|
| submitted | planning, cancelled |
| planning | discovering, planned, planning_failed, cancelled |
| discovering | planned, planning_failed, cancelled |
| planned | planning, rendering, cancelled |
| planning_failed | planning, cancelled |
| rendering | awaiting_verification, render_failed, cancelled |
| render_failed | rendering, planning, cancelled |
| awaiting_verification | verifying, cancelled |
| verifying | verified, verification_failed, needs_review, awaiting_verification, cancelled |
| verification_failed | reassigning, needs_human, cancelled |
| reassigning | rendering, needs_human, cancelled |
| verified / needs_review | approved, human_rejected, cancelled (needs_review also → awaiting_verification) |
| needs_human | planning, human_rejected, cancelled |
| human_rejected | planning, cancelled |
| approved | released, cancelled |
| released, cancelled | *(final)* |

The lifecycle stages the brief asked for are a **view** (`STAGES`) over these states:
Created = submitted, Awaiting human approval = verified, Needs review = needs_review,
Failed = planning_failed / render_failed / needs_human, and Rejected = human_rejected.

Guarantees:
- **Invalid transitions** raise `illegal_transition` (409).
- **Stale workers** cannot overwrite newer decisions. Every automated step uses
  compare-and-set (`transition_if(expected → new)`). A worker that finds the campaign already
  cancelled, or decided by a human, stores its evidence and stops.
- **Duplicate execution** is blocked twice. A partial unique index `ux_execution_running`
  allows one `running` row per campaign, and the manager also checks `active_job_for`. Both
  return 409 with the existing `execution_id`.
- **Overlapping jobs** cannot happen: there is one execution task per campaign, and
  render/verify share one job slot.
- **No automatic approval.** No code path from automation reaches `approved`. Only
  `/approve` (`actor = HUMAN_OPERATOR`) does, and it re-hashes the file and checks it against
  the verified bytes and an optional `artifact_sha256`.

## 3. Live events (SSE)
- **Source of truth.** The events table is the only source. The SSE `id` is the hash-chain
  `seq`, which is strictly increasing and permanent. The public `type` is derived from the
  stored action and data (`api/orchestration.py::event_type`); nothing is synthesised.
- **Delivery.** The generator polls the database every 250 ms with a fresh session and sends
  only `seq > last`. There is no in-memory fan-out, so any number of observers see the same
  ordered sequence, and a dead observer holds nothing.
- **Reconnection.** The browser `EventSource` resends `Last-Event-ID` automatically, and
  `?after=` does the same for other clients. The server rebuilds the campaign state as of
  that event from the ledger, so resumed frames carry correct `state` values. Clients
  deduplicate by `id`: anything at or below the last seen id is already handled.
- **Heartbeats.** A `: heartbeat` comment goes out every 15 s of silence so proxies keep the
  connection open (tested at 0.2 s).
- **Disconnect.** `request.is_disconnected()` ends the generator. Execution is a separate task
  and is never affected by it (demo: observer closed after 20 events, run finished, reconnect
  delivered the rest).
- **History.** `/timeline` returns the same objects as the stream; it is the Trust Replay feed.

### Why SSE rather than WebSockets
The browser only *receives* live data; commands (run, approve, cancel) are ordinary audited POSTs.
SSE is plain HTTP with built-in reconnect and `Last-Event-ID`, which maps exactly onto our
sequence numbers; no extra library, no custom heartbeat/ack protocol, works with curl. WebSockets
would add bidirectional framing we do not need and resumption we would have to build ourselves.
Cost: one-way only; ~6 connections per origin on HTTP/1.1 (fine for a local demo).

## 4. Cancellation
`POST /cancel` works in every non-final state, including planning, discovering, rendering,
verifying and reassigning, and even `approved` before delivery. Only `released` refuses it. In
that order it:
1. Moves the campaign to `cancelled` with a compare-and-set and records `campaign.cancelled`.
2. Sets the execution's cancel event and kills a running FFmpeg or Tesseract process group.
3. Waits for the task to stop and records `cancel_response_ms`.

Further guarantees:
- **Planning.** The cancel event aborts the LLM call, or ATLAS sees it at its next compare-and-set.
- **Reassignment.** The new render job is created only if `reassigning → rendering` succeeds.
- **Evidence is kept.** Events, plans, messages and verifications are never deleted. A
  partially rendered file is removed, because it was never a submitted artifact.
- **Nothing is released.** Release requires `approved` or `released`.
- **No penalties.** Cancellation is a human decision, not agent failure.
- **Idempotent.** A repeat request returns 200 with `already_cancelled: true`.

## 5. Transaction consistency
- **One transaction per step.** Each state change commits together with its event and the
  rows it describes: plan with plan.created, verdict with reputation and transition.
- **Exactly-once reputation.** It still rests on the unique idempotency key and
  `consequences_applied` (Phase 4).
- **Database errors leave a retryable state.** The test makes `queue_verification` raise
  `OperationalError`. The campaign stays `awaiting_verification`, the execution is `failed`
  with the error, and `/run` resumes at verification and passes.
- **Timing is split.** Human waiting time (`human_wait_ms`, wall clock from the end of
  automation to the decision) is stored apart from the automated monotonic timings.

## 6. Recovery and failure behaviour
| Situation | Behaviour (tested) |
|---|---|
| Ollama unavailable | labelled template fallback (`strategy_source: template_fallback`), run continues |
| render failure (FFmpeg missing) | `render_failed`, execution `failed`, no agent penalised, `/run` retries |
| verification unavailable | NEEDS_REVIEW infrastructure or back to `awaiting_verification` (Phase 4) |
| no eligible producer | `planning_failed`, `discovery.no_candidate`, `campaign.failed` with reason |
| no independent verifier (SENTINEL suspended) | same, for the verifier role |
| restart mid-execution | startup `recover_executions`: planning/discovering → planning_failed, reassigning → needs_human, running executions → `interrupted` + `campaign.failed`; `/run` resumes |
| browser disconnect | stream ends; execution unaffected |
| duplicate `/run` | 409 with the running execution id |
| interrupted verification | Phase 4 `recover_verifications` (job failed, campaign → awaiting_verification) |
| cancelled reassignment | no second render |
| DB error mid-step | retryable state, execution failed, never success |

## 7. Reputation decisions this phase
- **Docs corrected.** The asymmetric deltas alone do not stop farming. The actual protections
  are listed in TRUST_AND_REPUTATION §2.
- **Supervised probation added**, because an agent below 40 could otherwise never get work
  again. It is human-granted, gives no points, applies only to runs with
  `scenario=probation`, and is settled by real verdicts. Scoring rules are unchanged.

## 8. Interview questions
1. *Why does `/run` return 202 instead of waiting?* A run takes 20–90 s. Holding an HTTP
   request open that long couples the client's connection to the work, so a dropped tab would
   look like a failure. Instead we return an id immediately and let any number of observers
   follow the ledger.
2. *How do you stop a slow worker from overwriting the human's cancel?* Every automated
   transition is compare-and-set on the expected state. The cancel commits first, so the
   worker's CAS fails and it stops. Its evidence (for example a verdict) is stored but has no
   effect.
3. *What happens if the client reconnects after missing 30 events?* `EventSource` resends
   `Last-Event-ID`, and we query `seq > id` from the database. That gives exactly the missed
   events, in order. Ids are ledger sequence numbers, so they are never reused.
4. *Why poll SQLite instead of an in-process pub/sub?* The database already orders and
   persists every event. A pub/sub would be a second source of truth that loses events across
   restarts. Polling at 250 ms costs one indexed query per observer, which is fine locally;
   with many observers a notify channel would trigger a re-read.
5. *Could the orchestrator approve its own work?* No. Automation can reach `verified` or
   `needs_review` at most. `/approve` is a separate human request, bound to the verified
   SHA-256 and restricted to loopback clients. A test asserts that release is 403 before
   approval.

## 9. Measured results
See PERFORMANCE_REPORT §Phase 5 and `data/demo/phase5-*.json` (live server, real Ollama).
