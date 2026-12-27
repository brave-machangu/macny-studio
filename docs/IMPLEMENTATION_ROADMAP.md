# Implementation Roadmap (≈ 17 h total budget)

Principle: **thin end-to-end slice first**. By the end of Phase 5 (≈ hour 10) a real campaign
must produce a verified MP4 through the API; then trust scenarios, then UI. Each phase ends with
green tests and a local commit. Budget revised from 24 h to 17 h on 2026-12-27 (team decision).

| # | Phase | Depends on | Est. | Status |
|---|---|---|---|---|
| 0 | Planning docs | — | 1.0 h | ✅ done |
| 1 | Backend skeleton, DB, registry + keys, identity, policy, message bus, event ledger | 0 | 1.5 h | ✅ done |
| 2 | Facts module, Ollama client, ATLAS planning, discovery, LUMEN/ORBIT, registry sync | 1 | 1.5 h | ✅ done |
| 3 | FFmpeg engine + NOVA/LUMEN/ORBIT producers, signed artifacts, cancel, OCR smoke | 1, 2 (facts) | 2.0 h | ✅ done (artifacts pending SENTINEL) |
| 3B | Commercial visual quality: product photography, logos, kinetic type (PHASE_3B_VISUAL_PLAN.md) | 3, 4; assets supplied by the team | — | partial: assets integrated, see plan §0 |
| 4 | SENTINEL fact/media/OCR checks + reputation ledger, first full ATLAS → producer → SENTINEL workflow, approval + release gate | 1, 3 | 2.0 h | ✅ done (see PHASE_4_WALKTHROUGH.md) |
| 5 | SSE live events, one-call campaign orchestration (`POST /campaigns/{id}/run`), remaining state-machine polish (approval gate, cancel and verify chaining already done in Phase 4) | 2, 3, 4 | 1.0 h | ✅ done (see PHASE_5_WALKTHROUGH.md) |
| 6 | Adversarial behaviours + S1/S2/S3 + reports | 4, 5 | 1.5 h | ✅ done (see PHASE_6_WALKTHROUGH.md) |
| 7 | Frontend: directory, profile, brief form, live campaign view, cancel/approve | 5 | 2.5 h | mandatory |
| 8 | Trust Replay UI + chain verify + Attack lab page | 6, 7 | 1.5 h | mandatory |
| 9 | Demo hardening, README, interview prep | all | 1.0 h | mandatory |
| — | Buffer | — | 1.0 h | |
| O | Optional OP-1…OP-5 (see PRD), 1080x1920 export after benchmark | 9 | — | optional |

Critical path: 2 → 3 → 4 → 5 → 7 → 8 → 9. Phase 6 can run in parallel with 7.

## Phase details

### 1 — Skeleton & trust primitives
Build: `.venv`, `requirements.txt`, FastAPI app, SQLAlchemy models (DATABASE_DESIGN), `reset_db`
seeding 3 primary + 5 test agents with Ed25519 keys, `identity.sign/verify`, `policy.allow`, `eventlog.append/verify`.
Acceptance: `GET /health` OK; `GET /agents` returns 8 agents with distinct fingerprints/owners.
Tests: sign/verify roundtrip; tampered payload fails; wrong key fails; policy allow/deny matrix;
hash chain detects modified row; handle homoglyph collision refused.

### 2 — Facts, LLM, ATLAS, discovery
Build: `BriefIn` validation, `CampaignFacts` (locked), `facts.format_*`, `facts.extract_claims(text)`;
`llm.generate(schema, prompt)` with retries + `llm_calls` logging; ATLAS creative plan; `discovery.find`.
Acceptance: brief → plan JSON with no digits; discovery returns ranked list with breakdown and
exclusion reasons; changing reputations changes the ranking.
Tests: price-consistency 422; claim extraction (%, $, dates, "free"); discovery filters (suspended,
low rep, owner conflict, unavailable) and deterministic tie-break; LLM client with stub transport
(schema failure → retry → template fallback labelled); `@llm` test hitting Ollama.

### 3 — Renderer & producers (done 2026-12-27; see PHASE_3_WALKTHROUGH.md)
Delivered: engine in `backend/app/render/` (not a top-level `renderer/`, to keep imports
simple); NOVA, LUMEN and ORBIT studios; signed offer/accept/submit; artifacts with SHA-256 and
manifest; cancel, restart recovery; OCR smoke test 24/24 facts; isolated benchmark. Measured
results: `PERFORMANCE_REPORT.md`. The original plan follows.

### 3 — Renderer & NOVA (original plan)
Build: `renderer.render(storyboard, facts, aspect, out)` (drawtext/xfade/anullsrc/libx264), placeholder
substitution, `ffprobe` wrapper, cancellable subprocess.
Acceptance: produces playable 720x1280 H.264 MP4, 15–30 s, < 10 MB, in < 60 s. Benchmark
1080x1920; enable as an optional export setting only if render time stays < 90 s.
Tests: render a 3-scene fixture, ffprobe asserts codec/res/duration/audio; text escaping (`:`, `'`, `%`);
cancel kills process.

### 4 — SENTINEL & reputation
Build: checks F1–F4, M1–M3, O1 (tesseract 5.3.4 OCR on extracted frames, three-way verdict pass/fail/needs_review); `verifications` rows; `reputation.apply` with evidence guard; auto-suspend.
Acceptance: correct video PASS; video with wrong discount FAIL with expected/found evidence.
Tests: each check positive/negative; apply() without evidence raises; recompute == cache; suspension at < 20.
Required OCR tests: correct discount recognised; incorrect discount detected; incorrect price
detected; low-confidence OCR → needs_review; missing required advertising information → fail.

