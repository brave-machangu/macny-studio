# API Specification (FastAPI, base `/api`, JSON)

No auth for the MVP (local demo); the operator is the only human user. OpenAPI at `/docs`.

**Implemented in Phase 1:** `GET /health`, `GET /api/agents[?include_test=&capability=]`,
`GET /api/agents/{id or handle}`, `GET /api/events[?after_seq=&limit=&campaign_id=&actor=]`
(returns `{items, next_after_seq}`), `GET /api/events/verify`. Note: `/health` is at the root,
not under `/api`.

**Implemented in Phase 2:**
| Method | Path | Result |
|---|---|---|
| POST | `/api/campaigns` | 201 `CampaignOut`. Created as `submitted` with facts **locked**. 422 on invalid facts |
| GET | `/api/campaigns` · `/api/campaigns/{id}` | `CampaignOut` (canonical facts, formatted placeholders, approved claims, sha256, integrity_ok) |
| PATCH | `/api/campaigns/{id}` | Always 409 `facts_locked`; the refusal is committed to the ledger |
| POST | `/api/campaigns/{id}/versions` | `{changes: {...}}` → 201 new campaign (version+1, `parent_campaign_id`), revalidated |
| POST | `/api/campaigns/{id}/plan` | 201 `PlanOut`: ATLAS strategy + scenes + discovery + selection. No rendering. 409 if state does not allow planning |
| GET | `/api/campaigns/{id}/plan` | Current plan, or 404 |
| POST | `/api/discovery/preview` | `{role, creative_style?, video_format?, include_test_agents?, min_reputation?}` → ranked candidates with factors, weighted scores and rejection reasons (the query is audited; nothing is assigned) |

Campaign states (Phase 2): `submitted → planning → planned | planning_failed`; `planned` and
`planning_failed` may be re-planned (new `plan_version`, previous plan superseded).

Validation rules for `CampaignCreate` (all money is `Decimal`; ROUND_HALF_UP to 0.01):
`0 < discount_percent < 100` (≤ 2 dp); prices > 0 (≤ 2 dp); `sale_price` computed if omitted,
and must equal `original × (100 − d)/100` exactly if supplied; a sale price without a discount
or original price is rejected; `end_date ≥ start_date`; campaign ≤ 90 days; `start_date` not in the
past; `video_format ∈ {9:16, 16:9}`; `duration_seconds ∈ {15, 20, 30}`;
`creative_style ∈ {lifestyle, product_showcase, bold_typography}`; currency ∈ {USD, EUR, GBP,
ZAR, ZWG}; brand colours `#RRGGBB` (1–4); website must end in `.example`, `.test` or `.invalid`;
the CTA and additional claims are rejected for free offers, guarantees, superlatives, false
urgency, scope expansion, raw numbers or percentages, or a weekday outside the campaign dates;
unknown fields are rejected.

## Agents
| Method | Path | Purpose |
|---|---|---|
| GET | `/agents?capability=&include_test=` | Directory |
| GET | `/agents/{id}` | Profile: owner, capabilities, permissions, fingerprint, reputation, status |
| GET | `/agents/{id}/history` | Tasks, verdicts, reviews, incidents |
| GET | `/agents/{id}/reputation` | Ledger rows with evidence links |
| GET | `/agents/{id}/reputation/verify` | Recompute vs. cache → `{ok, cached, computed}` |
| POST | `/agents/{id}/suspend` · `/reinstate` | Operator oversight `{reason}` |
| POST | `/discovery/preview` | `{capability}` → ranked candidates (read-only, logged) |

