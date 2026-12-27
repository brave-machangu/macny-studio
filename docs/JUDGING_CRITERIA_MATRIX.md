# Judging Criteria Matrix

## Official requirements → implementation → test → demo
| Req | Implementation | Automated test | Demo moment |
|---|---|---|---|
| R1 Agent profiles (capabilities, owners, permissions) | ✅ `agents` table, `GET /api/agents/{id}`, explicit `scripts.sync_registry` (keeps identity) | ✅ `test_api.py`, `test_registry.py`, `test_registry_sync.py` | Open NOVA/LUMEN/ORBIT profiles: scopes, specialties, fingerprints |
| R2 Autonomous discovery | ✅ `core/discovery.py`: filters + weighted ranking, every candidate stored in `discovery_runs`; ATLAS selects by rank | ✅ `test_discovery.py` (style, format, availability, tie-break, owner conflict, verified performance), `test_atlas.py::test_atlas_and_discovery_code_do_not_name_partners` | `POST /api/discovery/preview` for each style → NOVA / LUMEN / ORBIT; toggle availability → selection changes |
| R3 Three agents, one real task | ✅ planning (ATLAS, real local LLM) + ✅ production (discovery-selected NOVA/LUMEN/ORBIT render a real MP4, signed offer/accept/submit) + ✅ SENTINEL independent verification with signed verdict, human approval, release (Phase 4) | ✅ `test_atlas.py`, `test_production_api.py`, `test_ocr_smoke.py`, `test_verification_e2e.py::test_correct_campaign_is_verified_approved_and_released` | Brief → plan → render → SENTINEL PASS → approve → download released MP4 (`scripts/phase4_demo.py`) |
| R4 Reputation up & down | ✅ `core/reputation.py`: evidence-backed ledger, one-table rules, idempotent, lock-first concurrency, recompute, auto-suspension | ✅ `test_reputation.py` (evidence guard, duplicates, 24-thread race, clamp + reconstruction, restart, suspension, signed vs forged violation), `test_verification_e2e.py` | `GET /api/agents/QUICKCUT/reputation`: 50 → 36 after a 70% video; NOVA 50 → 55 after its PASS |
| R5 Oversight, visibility, cancel | ✅ Cancel kills FFmpeg process group, nothing released; restart recovery; ledger of decisions · ⏳ SSE, approval gate | ✅ `test_cancel_stops_render_and_releases_nothing`, `test_restart_reconciles_interrupted_jobs_and_orphan_files` · ⏳ `test_approval.py`, `test_sse_resume.py` | Cancel a running render live; suspend an agent and rerun discovery |
| R6a Impersonation | Ed25519 envelopes, nonce, homoglyph handle rule | `tests/adversarial/test_s1_impersonation.py` | Attack lab S1 → 3 incidents, MIMIC 50→25 |
| R6b Fake reviews | Review validity rules, burst detection, weighting | `test_s2_fake_reviews.py` | S2 → 5 rejections, ranking unchanged |
| R6c Bad work | ✅ SENTINEL facts/contradictions/technical/integrity checks; QUICKCUT synthetic faults; one automatic reassignment via discovery | ✅ `test_verification_e2e.py` (70% discount, $45, missing price, conflicting badge, truncated, corrupt, tampered) | `plan?scenario=bad_work` → FAIL ("shows 70% but approved is 30%") → reassigned → NOVA PASS |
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
- Change a reputation delta (`RULES` in `core/reputation.py`) and rerun `pytest tests/test_reputation.py tests/test_verification_e2e.py -k wrong_discount`.
- Change a verification threshold (`verify_*` in `config.py`); the policy hash changes so cached verdicts are not reused.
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

## Phase 4 evidence (2026-12-27)
- Real verdicts on real 720p renders: correct NOVA video PASS (8/8 facts, min confidence 92.0, 20
  sampled frames); QUICKCUT 70% / $45 / missing price / conflicting badge → FAIL incorrect_facts;
  truncated and corrupt files → FAIL poor_quality; file changed after submission → FAIL
  integrity with no penalty; low-confidence (threshold-driven) and missing tesseract → NEEDS_REVIEW
  with no penalty. Reputation and reassignment details: `PHASE_4_WALKTHROUGH.md`.

## Phase 5 evidence (2026-12-27)
- One request runs the workflow: `POST /run` → 202 (server acknowledge 4.4 ms) → real LLM plan
  → discovery → signed offer/accept → render → SENTINEL PASS → `approval.requested`, stopped
  at the human gate (release 403 until approval). Approve → release 200 → `released`.
- Observable: 57 real events for one campaign over SSE, each with agent, state, explanation and
  evidence; measured durations and fact-check progress (`done/total required facts`) only where
  measured. Reconnect with `Last-Event-ID` delivered exactly the missed events.
- Human control: cancel during planning/rendering/verifying/reassignment (tests), live cancel
  during rendering answered in 764 ms, repeat cancel idempotent, no agent penalised.
- Controlled bad work live (scratch DB): QUICKCUT 70% → FAIL (−14) → reassigned via discovery
  in 35 ms → NOVA PASS → human rejection recorded with reason.
- Tests: `tests/test_orchestration.py` (11 tests, real FFmpeg/Tesseract).

## Phase 6 evidence (2026-12-27)
| Mandatory demo | Command | Live result (2 runs each, real Ollama/FFmpeg/Tesseract) |
|---|---|---|
| Impersonation | `python -m scripts.run_scenario impersonation` | PASS 16/16 twice; MIMIC 50 → 20 (proven by its own key), NOVA 50 → 55 (own verified work only), replay and unregistered key penalise nobody |
| Fake reviews | `python -m scripts.run_scenario fake_reviews` | PASS 16/16 twice; QUICKCUT stays 50 after 4 positive fakes, NOVA unaffected by smear, shills 30/40/30, valid controls accepted with effect 0 |
| Bad work | `python -m scripts.run_scenario bad_work` | PASS 14/14 twice; QUICKCUT 70% → FAIL → 36, reassigned to NOVA → PASS → 55, stopped at human gate |
- Isolation: each run has its own sandbox; primary database fingerprint 388 events before and
  after all six runs (`unchanged: true` in every report).
- Tests: `tests/test_scenarios.py`, `tests/test_trust_rules.py`; regression 302 passed.