### 4 — done 2026-12-27
Delivered: SENTINEL (`agents/sentinel.py`) with integrity, identity, technical (incl. full
decode), sampled-frame OCR fact checks and contradiction detection; signed `verdict.issue`;
coordinator `accept_verdict` (ATLAS) with one automatic reassignment; reputation ledger
(`core/reputation.py`) with idempotency, lock-first concurrency, recompute, suspension;
human approval and release endpoints; QUICKCUT synthetic faults. Acceptance met: correct video
PASS (8/8 facts, conf ≥ 92), wrong discount (70%) FAIL with expected/found evidence, all
required OCR tests in `tests/test_verification_e2e.py` with real FFmpeg + Tesseract.

### 5 — Orchestration
Build: bus acceptance pipeline, campaign state machine, retry with re-discovery, SSE with resume,
cancel token, human approval.
Acceptance: `POST /campaigns` → events stream → AWAITING_HUMAN with real MP4 in ≤ 3 min;
cancel during render → CANCELLED in < 5 s.
Tests: integration test with stubbed LLM end-to-end; illegal transitions 409; SSE resume `after_seq`.

### 6 — Adversarial scenarios
Build: MIMIC, SHILL-1..3, QUICKCUT behaviours; `scripts/run_scenario.py`; report generator.
Acceptance: assertions in SECURITY_TEST_PLAN hold; reports list reputation before → after.
Tests: `tests/adversarial/test_s1_impersonation.py`, `test_s2_fake_reviews.py`, `test_s3_bad_work.py`,
plus prompt-injection and permission-denial tests.

### 7 — Frontend core
Build: Vite+TS+Tailwind+React Flow; pages Directory, Agent Profile, New Campaign, Campaign Live
(graph + feed + video player + Cancel/Approve).
Acceptance: full happy path from browser without curl.
Tests: vitest + Testing Library for brief form validation, event reducer (events → graph state), cancel button.

### 8 — Trust Replay & Attack lab
Build: replay scrubber (step N → graph + reputations), evidence drill-down, chain verify badge,
Attack lab with three Run buttons and report view.
Acceptance: scrubbing reproduces the live run; tampering with DB flips verify to broken at seq N.
Tests: reducer replay(events[0..N]) equals snapshot; reputation-at-seq unit test (backend).

### 9 — Demo hardening
Seed demo brief(s), `make demo`-style script, warm Ollama (`keep_alive`), README run steps,
3-minute demo script, interview cheat sheet (where to change a rule delta / add a check).

## Testing requirements (global)
- `pytest -q -m "not llm"` must pass offline in < 60 s; target ≥ 80 % coverage of `core/`.
- `pytest -m llm` smoke test before demo.
- No test may write to `data/macny.db` (use tmp SQLite).

## Fallback strategy (cut in this order if behind)
1. Hour 10 checkpoint: if no verified MP4 via API, freeze features and finish Phases 3–5 only.
2. Drop optional OP-* entirely (already default).
3. Replace React Flow graph with a static vertical timeline (keep Replay scrubber).
4. Attack lab UI → CLI scenarios + markdown reports shown in README (still reproducible).
5. 16:9 only, 3 scenes, single template.
6. If Ollama is unstable: labelled template fallback path is already a real code path — demo
   continues with "LLM unavailable" visible in the UI. Never hide it.
7. Last resort: backend + CLI + generated reports + MP4s, frontend reduced to directory + replay.

## Risks, inconsistencies and missing dependencies
| Risk | Impact | Mitigation |
|---|---|---|
| qwen3:1.7b is small; 4096-token context; schema drift | Weak or invalid creative output | Tiny prompts, strict schemas, 2 retries, labelled template fallback; facts never come from the LLM |
| Cold model load ≈ 8 s; GPU frees VRAM when idle | Slow first step in the demo | `keep_alive: "30m"` and a warm-up call at startup |
| "Three independent agents" while sharing one process and one model | Judges question independence | Documented as **logical** isolation (separate keys, owners, scopes, histories; bus-only interaction; deterministic verifier). No OS-level isolation is claimed. OP-3 adds processes |
| OCR accuracy on rendered frames; tesseract not yet installed (needs sudo) | False fail/pass on visible claims | High-contrast templates, OCR at native resolution; low confidence → `needs_review` (human), never auto-pass |
| FFmpeg drawtext escaping (`%`, `:`, `'`) | Broken renders | `escape_drawtext()` with unit tests; `textfile=` option |
| Remotion requested "where justified" | Needs a headless Chromium download and adds complexity | Deferred (OP-2) |
| Disk: WSL reports ~946 GB free, but the host has ~50 GB | Disk fills | MP4s are small (< 10 MB); `data/` is gitignored; cleanup script |
| PEP 668 blocks system pip | Install fails | `.venv` is mandatory |
| Hash chain can be fully rewritten by anyone with DB write access | Over-claiming integrity | Documented as tamper-evident only; head hash anchored externally (reports / commit messages) |
| S3 needs NOVA unavailable so that QUICKCUT is chosen honestly | It could look staged | The report states that the scenario sets `available=false`; `--cumulative` mode shows the reputation-based exclusion |
| Scope: 9 phases in 17 h | Incomplete demo | Hour-14 checkpoint and the ordered fallback list above |
