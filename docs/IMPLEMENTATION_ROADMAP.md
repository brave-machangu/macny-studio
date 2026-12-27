# Implementation Roadmap (≈ 24 h budget)

Principle: **thin end-to-end slice first** (by hour ~12 a real campaign must produce a verified MP4
via the API), then trust features, then UI polish. Each phase ends with green tests.

| # | Phase | Depends on | Est. | Mandatory |
|---|---|---|---|---|
| 0 | Planning docs (this) | — | 1.0 h | ✅ |
| 1 | Backend skeleton, DB models, seed agents + keys, identity, policy, event log | 0 | 2.5 h | ✅ |
| 2 | Facts module, Ollama client, ATLAS planning, discovery | 1 | 2.0 h | ✅ |
| 3 | Renderer (FFmpeg) + NOVA storyboard → MP4 | 1, 2 (facts) | 2.5 h | ✅ |
| 4 | SENTINEL checks + reputation ledger | 1, 3 | 2.0 h | ✅ |
| 5 | Orchestrator state machine, message bus, SSE, cancel, approval gate | 2, 3, 4 | 2.0 h | ✅ |
| 6 | Adversarial agents + S1/S2/S3 + reports | 4, 5 | 2.5 h | ✅ |
| 7 | Frontend: directory, profile, brief form, live campaign graph, cancel/approve | 5 | 3.5 h | ✅ |
| 8 | Trust Replay UI + chain verify + Attack lab page | 6, 7 | 2.0 h | ✅ |
| 9 | Demo hardening, README, recorded demo, interview prep | all | 2.0 h | ✅ |
| — | Buffer | — | 2.0 h | |
| O | Optional OP-1…OP-5 (see PRD) | 9 | — | ❌ |

Critical path: 1 → 2 → 3 → 4 → 5 → 7 → 8 → 9. Phase 6 can run in parallel with 7.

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

### 3 — Renderer & NOVA
Build: `renderer.render(storyboard, facts, aspect, out)` (drawtext/xfade/anullsrc/libx264), placeholder
substitution, `ffprobe` wrapper, cancellable subprocess.
Acceptance: produces playable 1080x1920 H.264 MP4, 15–30 s, < 10 MB, in < 60 s.
Tests: render a 3-scene fixture, ffprobe asserts codec/res/duration/audio; text escaping (`:`, `'`, `%`);
cancel kills process.

### 4 — SENTINEL & reputation
Build: checks F1–F4, M1–M3; `verifications` rows; `reputation.apply` with evidence guard; auto-suspend.
Acceptance: correct video PASS; video with wrong discount FAIL with expected/found evidence.
Tests: each check positive/negative; apply() without evidence raises; recompute == cache; suspension at < 20.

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
1. Hour 14 checkpoint: if no verified MP4 via API, freeze features and finish Phases 3–5 only.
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
| "Three independent agents" while sharing one process and one model | Judges question independence | Separate keys, owners, scopes and ledgers; bus-only interaction; deterministic verifier; OP-3 adds processes |
| Verifying text *inside* the MP4 without OCR (tesseract absent) | SENTINEL checks the render manifest, not the pixels | Disclose this. M1 hash ties the manifest to the file, M3 checks frames are not blank. OP-4 adds OCR if approved |
| FFmpeg drawtext escaping (`%`, `:`, `'`) | Broken renders | `escape_drawtext()` with unit tests; `textfile=` option |
| Remotion requested "where justified" | Needs a headless Chromium download and adds complexity | Deferred (OP-2) |
| Disk: WSL reports ~946 GB free, but the host has ~50 GB | Disk fills | MP4s are small (< 10 MB); `data/` is gitignored; cleanup script |
| PEP 668 blocks system pip | Install fails | `.venv` is mandatory |
| Empty dirs are not tracked by Git; the repo has no commits or remote | Scaffold is lost | Add files in Phase 1; the user decides on the first commit and remote |
| S3 needs NOVA unavailable so that QUICKCUT is chosen honestly | It could look staged | The report states that the scenario sets `available=false`; `--cumulative` mode shows the reputation-based exclusion |
| Scope: 9 phases in 24 h | Incomplete demo | Hour-14 checkpoint and the ordered fallback list above |