**Implemented in Phase 3** (production; SENTINEL verdicts are Phase 4):
| Method | Path | Result |
|---|---|---|
| POST | `/api/campaigns/{id}/render` | 202 `RenderJobOut` (`queued`). Uses the producer that discovery selected in the current plan. 409 `illegal_transition` unless the status is `planned` or `render_failed`; 409 `render_in_progress` if a job is active; 409 `plan_incomplete`; 404 |
| GET | `/api/render-jobs/{id}` | `RenderJobOut`: `queued → running → completed \| failed \| declined \| cancelled`, `error`, `artifact_id` |
| GET | `/api/campaigns/{id}/artifacts` | List of `ArtifactOut` (without manifest), oldest first |
| GET | `/api/artifacts/{id}` | `ArtifactOut` + full `manifest`; `verification_status: pending_verification`, `notice: "UNVERIFIED: …"` |
| GET | `/api/artifacts/{id}/preview` | `video/mp4` stream; headers `X-Verification-Status`, `X-MACNY-Notice`, `Cache-Control: no-store`. The SHA-256 is re-checked first: 409 `integrity_failure` on mismatch (logged) |
| POST | `/api/campaigns/{id}/cancel` | Optional `{reason}` → 200 `{status: cancelled, previous_status, render_job_cancelled}`. Returns after FFmpeg is stopped and temp files are removed. 409 if the campaign is already cancelled. Completed artifacts are kept |

`ArtifactOut`: id, campaign_id, producer_id, created_at, file_path (relative to the data dir),
sha256, size_bytes, width, height, duration_seconds, fps, codec, render_ms, template_id,
verification_status, manifest_sha256 (hash of the manifest file), submission_message_id
(the signed `artifact.submit`).

Campaign states (Phase 3): `planned → rendering → awaiting_verification | render_failed`;
`render_failed → rendering | planning`; every non-terminal state → `cancelled` (terminal).
Background workers use compare-and-set transitions, so a concurrent cancel always wins.

Manifest (`<artifact>.manifest.json`, also in `ArtifactOut.manifest`): `campaign` (id, version,
facts_sha256, plan id and version, approved facts), `producer` (id, handle, key fingerprint),
`template`, `decisions[]`, `assets[]` (id, licence, source, sha256), `fallbacks[]`, `scenes[]`
(start, end, transition, stable_window, sample_timestamp, texts with role, font, size, colour
and `box` [x, y, w, h]), `verification_samples[]`, `output` (ffprobe facts and faststart),
`render` (engine, preset, crf, threads, render_ms, filter_sha256, stages_ms), `file`
(name, sha256, size), `verification_status`.

