# Judging Criteria Matrix

## Official requirements → implementation → test → demo
| Req | Implementation | Automated test | Demo moment |
|---|---|---|---|
| R1 Agent profiles (capabilities, owners, permissions) | ✅ `agents` table, `GET /api/agents/{id}`, explicit `scripts.sync_registry` (keeps identity) | ✅ `test_api.py`, `test_registry.py`, `test_registry_sync.py` | Open NOVA/LUMEN/ORBIT profiles: scopes, specialties, fingerprints |
| R2 Autonomous discovery | ✅ `core/discovery.py`: filters + weighted ranking, every candidate stored in `discovery_runs`; ATLAS selects by rank | ✅ `test_discovery.py` (style, format, availability, tie-break, owner conflict, verified performance), `test_atlas.py::test_atlas_and_discovery_code_do_not_name_partners` | `POST /api/discovery/preview` for each style → NOVA / LUMEN / ORBIT; toggle availability → selection changes |
| R3 Three agents, one real task | ✅ planning (ATLAS, real local LLM) + ✅ production (discovery-selected NOVA/LUMEN/ORBIT render a real MP4, signed offer/accept/submit) · ⏳ SENTINEL verdict (Phase 4) | ✅ `test_atlas.py`, `test_production_api.py`, `test_render_ffmpeg.py`, `test_ocr_smoke.py` | Submit brief → plan → render → play MP4 marked *pending verification* |
| R4 Reputation up & down | Evidence-backed ledger, rule table | `test_reputation.py` (evidence guard, recompute, suspension) | Ledger "Why?" links after S3: QUICKCUT −15, NOVA +6 |
| R5 Oversight, visibility, cancel | ✅ Cancel kills FFmpeg process group, nothing released; restart recovery; ledger of decisions · ⏳ SSE, approval gate | ✅ `test_cancel_stops_render_and_releases_nothing`, `test_restart_reconciles_interrupted_jobs_and_orphan_files` · ⏳ `test_approval.py`, `test_sse_resume.py` | Cancel a running render live; suspend an agent and rerun discovery |
| R6a Impersonation | Ed25519 envelopes, nonce, homoglyph handle rule | `tests/adversarial/test_s1_impersonation.py` | Attack lab S1 → 3 incidents, MIMIC 50→25 |
| R6b Fake reviews | Review validity rules, burst detection, weighting | `test_s2_fake_reviews.py` | S2 → 5 rejections, ranking unchanged |
| R6c Bad work | SENTINEL F1–F4/M1–M3, re-discovery | `test_s3_bad_work.py` | S3 → FAIL evidence (expected 20 %, found 30 %), retry with NOVA passes |
| Test agents separate | `is_test_agent` flag, own owners/keys | asserted in scenario tests | Badges in directory |
| Document each scenario | Auto-generated reports from events | report generator test | Show report markdown |

## Scoring categories
| Category (pts) | How we score |
|---|---|
| Teamwork & discovery (25) | Dynamic capability discovery with logged scoring, offer/accept handshake, conflict-of-interest rule, re-discovery after failure |
| Trust & safety (25) | Cryptographic identity, deterministic policy engine, evidence-only reputation, review validity, 3 scenarios + prompt-injection test, human gate |
| Code quality (20) | Small typed modules, Pydantic boundaries, deterministic core with high test coverage, offline test suite, clear docs |
| Original thinking (15) | Trust Replay with a hash-linked, tamper-evident log and reputation-at-time-N; "LLM never touches facts": locked facts + per-campaign enum schemas + placeholders; CTA weekday consistency check; Beta-prior success rate that never fabricates history |
| Demo & explanation (15) | Scripted 3-min demo, live attack lab, interview cheat sheet for quick code changes |

## Likely interview modifications (pre-rehearse)
- Change a reputation delta (`RULES` in `core/reputation.py`) and rerun S3.
- Add a banned claim pattern (`_PATTERNS` in `core/claims.py`) and add a test case in `test_claims.py`.
- Change discovery weights or minimum reputation (`config.py`, or `MACNY_DISCOVERY_WEIGHT_*` env vars).
- Add a creative style: `CreativeStyle` in `campaigns/schemas.py` plus `style.`/`specialty.` capabilities in `registry/specs.py`, then `scripts.sync_registry`.
- Add an opening hook template (`HOOKS` in `core/storyline.py`).
- Add a new permission scope and deny it.

## Phase 2 evidence (2026-12-27)
- `pytest`: 183 passed offline; `pytest -m llm`: 1 passed (real qwen3:1.7b).
- Real Macny Fashion plan: strategy from the LLM in 2.3 s warm (12.1 s cold), producer NOVA
  0.7250 vs LUMEN/ORBIT 0.5850, verifier SENTINEL. Facts in the scenes: 30% OFF, Now $35 (was $50),
  8–10 January 2027.

## Phase 3 evidence (2026-12-27)
- Real MP4s via the API, producer chosen by discovery from style alone: lifestyle → NOVA
  (`nova_evening`), product_showcase → LUMEN (`lumen_type_card`, labelled fallback: no approved
  photo), bold_typography → ORBIT (`orbit_brand_burst`). 720x1280, 15.0 s, 30 fps, H.264 yuv420p,
  faststart, all `pending_verification`.
- OCR smoke (Tesseract 5.3.4, real frames): 24/24 required facts, minimum confidence 81.6; wrong
  prices and discounts are not reported as found.
- Engineering trade-offs: `ARCHITECTURE_DECISIONS.md` (15 ADRs); measurements:
  `PERFORMANCE_REPORT.md`.
