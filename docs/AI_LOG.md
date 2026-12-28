# AI Development Log

Honest record of how AI tools were used. Append one entry per significant AI-assisted change.
Format: date · tool/model · what was asked · what was produced · what humans verified/changed.

---

## 2026-12-27 · Claude Code (Claude Opus 5.5) · Phase 0 planning
- **Asked:** inspect repo/environment and write planning documents; no implementation.
- **Inspection (commands actually run):** repo has no commits, no remote, only empty dirs
  (`assets backend docs frontend renderer tests`). Verified Python 3.12.3, Node 24.14.1, npm 11.11.0,
  FFmpeg/ffprobe 6.1.1 (libx264, aac, drawtext, xfade present), DejaVu fonts installed, Ollama 0.40.26
  with `qwen3:1.7b` (Q4_K_M, 4096 ctx, fully in VRAM when loaded). `tesseract` not installed.
  No Python web packages installed system-wide (venv required).
- **LLM probe:** one `/api/chat` call with `think:false` + JSON schema extracting bakery brief fields
  returned valid JSON in 8.0 s (includes model load). Output was correct for that example.
- **Produced:** AGENTS.md, CLAUDE.md, README.md, .gitignore, docs/* (10 files).
- **Human verification:** pending review by the team.

## 2026-12-27 · Claude Code (Claude Opus 5.5) · Phase 1 implementation
- **Asked:** Phase 1 (foundation, registry, identity, permissions, bus, ledger, API, tests) and the
  approved architecture adjustments (OCR, honest hash-chain limits, logical isolation, 720x1280,
  17 h budget).
- **Decisions made:**
  - Ed25519 via `cryptography` (no custom crypto). Private keys are PEM files under `data/.keys/`
    (dir 0700, files 0600, created with `O_EXCL` so they are never overwritten). The DB stores only
    public keys; response schemas list public fields only.
  - Inter-agent messages are signed envelopes. The bus verifies against the *registry* key, never a
    key carried in the message. Rejected envelopes are stored as well, so an attack leaves evidence.
  - Replay protection works at two levels: an application check, and partial unique indexes on
    `nonce` / `envelope_id` for accepted rows (catches races).
  - Look-alike handles are blocked by normalising them (case, separators, confusables such as
    0→o, 1→l). I first planned "edit distance ≤ 1", but that would have blocked SHILL-1 vs SHILL-2,
    so I replaced it with normalised equality.
  - Timestamps are stored as ISO strings so event hashes are byte-stable after a DB round trip.
  - Agent IDs are random UUIDs. The API also accepts the handle (`/api/agents/nova`).
- **Mistakes and corrections:**
  - A test asserted that no key file existed for the refused handle `nova`. It failed because key
    filenames are lower-cased, so `nova.pem` is NOVA's own key. The security behaviour was
    correct: registration was refused before any key was written. The test now checks that no key
    was created and NOVA's key is unchanged.
  - `pkill -f` during a manual smoke test matched its own shell (harmless, exit 144).
  - The first ruff run found 5 long lines; fixed.
- **Not done / blocked:** tesseract could not be installed because `sudo` needs a password in this
  session. The command is listed in the README.
- **Verification:** `pytest` → 67 passed; `ruff check` and `ruff format --check` clean; the endpoints
  were exercised against a live uvicorn and the real `data/macny.db`.

## 2026-12-27 · Claude Code (Claude Opus 5.5) · Phase 2 implementation
- **Asked:** campaigns with locked facts, Decimal money, Ollama integration, ATLAS planning, LUMEN
  and ORBIT producers, the discovery engine, Phase 1 debt (profile sync, committed refusals) and the API.
- **Decisions:**
  - Campaigns are locked the moment they are submitted (`POST /api/campaigns`). Edits go through
    `POST /versions`. A SQLAlchemy `before_flush` guard blocks fact changes on locked rows from
    *any* code path, and `facts_sha256` is rechecked before planning.
  - Money is `Decimal` with ROUND_HALF_UP to cents. A supplied sale price must equal the computed one.
  - Facts reach copy only through placeholders. ATLAS's output schema is built per campaign
    (hooks and beats whose placeholders exist for this brief), so the model can't pick an option
    that needs an absent fact. Required beats (offer ⇒ dates, priced offer ⇒ price) are policy-checked.
  - A CTA that names a weekday must fall within the campaign dates ("Shop this Friday" is valid for
    8–10 Jan 2027, a Fri–Sun).
  - Discovery weights were changed from the suggested 40/30/20/10 to 35/25/30/10 after a worked
    example showed that verified failures could not outweigh self-declared specialty (rationale in
    AGENT_PROTOCOL §4). The success rate uses a Beta(1,1) prior, so new agents get a neutral 0.5,
    not 0.
  - Test agents are excluded from normal discovery (`synthetic_test_agent_excluded`). Scenario
    mode opts in.
  - Specialties are stored as capability strings (`specialty.<style>`), so the agents table needed
    no schema migration. The new tables are created by `create_all`.
  - Profile sync is explicit (`scripts.sync_registry`). Startup only warns about drift. Refusals
    roll back pending work, then commit a refusal event.
- **Mistakes and corrections:**
  - A version-validation error surfaced as a 500 (pydantic `ValidationError` raised in the
    service). It is now mapped to a 422.
  - My first timeout test only exercised `asyncio.wait_for`, not our client. I replaced it with a
    real silent TCP server, so the configured timeout is what fires.
  - A plan test failed because "Free" appeared in `fallback_reason`, which correctly records why
    the output was rejected. The test now checks the strategy and scenes only.
  - The "no hardcoded partners" test caught a docstring that mentioned the verifier's handle. I
    reworded it.
  - In real runs, `creative_angle` was cut off mid-sentence by the schema's `maxLength`. I added word
    limits to the prompt, and later runs produced complete sentences.
  - My first attempt to stop the server killed the wrong PID (a wrapper shell), so I killed the
    real uvicorn PID.
- **Real inference observed (qwen3:1.7b, T500):** 12.07 s cold, then 2.3–5.0 s (12065, 2403, 2323, 4978, 3753, 2326 ms). 6 of 6 runs
  produced a valid strategy without fallback. One run needed the second attempt: the model omitted
  the required `price` beat, the policy check rejected it, and the retry was valid.
- **Verification:** `pytest` → 183 passed; `pytest -m llm` → 1 passed; ruff clean. The real DB was
  migrated with `scripts.sync_registry`: NOVA kept the same id, key fingerprint and reputation.
  The live `/health` showed `tesseract: true`.

## Phase 3: video engine, producer agents, artifacts (2026-12-27, Claude Code, Opus 5.5)
- **What was built (AI-assisted, reviewed by running it):**
  - FFmpeg render engine (`backend/app/render/`).
  - NOVA, LUMEN and ORBIT studios.
  - Signed offer/accept/submit pipeline, artifacts with SHA-256 and manifest, render manager.
  - Cancellation, startup recovery, production API.
  - Tesseract OCR sampling, isolated benchmark.
  - ADRs and performance report.
- **Decisions:**
  - The engine lives in `backend/app/render/` rather than a top-level `renderer/`, so the
    backend imports it without path tricks.
  - Text is drawn only from controlled text files (`textfile=`, `expansion=none`). Studio line
    templates may contain only placeholders plus an approved literal list, enforced by an AST test.
  - LUMEN has no approved product image (the catalogue is empty), so it renders a typography
    product card. This is labelled FALLBACK in the decisions, ledger and manifest, with the exact
    asset needed. No photographic product was generated or implied.
  - Artifacts always start as `pending_verification`; nothing in Phase 3 can mark one verified.
- **Mistakes found by measurement and fixed:**
  - Ubuntu font files on this system are symlinks to one *variable* font, so `drawtext` rendered
    only the Regular instance and all weights measured identical. Fixed by using static fonts only.
  - My first path allowlist regex permitted `[ ] ,`, which are special in filter graphs. Fixed
    and tested.
  - `drawbox` treats `w=0` as full width, so grow animations flashed a full-width bar on frame
    one. Fixed with `max(1, …)`.
  - The first OCR run recovered 21/24 facts. NOVA's serif "30%" read as "O%" and "8–10" as
    "6-10". A strike-through made "$50" read as "$56". Text in a button and a small line tight
    under big type were skipped. Fixes:
    - Sans numerals in NOVA.
    - A thinner, translucent strike; no strike on ORBIT's coloured scene.
    - More space below big type, and a dark CTA button (white on orange was 3.68:1).
    - Extra OCR variants (1×, ½×) and region crops.

    The result was 24/24 with a minimum confidence of 81.6. All three are design changes
    made because of measured results, not tuning to pass a test.
  - A live cancellation test showed a race. The worker's `rollback()` was a no-op because no
    transaction was open, so a cached row still said `rendering` and overwrote the operator's
    `cancelled` with `render_failed`. Fixed with compare-and-set status updates and
    `expire_all()`; tests cover it.
  - The ffprobe wrapper assumed every input has a duration (PNG frames don't). Fixed.
  - Restarting the server with `pkill -f` matched my own shell twice (exit 144). I moved
    server control into a script.
- **Hardware:** `h264_nvenc` ("No capable devices found"), `h264_qsv` (MFX session -9) and
  `h264_vaapi` (device creation -22) all fail on this laptop, so rendering uses libx264 on the CPU.
- **The benchmark found its own bug:** the 720p peak-RSS field (≈ 47 MB) was invalid because a
  later `ffmpeg -version` call overwrote the wrapper's log. A direct re-measurement gave
  359–402 MB. The wrapper now records encodes only, and the report states this.
  The first benchmark run also crashed in its last section and lost everything, so results
  are now saved after each section.
- **Verification:** `pytest` → 242 passed, 0 skipped (183 before Phase 3, so 59 new; includes
  real FFmpeg and Tesseract tests). `pytest -m llm` → 1 passed. Ruff clean. Benchmark and OCR:
  `PERFORMANCE_REPORT.md`. Test doubles: none for FFmpeg or Tesseract. The only LLM
  stand-in in Phase 3 tests is the real offline fallback path (Ollama unreachable), which is
  labelled `template_fallback`.

## 2026-12-27 — Phase 4: independent verification and evidence-backed reputation (Claude Code)
- **Built with AI assistance:**
  - SENTINEL (`agents/sentinel.py`): fail-closed authorisation, integrity/identity/technical
    checks, independent plan-based sampling, OCR fact logic, signed `verdict.issue`.
  - Fact logic as pure functions (`verification/factcheck.py`, `sampling.py`, `policy.py`).
  - Reputation ledger (`core/reputation.py`).
  - Coordinator with one automatic reassignment (`production/verification.py`,
    `Atlas.reassign`).
  - Approval/release/reputation API, the QUICKCUT synthetic fault studio, and recovery for
    interrupted verifications.
- **Found by real runs, not assumed:**
  - **False positive on a correct video.** NOVA's correct video was FAILed because Tesseract
    read the 220 px "30%" as "0%" (confidence 93, 3 frames); the reassignment then penalised
    an innocent producer. Fixed with partial-read detection: a fragment of an approved value
    never confirms a contradiction. The real OCR words are a regression test.
  - **ffprobe accepts a truncated faststart MP4** (moov at the front) as a valid 15 s video.
    Frame extraction then failed, and the campaign was left waiting as an "infrastructure"
    error. SENTINEL now fully decodes the video, and an undecodable file is a FAIL
    attributable to the producer.
  - **QUICKCUT `short_duration` couldn't be rendered.** Shrinking scenes was rejected by the
    engine's own timeline guard (good). The fault is now a truncated export (stream copy to
    80 %).
  - **Ledger replay order.** `reputation.ledger()` ordered by (created_at, random id), which
    could replay same-timestamp rows out of order. It now orders by `event_seq`.
  - **SAVEPOINT design flaw.** The first `apply()` used `begin_nested()`. With pysqlite's
    legacy transactions, an outermost SAVEPOINT/RELEASE behaves like BEGIN/COMMIT, so it
    could commit the caller's work early. It now uses lock-first plus `INSERT … ON CONFLICT
    DO NOTHING`.
  - **The manual `/verify` endpoint was sync,** so it had no event loop to schedule the job.
    The e2e test caught it; it is now async.
- **Verification:** `pytest` → 279 passed, 1 deselected (the `llm` test), 0 skipped (242 before Phase 4); `pytest -m llm` → 1 passed; ruff clean.
- **Honest limits:**
  - POLICY_VIOLATION (lying manifest) is covered by unit tests of the verdict rules, not by a
    real QUICKCUT fault.
  - Sampling inspects 20 of 450 frames.
  - The deltas are judgement calls, not fitted to data.
  - Review rules (fake reviews) remain Phase 6.
- **Test doubles:**
  - `tests/test_factcheck.py` feeds constructed OCR readings to pure functions (labelled).
  - `tests/test_reputation.py` and the benchmark create labelled fixture verification rows.
  - All verdicts in `tests/test_verification_e2e.py` come from real FFmpeg renders and real
    Tesseract.

## Phase 5 — observable orchestration and live human control (2026-12-27, Claude Opus 5.5)
- **Added** `production/orchestrator.py` (execution coroutine that reuses Phase 2–4 services),
  `api/orchestration.py` (run, status, timeline, SSE stream, approve, reject, probation,
  idempotent cancel), the `campaign_executions` table, the event `data` column (hashed only
  when present, so old chains still verify), states `discovering`/`reassigning`/`released`,
  a loopback-only middleware, and startup recovery for interrupted executions.
- **Corrected** our own docs: asymmetric deltas do not prevent reputation farming by themselves
  (3 × +5 > 14). Added human-granted probation (no points) instead of changing scoring rules.
- **Found while testing:**
  - The cancel response time was lost when the worker finished before the cancel handler
    recorded it. The handler now records it on an already-cancelled execution.
  - The live bad-work run on the real database failed planning: QUICKCUT (36) is below the
    discovery minimum after the Phase 4 demo. That is correct behaviour, so the reassignment
    demo was run on a fresh scratch database.
- **Measured.** The wall clock and the monotonic clock disagreed by 30 s during one live
  verification. We recorded this and did not adjust it.
- **Test double:** `SlowLLM` in `tests/test_orchestration.py` is labelled. It only delays and
  delegates to the real offline client, so cancellation during planning is deterministic.

## Phase 6 — reproducible trust and safety demonstrations (2026-12-27, Claude Opus 5.5)
- **Added:**
  - security incidents with proven-only attribution
  - review validation that separates suspicious flags from proven misconduct
  - rules `IMPERSONATION −20` and `FAKE_REVIEW −10`, both charged to the actor and needing a
    persisted incident or review row
  - a bus ingress endpoint and the review, feedback and incident APIs
  - a per-run sandbox scenario framework with JSON and Markdown reports
  - the scenario API, the `scripts.run_scenario` CLI, and the Phase 5 execution-stage fix
- **Dropped** the planned `REVIEW_RECEIVED` reward. Reviews never add points.
- **Changed two Phase 4 tests** that encoded "no rule uses review evidence". The new invariant:
  no rule backed by a review is positive.
- **Found while testing:**
  - **Isolation bug.** `Settings.model_copy` kept the primary database path in a cached
    property, so the first sandbox wrote into the main database of a *scratch* directory (the
    real `data/macny.db` was never involved). The report's own fingerprint check flagged
    `unchanged=False`. Fixed by rebuilding the settings plus an `assert_isolated` guard, with
    a test.
  - **Review bug.** The human's correctly refused early feedback blocked the valid later
    feedback as a "duplicate". The report showed `fail` (15/16). Now only accepted reviews or
    reviews with proven misconduct count as duplicates.
- **Test double:** `tests/test_trust_rules.py` replaces only the task lookup (labelled). The
  scenario tests use real renders and OCR.

## Phase 3B (partial) — supplied visual assets (2026-12-27, Claude Opus 5.5)
- Verified the 4 supplied files against `SHA256SUMS`, copied them into `assets/` without
  overwriting, merged `catalog.macny.json` by id (no id/path conflicts), all recorded as
  AI-generated. Licence/source summaries in render decisions omit personal names.
- Catalogue schema v2 validator; NOVA hero opening + dark-only logo; LUMEN three-view gallery.
- **Found by visual inspection, not by tests or SENTINEL:** `lumen_gallery` drew its opaque
  card over the photo, so every LUMEN video showed an empty frame while still passing OCR.
  Fixed with `Scene.underlay_boxes`; added a real-render pixel test. Also iterated NOVA's
  scrim twice after looking at frames (hard bands, then a washed-out dress, then a hook that
  entered the bottom safe zone).
- SENTINEL on live renders: NOVA 9/9 (both templates), LUMEN 8/8, ORBIT 8/8, no contradictions.


## Incident register (release-candidate audit, 2026-12-27, Claude Opus 5.5)
A cross-phase index of real development incidents. Each row points to the phase entry above or
to stored evidence. Nothing here is reconstructed from memory: an incident with no record says so.

| # | Incident | Actual problem | Engineering response | Validation evidence | Remaining limitation |
|---|---|---|---|---|---|
| 1 | Qwen expanded "30% off dresses" to "30% OFF ALL DRESSES" | **User-supplied historical evidence** from the initial local Ollama testing (details below); not observed or re-run by Claude Code. The model added "ALL", widening the offer's scope without authorisation | Architecture, not a filter: the model never writes on-screen text. Facts are locked; copy comes only from code-owned placeholder templates (details below) | Exact output through today's guard: rejected (`numeric_value`, `currency_or_percent`, `date_reference`); on-screen text sources listed below; AST test on producer literals | The deny-list alone would **not** catch a number-free paraphrase ("All dresses, made for Harare" → no violation, tested 2026-12-27). Safe today only because free-text fields never reach the video; SENTINEL's OCR checks facts, not scope words |
| 2 | Qwen omitted the required price scene | Phase 2 live run: the model's plan had no `price` beat although the offer was priced | Required-beat policy check (offer ⇒ dates, priced offer ⇒ price) rejects the output; one retry, then the labelled template fallback | Phase 2 entry: retry was valid, 6/6 runs produced a valid strategy; `tests/test_atlas.py::test_missing_required_beat_is_rejected` | Only known beat rules are enforced; a second failure gives template copy (labelled, not hidden) |
| 3 | OCR read "30%" as "0%" / "O%" | Phase 3: NOVA serif numerals read as "O%". Phase 4: the 220 px "30%" read as "0%" (conf 93, 3 frames), so a **correct** video was FAILed and an innocent producer penalised | Sans numerals for facts; partial-read rule: a fragment of an approved value never confirms a contradiction | `tests/test_factcheck.py::test_partial_read_of_large_digit_is_not_a_contradiction` (real OCR words). Live, 2026-12-27: NOVA evening recorded `partial_reads: 0% of 30%` (conf 90.5) and still passed 9/9 | A genuinely wrong value that is a fragment of the approved one (e.g. a real "0%") is not auto-FAILed: the missing fact sends it to NEEDS_REVIEW (a human) instead |
| 4 | OCR misread the original price | Phase 3: the strike-through made "Was $50" read as "$56" | Thinner, translucent strike; no strike on ORBIT's coloured scene; extra OCR variants and crops | Phase 3 OCR run went from 21/24 to 24/24 (min conf 81.6); `tests/test_ocr_smoke.py` | Struck-through numerals remain the weakest OCR case (ADR "failure modes") |
| 5 | Cancellation stale-state race | Phase 3: the worker's `rollback()` was a no-op, a cached row still said `rendering`, and it overwrote the operator's `cancelled` with `render_failed` | Compare-and-set status updates (`transition_if`) plus `expire_all()` | `tests/test_production_api.py::test_cancel_stops_render_and_releases_nothing`, `::test_invalid_state_transitions_are_rejected`; `tests/test_verification_e2e.py::test_cancellation_during_verification_has_no_effect` | Single worker process; correctness across several workers is not claimed |
| 6 | Truncated MP4 passed metadata inspection | Phase 4: ffprobe accepted a truncated faststart MP4 as a valid 15 s video; the campaign then stalled as an "infrastructure" error | SENTINEL fully decodes every video; an undecodable file is FAIL `poor_quality`, attributable to the producer | `tests/test_verification_e2e.py` QUICKCUT `short_duration` (truncated export) and `corrupt_output` → FAIL | Full decode costs time (part of the 11–19 s verify stage) |
| 7 | Benchmark memory measurement was wrong | Phase 3: 720p peak RSS reported ≈ 47 MB because a later `ffmpeg -version` overwrote the wrapper's log | Wrapper records encodes only; direct re-measurement | 359–402 MB measured; `PERFORMANCE_REPORT.md` states the method | Measures the FFmpeg process only, not Python or Tesseract |
| 8 | Scenario isolation wrote to a scratch main DB | Phase 6: `model_copy` kept cached DB/key paths, so the first sandbox wrote into the main DB of a scratch data dir; the read-only fingerprint caught it (`unchanged=False`). The real `data/macny.db` was never involved | Settings rebuilt from fields, `assert_isolated` guard refuses any sandbox path that resolves to primary data | `tests/test_scenarios.py::test_sandbox_settings_cannot_point_at_primary_data`, `::test_three_scenarios_pass_in_isolation_and_leave_primary_data_untouched`; live runs report `unchanged=True` | The fingerprint detects writes, it cannot block them; a normal campaign running at the same time also changes it (see JUDGE_QUICKSTART) |
| 9 | LUMEN showed an empty product frame while OCR passed | Phase 3B: the opaque card was drawn over the photo (images render below boxes). Latent since Phase 3 because no image existed; SENTINEL reads text, so 8/8 facts passed | `Scene.underlay_boxes` draws the card under the photo | Found by looking at frames; `tests/test_assets_v2.py::test_lumen_photo_is_actually_visible_in_rendered_frames` (real render, pixel spread) | SENTINEL still cannot judge non-text visual quality; the pixel test covers LUMEN only |
| 10 | AI-generated fashion assets | Phase 3B: 4 supplied images (light logo, hero, flat lay, detail) | Catalogue v2 validation (SHA-256, real size, magic bytes, licence/source, no text, model release), recorded `ai_generated`, merged unchanged from the delivered catalogue | `sha256sum -c` 4/4; catalogue entries identical to the delivered file; SENTINEL NOVA 9/9 (both templates), LUMEN 8/8, ORBIT 8/8 | Licence "owned" and the creator text are the supplier's statements, not verified here; files carry no C2PA provenance; `catalog.json` contains a personal name (flagged for review before publication) |

### Incident 1 in detail: scope expansion ("ALL DRESSES")
- **Evidence (user-supplied, 2026-12-27):** recovered by the team from a ChatGPT conversation
  documenting the initial local Ollama testing, before this repository's structured pipeline.
  Prompt: *"Create a 15-second advertisement for a fictional Harare boutique called Macny
  Fashion offering 30% off dresses this Friday."* Qwen output: *"30% OFF ALL DRESSES THIS
  FRIDAY!"* The brief said "dresses"; "ALL" is an unauthorised promotional condition. No raw
  model log of that run is stored here.
- **Why it cannot reach a MACNY Studio video:**
  1. *Locked facts.* Discount, product, prices, dates and CTA are structured brief fields,
     locked at submission (`facts_sha256`, `before_flush` guard). The model never receives a
     free-form "write the ad" task.
  2. *Controlled templates.* Every on-screen line is a code-owned template in
     `core/storyline.py` (`HOOKS`, `BEATS`), e.g. `"{{discount}} off {{product}}"` renders
     "30% off Summer dresses". The model only *picks* hook, beats and tone from a
     per-campaign enum schema; code fills the placeholders.
  3. *Free text stays off screen.* The two free-text fields (`creative_angle`,
     `audience_insight`) are stored in the plan for audit and are read by no producer
     (checked with grep, 2026-12-27). They are still screened by `core/claims.py`.
  4. *Business text is guarded too.* The CTA is written by the business and checked with
     `check_approved_text` (scope expansion, numbers, weekdays outside the campaign dates).
  5. *Producer literals.* An AST test allows only placeholders plus an approved literal list
     in studio templates.
- **Limitation, stated plainly:** the `scope_expansion` deny-list covers "everything",
  "storewide", "all items/products/stock/ranges/collections", "entire" and similar, but not
  "all dresses" or "every dress". If a future change ever put model free text on screen,
  this incident could recur. Keep free text off screen, or switch that guard to an allowlist.


## Phase 7 — judge-facing web interface (2026-12-28, Claude Opus 5.5)
- **What was built:** `frontend/` (React 19, strict TypeScript, Vite, Tailwind, React Flow,
  Lucide): Campaign Studio, the live campaign workspace, AI Workforce, Trust Centre and Trust
  Replay, all on the existing API through a localhost Vite proxy. No backend logic changed;
  `tests/test_frontend_contract.py` pins the UI demo brief to `DEMO_BRIEF`.
- **Decisions:**
  - SSE read with `fetch()` and a small parser, not `EventSource`: the backend emits about 40
    *named* event types, which `EventSource` only delivers if each is subscribed by name.
  - Backfill from `/timeline`, then stream `after=<last id>`, deduplicated by sequence id. A
    refresh rebuilds the whole history, and a reconnect never duplicates events.
  - Node states, progress and replay values come only from recorded events. Rendering has no
    progress percentage, and the UI says so instead of estimating one.
  - Discovery events carry agent IDs, not handles, in `evidence_refs`. Handles are resolved
    through the registry rather than parsed from explanation text.
  - The Phase 5/6 endpoints return plain dicts in OpenAPI, so the TypeScript types mirror
    captured responses. Those captures are kept, sanitized, in `docs/api/examples/`.
- **Errors caught:**
  - An outcome-based "significant event" filter was wrong, because outcomes are heterogeneous.
    It was replaced by an explicit list of event types.
  - Elapsed time froze at "now" after completion. It now ends at the last recorded event.
  - The real-browser run found that `/api/scenarios` returns `active_run` as a run-ID string,
    not an object. The Trust Centre banner crashed while a scenario was running. Fixed, and the
    type was corrected.
  - The price placeholders "50/30/35" could be mistaken for entered values. They now read "e.g.".
  - Vitest 5 needs Node ≥ 22.12, so the documented minimum is 22.12, not 20.19.
- **Verification:** a headless Chromium run (Playwright, installed only in a scratch directory,
  not a project dependency) drove the judge flows against the live backend. Results are in
  `docs/PHASE_7_WALKTHROUGH.md` §8.

## Phase 7 follow-up — independent frontend review (2026-12-28, Claude Opus 5.5)
- **What happened:** a separate reviewer subagent inspected the rendered UI read-only at five
  viewports and scored it **46/100**: honest but generic, with the video and verdict buried. I
  fixed the P0 and high-impact P1 findings. The reviewer re-inspected and scored it **72/100**,
  and also found new problems my changes had caused.
- **What I got wrong:**
  - The network scaled to about half size, so its text was unreadable.
  - It showed "Working" on a cancelled campaign and drew edges before the events existed.
  - The stepper was blank for rejected and cancelled campaigns.
  - Grids overflowed on phones.
  - My first fixes introduced a page jump mid-run and a player taller than a laptop screen.
  - A final check found React Flow nodes vanishing after status refreshes: rebuilt nodes lost
    their measurements because there was no `onNodesChange`. Fixed with `useNodesState`.
- **What the browser regression caught:** after the layout change, the stop confirmation
  disappeared once Stop was no longer offered. Fixed.
- **Honesty constraint kept:** the bad-work outcome panel only re-presents recorded fields
  (penalty explanations verbatim, producer selections from discovery events, ledger before
  and after). The UI computes no new values.
- Details are in `docs/FRONTEND_INDEPENDENT_REVIEW.md`.

## Phase 7 follow-up: typography and workspace correction (2026-12-28, Claude Opus 5.5)
- **What happened:** a product review measured the live site and found the text far too small.
  The main heading was 20px, section headings 14px, about 480 text elements were 12px or smaller,
  and the campaign page was about 4,300px tall. I had kept the Tailwind defaults from the first pass.
- **What changed:**
  - Semantic rem type tokens, with every tiny text class re-mapped and then reviewed by purpose.
  - Buttons and inputs 44–48px.
  - A tabbed campaign workspace: Overview shows the video beside the decision panel. The page is
    now about 1,300–1,400px tall.
  - A top-down agent network that renders at zoom 1, with a list layout on phones.
  - Product copy; "Stop campaign" shown only during active stages.
  - Evidence tiles on the scenario report.
- **What the independent reviewer found:** 78/100. Its two high-priority findings were the
  stepper wrapping (which pushed the player below the fold) and the long bad-work report. I fixed
  both and it re-checked them.
- **Debugging note:** the dev server kept serving stale CSS after the new `@theme` tokens were
  added, so the first screenshots showed no change. Restarting Vite with `--force` fixed it. Screenshots are
  checked against computed styles for this reason.
- **Honesty constraint kept:** the 30%/70% tiles are parsed from SENTINEL's recorded explanation
  and shown only when that text exists. No value is computed or assumed by the UI.
- Details are in `docs/FRONTEND_TYPOGRAPHY_CORRECTION.md`.

## Final release verification (2026-12-28, Claude Opus 5.5)
- **Fresh clone of the release candidate:**
  - Clean install; 316 offline tests and 1 real-Ollama test passed.
  - 21/21 browser checks passed, including a real campaign and all three scenarios
    ("Defence succeeded": 16/16, 16/16, 14/14).
- **Mistake caught:** the clone exposed one of my mistakes. The root `data/` ignore rule (meant for
  runtime data) had silently excluded `frontend/src/data/demoBrief.json`, so a fresh clone could
  not build. My earlier "clean working tree" checks only looked at tracked files. Fixed by
  re-including `frontend/src/data/`; runtime data stays ignored.
- **Submission drafts:** written from the final-candidate results only. See
  `docs/FINAL_RELEASE_REPORT.md`.