## Verification, approval, release, reputation (implemented in Phase 4)
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/campaigns/{id}/plan?scenario=bad_work` | Controlled incorrect-work demo: only synthetic test agents (QUICKCUT) are eligible as producer; labelled in plan + ledger |
| POST | `/api/artifacts/{id}/verify` | Queue SENTINEL manually (normally automatic after the signed `artifact.submit`); 202 `{verification_job_id}`; 409 `job_in_progress` / `illegal_transition` |
| GET | `/api/verification-jobs/{id}` | `queued → running → completed/failed/cancelled`, `error`, `verification_id` |
| GET | `/api/verifications/{id}` | Full signed record: checks, expected/extracted facts, contradictions, partial reads, OCR confidence, sampling timestamps, policy hash, timings |
| GET | `/api/artifacts/{id}/verifications` | History for the artifact (records omitted) |
| POST | `/api/campaigns/{id}/approval` | Human gate `{artifact_id, decision: approve|reject, note, acknowledge_uncertainty}` → 201. 409: `not_verified`, `verification_failed` (a FAIL can never be approved), `uncertainty_not_acknowledged` (NEEDS_REVIEW), `integrity_failure` (file re-hashed ≠ verified bytes), `illegal_transition` |
| GET | `/api/artifacts/{id}/release` | The MP4, only if: approved by a human, verdict not FAIL, campaign `approved` (not cancelled), file SHA-256 = approved = verified. Else 403 `not_released` / 409 `integrity_failure`. Headers `X-Verification-Id`, `X-Approval-Id`, `X-Artifact-SHA256` |
| GET | `/api/artifacts/{id}/preview` | Unchanged: always labelled (`X-MACNY-Notice`), never a release |
| GET | `/api/agents/{ref}/reputation` | Score, status and the full evidence ledger |
| GET | `/api/agents/{ref}/reputation/verify` | Recompute from the ledger → `{stored, recomputed, chain_ok, consistent}` |
| GET | `/api/reputation/rules` | Rule table and the outcomes that never change reputation |
| POST | `/api/agents/{ref}/suspend` · `/reinstate` | Human review `{reason}`; never edits the score |

Campaign states added: `verifying, verified, verification_failed, needs_review, needs_human,
human_rejected, approved`. Verification runs in the same bounded job slot as rendering
(`render_max_concurrency`, default 1). Startup recovery: interrupted verification jobs → failed,
campaign `verifying → awaiting_verification` (no verdict, no reputation effect); verdicts stored but
not yet consumed are consumed exactly once.

## Campaigns (original plan; implemented endpoints are listed above and in Phase 2/3 sections)
| Method | Path | Purpose |
|---|---|---|
| POST | `/campaigns` | Body: `CampaignCreate` (see the Phase 2 rules above; the shape below is the original plan) |
| GET | `/campaigns` · `/campaigns/{id}` | List / detail (facts, tasks, artifacts, verdicts) |
| POST | `/campaigns/{id}/cancel` | `{reason}` → 202; state CANCELLED within 5 s |
| POST | `/campaigns/{id}/approval` | `{decision: approve|reject, note}` human gate |
| GET | `/campaigns/{id}/events` | **SSE** stream; `?after_seq=` resume; `event: <type>`, `id: <seq>` |
| GET | `/campaigns/{id}/replay` | Ordered events + graph snapshots + reputation-at-seq |
| GET | `/campaigns/{id}/replay/verify` | Hash chain check → `{ok, broken_at_seq}` |
| GET | `/artifacts/{id}/file` | Stream MP4 (`video/mp4`, range support via FileResponse) |

`BriefIn`:
```json
{ "business_name": "Joe's Bakery", "product": "Butter croissants",
  "discount_pct": 20, "regular_price": 4.00, "sale_price": 3.20, "currency": "USD",
  "start_date": "2027-01-05", "end_date": "2027-01-12",
  "cta": "Order at joesbakery.example", "tone": "warm", "aspect": "9:16",
  "notes": "free text for ATLAS" }
