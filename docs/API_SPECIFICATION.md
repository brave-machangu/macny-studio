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

## Event types (SSE / replay)
`campaign.created, campaign.state, agent.thinking (llm call started/finished), discovery.ranked,
message.accepted, message.rejected, security.incident, artifact.created, verification.completed,
reputation.changed, review.accepted, review.rejected, approval.recorded, campaign.cancelled`.

Errors: RFC 7807-style `{type, title, detail}`; 403 for policy denials, 409 for illegal state transitions.
