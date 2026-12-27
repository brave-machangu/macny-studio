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

## Campaigns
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