```
Validation (Pydantic): `0 < discount_pct < 100`; `sale_price == round(regular_price*(1-d/100), 2)`
(± 0.01) or 422; `start_date ≤ end_date`; URLs must use `.example` domains (synthetic only).

## Scenarios & system
| Method | Path | Purpose |
|---|---|---|
| GET | `/scenarios` | List S1–S3 with descriptions |
| POST | `/scenarios/{name}/run` | `{fresh: true}` → `{campaign_id, report_path}` |
| GET | `/scenarios/runs/{id}/report` | Markdown report from real events |
| GET | `/health` | `{db, ollama, ffmpeg}` status |
| GET | `/events?after_seq=` | Global SSE feed (activity panel) |

## Orchestration, live events and human control (implemented in Phase 5)
All endpoints refuse non-loopback clients (403 `loopback_only`, `allow_remote_clients=false`):
there is no authentication, so approval/cancel must never be reachable from another machine.

| Method | Path | Result |
|---|---|---|
| POST | `/api/campaigns/{id}/run` `{scenario?: "bad_work"\|"probation"}` | **202** `{execution_id, status:"running", acknowledge_ms, events, status_url}`; **409** `execution_in_progress` (with the running `execution_id`) or `illegal_transition` |
| GET | `/api/campaigns/{id}/status` | dashboard snapshot (below) |
| GET | `/api/campaigns/{id}/timeline?after=&limit=` | stored events in stream shape, `next_after` |
| GET | `/api/campaigns/{id}/events/stream?after=&follow=&close_on_idle=` | `text/event-stream`; honours `Last-Event-ID` |
| GET | `/api/executions/{id}` | one execution with metrics |
| POST | `/api/campaigns/{id}/approve` `{artifact_id?, artifact_sha256?, acknowledge_uncertainty, note}` | 201; defaults to the latest verified artifact; 409 `artifact_mismatch`/`verification_failed`/`uncertainty_not_acknowledged`/`integrity_failure` |
| POST | `/api/campaigns/{id}/reject` `{reason (≥3 chars), artifact_id?}` | 201 → `human_rejected` (allowed from verified, needs_review, needs_human) |
| POST | `/api/campaigns/{id}/cancel` `{reason?}` | 200 `{previous_status, already_cancelled, render_job_cancelled, stopped_ms}`; repeat → 200 `already_cancelled:true`; 409 only once `released` (approved but undelivered work can still be withdrawn) |
| GET | `/api/artifacts/{id}/release` | first successful download moves `approved → released` (`campaign.released` event) |
| POST | `/api/agents/{ref}/probation` `{reason}` | human-only supervised probation; 409 if the agent is already eligible |

### Execution states
`campaign_executions.status`: `running → awaiting_human → completed` (human decided), or
`failed` / `cancelled` / `interrupted` (restart). A partial unique index allows one `running`
row per campaign. The campaign state machine is in `PHASE_5_WALKTHROUGH.md §2`.

### Stream frame (one per stored event; `id` = ledger `seq`)
```
id: 57
event: verification.fact_checked
data: {"id":57,"event_id":"…uuid…","campaign_id":"c52178fc-…","timestamp":"2026-12-27T18:00:14.9Z",
       "type":"verification.fact_checked","action":"verification.fact_checked","outcome":"confirmed",
       "agent":{"handle":"SENTINEL","agent_id":"…","kind":"agent","is_test_agent":false},
       "state":"verifying","stage":"verifying",
       "explanation":"discount '30%': confirmed (OCR confidence 96.9)",
       "evidence_refs":["verification:…"],"duration_ms":null,
       "progress":{"done":4,"total":8,"unit":"required facts"},"data":{…},"hash":"…"}
```
Also sent: `retry: 3000` first, `: heartbeat <unix>` comments every `sse_heartbeat_seconds`
(15 s) of silence, and `event: stream.end` (`{last_event_id, state, reason}`) when
`follow=false` or `close_on_idle=true` and no automated work is pending. `duration_ms` and
`progress` are present only where code measured them (never estimated percentages).

Public event types (derived from the stored `action`, nothing synthesised):
`campaign.created, campaign.started, atlas.planning_started, campaign.state_changed,
llm.call, discovery.started, discovery.candidate_evaluated, discovery.partner_selected,
discovery.no_candidate, atlas.strategy_created, render.stage_entered, render.queued,
render.started, atlas.task_offered, producer.task_accepted, producer.decisions,
render.completed, artifact.submitted, verification.queued, verification.started,
verification.fact_checked, verification.verdict_signed, verification.completed,
reputation.updated, campaign.reassigning, campaign.reassigned, approval.requested,
execution.awaiting_human, campaign.approved, campaign.rejected, campaign.cancelled,
campaign.failed, campaign.interrupted, campaign.released, security.message_rejected`.

### Status example (`GET /status`, awaiting approval; live run `f12dd027`, trimmed)
```json
{"campaign_id":"f12dd027-…","status":"verified","stage":"awaiting_human_approval","resting":true,
 "execution":{"id":"bc45e0cc-…","status":"awaiting_human","metrics":{"acknowledge_ms":4.4,
   "planning_total_ms":18120.9,"planning_llm_ms":17995.5,"discovery_ms":43.0,
   "strategy_source":"llm","render_ms":[15904.5],"verification_ms":[29273.5],
   "automated_total_ms":63404.1}},
 "partners":{"producer":{"handle":"NOVA","reputation":65.0,"status":"active","score":0.725},
             "verifier":{"handle":"SENTINEL","reputation":54.0,"status":"active","score":0.645}},
 "verification":{"verdict":"pass","category":"verified","ocr_min_confidence":91.8},
 "approval":{"required":true,"decision":null},
 "release":{"eligible":false,"released":false,"url":null},
 "next_actions":["approve","reject","cancel"],"last_event_id":323}
```
After approval, `metrics` gains `human_decision` and `human_wait_ms`; the execution becomes
`completed`, and after the first download the campaign is `released`.
Frontend data sources: agent profiles `/api/agents`, reputation history
`/api/agents/{ref}/reputation`, discovery ranking and rejection reasons =
`discovery.candidate_evaluated` events (`data.rank/score/factors/rejection_reasons`),
verification evidence `/api/verifications/{id}`, previews `/api/artifacts/{id}/preview`,
Trust Replay = `/timeline` (identical shape to the stream).

## Trust and safety (implemented in Phase 6)
| Method | Path | Result |
|---|---|---|
| POST | `/api/messages` (signed `Envelope` JSON) | bus ingress. 200 `{accepted, reason, message_row_id, event_seq, incidents[]}`; a refusal is `accepted: false` plus the incident, not an HTTP error |
| POST | `/api/reviews` (signed `review.submit` envelope; payload `{subject, task_ref, rating 1..5, comment}`) | `{message_accepted, review: {status, reasons, misconduct, flags, task_outcome, reputation_effect: 0}}` |
| POST | `/api/campaigns/{id}/feedback` `{subject, artifact_id, rating, comment}` | 201 human feedback; accepted only after a human decision on that artifact; effect 0 |
| GET | `/api/reviews?campaign_id=&subject=&status=` · `/api/agents/{ref}/reviews` | reviews with reasons and flags |
| GET | `/api/security/incidents?campaign_id=` | `{kind, claimed_identity, attributed_to, attribution: registered_key\|none, message_row_id}` |
| GET | `/api/scenarios` | the three scenarios, the active run, the 50 most recent runs |
| POST | `/api/scenarios/{name}/run` | **202** `{run_id, status_url, events_url, report_url, sandbox: true}`; **409** `scenario_running` |
| GET | `/api/scenarios/runs/{run_id}` | `{status: running\|completed\|failed\|cancelled, result: pass\|fail\|inconclusive, checks {passed,total}, reputation, primary_database_unchanged}` |
| POST | `/api/scenarios/runs/{run_id}/cancel` | cooperative cancel (also cancels the sandbox campaign) → result `inconclusive` |
| GET | `/api/scenarios/runs/{run_id}/events?after=&limit=` | sandbox events in Trust Replay shape |
| GET | `/api/scenarios/runs/{run_id}/report?format=json\|md` | the stored report (409 while running) |

**Trust Replay event.** This is the stream shape plus the fields below. Scores come from
`reputation.changed` rows; nothing is reconstructed.
```json
{"id": 64, "timestamp": "…", "agent": {"handle": "REPUTATION"}, "type": "reputation.updated",
 "decision": "IMPERSONATION", "state": "verified", "evidence_refs": ["incident:…", "reputation:…"],
 "reputation": {"agent": "MIMIC", "before": 50.0, "after": 30.0, "delta": -20.0,
                "rule": "IMPERSONATION", "reason": "MIMIC 50 → 30 (-20, IMPERSONATION): …"},
 "scenario_run_id": "…", "sandbox": true, "fixture": false}
```
Fixture actions (what the scenario itself did) are events by `SCENARIO_FIXTURE` with
`fixture: true`. Everything else is the application's own record.

## Event types (SSE / replay)
`campaign.created, campaign.state, agent.thinking (llm call started/finished), discovery.ranked,
message.accepted, message.rejected, security.incident, artifact.created, verification.completed,
reputation.changed, review.accepted, review.rejected, approval.recorded, campaign.cancelled`.

Errors: RFC 7807-style `{type, title, detail}`; 403 for policy denials, 409 for illegal state transitions.
