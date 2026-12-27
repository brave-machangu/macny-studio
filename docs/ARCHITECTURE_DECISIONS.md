# Architecture Decision Records

Concise ADRs for MACNY Studio. **Status** is one of *Implemented*, *Partially implemented*,
*Proposed*, *Deferred* or *Superseded*. "Evidence" cites only things measured or tested in this
repository; where none exists yet, it says so. Measurements come from one developer laptop
(i7-1185G7, 8 logical CPUs, 15 GB RAM under WSL2, no usable GPU encoder) and are indicative,
not guarantees. See `PERFORMANCE_REPORT.md` for the numbers and their sample sizes.

Quality attributes referenced: latency, availability, consistency, reliability,
maintainability, simplicity, cost, security, scalability, observability.

---

## ADR-001 Modular monolith instead of microservices — *Implemented*
- **Context:** Three cooperating agents plus test agents, API, renderer and ledger, built by
  one developer in ~17 hours for a hackathon demo on one laptop.
- **Requirements/constraints:** zero spend, no Docker dependency, fast iteration, explainable
  in an interview, agents must still be *logically* independent.
- **Alternatives:** one service per agent (HTTP/gRPC); serverless functions; monolith.
- **Selected:** one FastAPI process; packages per concern (`core/`, `agents/`, `producers/`,
  `production/`, `render/`); agents interact only through the signed bus (ADR-006).
- **Benefits:** one deploy unit, one transaction scope, trivial local debugging, low latency
  (in-process calls), nothing to provision (cost, simplicity).
- **Trade-offs:** no OS-level isolation between agents; a crash takes down every agent; scaling
  is vertical only; a shared Python interpreter means a CPU-heavy step can delay the API.
- **Failure modes:** process crash interrupts renders; a bug in one module can affect others.
- **Mitigations:** heavy work runs in FFmpeg/Tesseract *subprocesses* (own process group);
  startup reconciliation (`production/recovery.py`); module boundaries enforced by tests (no
  agent names partners: `test_atlas_and_discovery_code_do_not_name_partners`).
- **Evidence:** whole suite runs in one process; restart recovery test
  `test_restart_reconciles_interrupted_jobs_and_orphan_files`.
- **Revisit when:** agents must be operated by different organisations, or render load needs
  more than one machine. The bus envelope is already transport-neutral, so it can move to HTTP.

## ADR-002 SQLite instead of PostgreSQL — *Implemented*
- **Context:** Single-user local demo; data volume of hundreds of rows per campaign.
- **Requirements:** zero setup, transactional integrity, foreign keys, partial unique indexes
  (replay protection), gitignored file.
- **Alternatives:** PostgreSQL (local or managed); JSON files.
- **Selected:** SQLite in WAL mode via SQLAlchemy 2, `foreign_keys=ON`.
- **Benefits:** no server, ACID, zero cost; the SQLAlchemy layer keeps a Postgres migration open.
- **Trade-offs:** one writer at a time; database-level locking; requires a single worker process
  (documented in `SYSTEM_ARCHITECTURE.md`); no row-level locking (`SELECT … FOR UPDATE`).
- **Failure modes:** `database is locked` under concurrent writers; file corruption on disk
  failure; unsupported multi-worker deployment.
- **Mitigations:** single uvicorn worker; short transactions; compare-and-set status updates
  (`transition_if`); WAL; the DB is disposable demo data, rebuilt by `init_db`.
- **Evidence:** message bus verify+store latency measured (see report); duplicate-nonce race
  blocked by a partial unique index (`test_bus.py`).
- **Revisit when:** more than one API worker, multiple concurrent operators, or remote
  hosting is needed. Then move to PostgreSQL with the same models.

## ADR-003 Local Ollama instead of cloud inference — *Implemented*
- **Context:** Creative strategy needs an LLM; budget is zero; no secrets may be committed.
- **Requirements:** no paid API, no outbound network except `localhost:11434`, structured JSON.
- **Alternatives:** hosted LLM APIs; a larger local model; no LLM.
- **Selected:** `qwen3:1.7b` via Ollama, `think:false`, JSON-schema `format`, temperature 0.2–0.3.
- **Benefits:** zero marginal cost, no API keys, data stays on the machine, works offline.
- **Trade-offs:** small model gives weaker creative output; cold load costs seconds; CPU/GPU
  contention with rendering on one laptop; 4096-token context forces small prompts.
- **Failure modes:** Ollama down, slow, or returns schema-valid but unsuitable content.
- **Mitigations:** schema is built per campaign (only valid enums); policy validator; ≤ 2
  attempts (ADR-008); labelled template fallback; the LLM never decides facts (ADR-009).
- **Evidence:** benchmark: 9.6 s cold, median 3.6 s warm LLM inference (n = 5, 0 fallbacks);
  Phase 2 measured 12.1 s cold / 2.3 s warm; Phase 3 demo plans 2.2–5.0 s, all `strategy_source: llm`. Fallback path tested offline (every test runs without Ollama).
- **Revisit when:** creative quality is a judged weakness and an approved budget exists. The
  client interface is provider-agnostic.

## ADR-004 One shared model instead of a model per agent — *Implemented*
- **Context:** Only ATLAS uses an LLM today; producers and SENTINEL are deterministic.
- **Requirements:** fit in 15 GB RAM alongside FFmpeg; no extra model downloads.
- **Alternatives:** a separate model per agent; a separate Ollama instance per agent.
- **Selected:** one model, called by ATLAS only; per-call audit records the agent and purpose.
- **Benefits:** one model in memory (cost, latency after warm-up), simple operations.
- **Trade-offs:** "independent" agents share an inference dependency. A model weakness is
  shared, so we cannot claim LLM-level independence.
- **Failure modes:** a model outage affects every LLM-using agent at once.
- **Mitigations:** the verifier's decisions are deterministic code (ADR-005), so a shared model
  cannot collude with itself to approve work; the outage path is the labelled fallback.
- **Evidence:** `llm_calls` audit rows per agent/purpose; SENTINEL makes no LLM calls.
- **Revisit when:** a second agent genuinely needs generative reasoning *and* independence of
  judgement matters for that decision.

## ADR-005 Deterministic verification instead of LLM verification — *Implemented*
- **Context:** SENTINEL must decide pass/fail on facts (price, discount, dates). That decision
  drives reputation.
- **Requirements:** reproducible, explainable, not fooled by persuasive text, evidence stored.
- **Alternatives:** LLM-as-judge; a vision-language model; human-only review.
- **Selected:** code checks the technical properties (codec, size, duration, fps, faststart)
  and compares OCR readings against the locked facts. Low OCR confidence goes to human review.
- **Benefits:** same input gives the same verdict; immune to prompt injection inside the video
  text; cheap; easy to unit-test.
- **Trade-offs:** cannot judge aesthetics or brand fit; depends on OCR quality; rules must be
  maintained by hand.
- **Failure modes:** OCR misreads (e.g. "8" as "6") cause false fails; unreadable designs pass
  technical checks but fail fact checks.
- **Mitigations:** multiple OCR variants and region crops; a `needs_review` state rather than an
  automatic fail at low confidence; producers designed for legibility (ADR-013 evidence).
- **Evidence:** technical gate implemented (`_validate_output` in `production/pipeline.py`); OCR
  recovered 24/24 required phrases on the demo renders, and wrong prices are not "found"
  (`test_ocr_smoke.py`). Phase 4: verdict rules are pure functions
  (`verification/factcheck.py::decide`, unit-tested) applied to real OCR; real renders give PASS
  for the correct video and FAIL for 70%, $45, missing price, a conflicting 70% badge, a
  truncated and a corrupt file (`tests/test_verification_e2e.py`). A real false positive ("0%"
  read from a large "30%") was found and fixed with partial-read detection.
- **Revisit when:** judges value creative assessment. An LLM could add *advisory* notes but
  never the pass/fail decision.

## ADR-006 Authenticated message bus instead of direct calls — *Implemented*
- **Context:** The problem statement requires agents that discover and trust each other, plus
  an impersonation scenario.
- **Requirements:** sender authenticity, integrity, replay protection, permission per message
  type, full audit.
- **Alternatives:** direct Python calls between agents; unsigned queue; mTLS between services.
- **Selected:** Ed25519-signed `Envelope`s verified against registry public keys. Each one
  passes a 7-step check (hash, sender, signature, freshness, duplicate, recipient, scope) and
  is stored either way.
- **Benefits:** impersonation and replay are rejected with evidence (security, observability).
  Every hand-off (offer, accept, submit) is attributable.
- **Trade-offs:** signing and verification cost per message; more code than a function call;
  keys on local disk.
- **Failure modes:** key file theft allows impersonation; clock skew greater than 300 s rejects
  valid messages.
- **Mitigations:** key files are 0600 in a 0700 directory and never returned by the API. Skew is
  configurable. The `key_mismatch` startup check stops the app instead of silently creating a
  new identity.
- **Evidence:** `test_bus.py` (forgery, replay, tamper, scope); offer/accept/submit in
  `test_signed_handshake_and_submission_are_on_the_bus`; sign 0.4 ms, verify + store 5.4 ms
  median (n = 199).
- **Revisit when:** agents run in separate processes or hosts. Then add a network transport and
  keep the same envelope.

## ADR-007 Dynamic discovery instead of static routing — *Implemented*
- **Context:** Requirement R2: agents must find partners by capability, not by hardcoded name.
- **Alternatives:** a fixed pipeline (ATLAS → NOVA → SENTINEL); random choice; LLM choice.
- **Selected:** deterministic filter-then-score (fit 0.35, reputation 0.25, Beta-prior success
  0.30, workload 0.10). The tie-break is total ordering. Every candidate and rejection reason
  is persisted.
- **Benefits:** a different style or format selects a different producer, so the selection is
  auditable and explainable. Availability rerouting comes for free.
- **Trade-offs:** more code and a ledger entry per selection; weights are judgement calls; a new
  agent with no history gets a neutral 0.5 success prior.
- **Failure modes:** no eligible agent; the chosen agent becomes unavailable after planning.
- **Mitigations:** `planning_failed` with the reasons; the producer re-checks availability on
  the offer and sends a signed `task.decline`, so the campaign moves to `render_failed`
  (retryable, re-plan allowed).
- **Evidence:** `test_discovery.py`; `test_producer_is_the_one_discovery_selected`; demo picked
  NOVA, LUMEN and ORBIT from style alone; `test_unavailable_producer_declines_over_the_bus`.
- **Revisit when:** there are hundreds of agents (index capabilities) or weights need learning.

## ADR-008 Bounded retries instead of immediate fallback (or unbounded retry) — *Implemented*
- **Context:** A small LLM sometimes returns invalid output; renders can fail.
- **Selected:** LLM: at most 2 attempts with a short corrective note. A connection error is not
  retried, and a timeout counts as an attempt; after that, a *labelled* template fallback.
  Renders: no automatic retry. The failure is recorded and an operator retry is allowed
  (`render_failed → rendering`). Every subprocess has a timeout.
- **Alternatives:** fall back immediately (loses LLM value); retry until success (unbounded
  latency); silent fallback (dishonest).
- **Benefits:** worst-case latency is bounded (2 × timeout); output provenance is always
  explicit.
- **Trade-offs:** the second attempt adds latency; a fallback plan is less creative.
- **Failure modes:** Ollama hangs and the user waits up to 2 × 60 s; a deterministic FFmpeg
  failure would repeat on retry.
- **Mitigations:** cancellation via `asyncio.Event`; a real-socket timeout test; failure
  messages stored on the job.
- **Evidence:** `test_llm_client.py` (silent TCP server timeout, retry with feedback);
  `test_render_failure_is_recorded_and_recoverable`.
- **Revisit when:** failure rates in the benchmark rise above a few percent.

## ADR-009 Immutable business facts instead of editable state — *Implemented*
- **Context:** Advertising wrong prices or dates is the worst failure for a business.
- **Selected:** facts are locked at submission (a DB `before_flush` guard and `facts_sha256`).
  Changes create a new version. Video text comes from placeholders resolved by code.
  Producers re-validate the plan's templates and hash before rendering.
- **Alternatives:** editable campaign rows; trusting the LLM to copy numbers.
- **Benefits:** strong consistency between brief, plan, video and manifest; easy audit.
- **Trade-offs:** fixing a typo requires a new version; more tables and checks.
- **Failure modes:** a tampered plan document; a rendering bug that changes text.
- **Mitigations:** `validated_scenes` refuses foreign templates or hashes; a numbers-only-from-
  facts test per studio; OCR checks the pixels.
- **Evidence:** `test_campaigns.py` (lock and versioning); `test_tampered_plans_are_refused`;
  `test_rendered_numbers_come_only_from_locked_facts`; OCR 24/24.
- **Revisit when:** never for facts. Copy editing of non-fact text could become editable.

## ADR-010 Hash-linked ledger instead of an ordinary event log — *Implemented*
- **Context:** Trust Replay and reputation must be explainable and tamper-evident.
- **Selected:** each event stores `prev_hash` and its own `hash`; `/api/events/verify` recomputes
  the chain and returns `head_hash`.
- **Alternatives:** plain append-only table; external transparency log; blockchain.
- **Benefits:** editing or deleting a middle event is detected; cheap (one SHA-256 per event).
- **Trade-offs:** *tamper-evident, not tamper-proof*. Someone with DB write access can rewrite
  the whole chain or truncate the tail. Appends are serialised.
- **Mitigations:** expose `head_hash` for an external anchor; the limitation is documented and
  tested.
- **Evidence:** `test_eventlog.py` including `test_full_rewrite_is_only_detected_against_an_external_anchor`.
- **Revisit when:** multi-party trust is required. Then anchor the head hash externally.

## ADR-011 FFmpeg templates instead of generative video APIs — *Implemented*
- **Context:** Must deliver a real MP4 with exact prices, no spend, no copyrighted assets.
- **Selected:** studios compile a storyboard into an FFmpeg filter graph (drawtext from
  controlled text files, gradients, xfade, libx264).
- **Alternatives:** text-to-video APIs; local diffusion video models; HTML/CSS screen capture.
- **Benefits:** deterministic and exact text (critical for facts), runs on CPU, zero cost,
  verifiable by OCR, 4–16 s per 15 s video at 720p (≈ 0.4 GB peak).
- **Trade-offs:** motion-graphics look rather than live footage; templates must be hand-built;
  no photography unless the business supplies licensed images.
- **Failure modes:** filter-graph injection through text; missing fonts or glyphs.
- **Mitigations:** text only via `textfile=` plus `expansion=none`; a path allowlist regex;
  glyph checks; static fonts only (variable fonts render one instance only, which we found
  during Phase 3).
- **Evidence:** `test_render_core.py` escaping tests; real-render tests; demo MP4s.
- **Revisit when:** businesses supply product photos (LUMEN already supports approved images)
  or a budget allows licensed stock.

## ADR-012 Serial rendering (concurrency 1) instead of concurrent renders — *Implemented*
- **Context:** One laptop CPU shared with the API, Ollama and OCR.
- **Selected:** `RenderManager` with `asyncio.Semaphore(1)` (configurable to 2) and one active
  job per campaign (duplicate request → 409).
- **Alternatives:** unbounded concurrency; a job queue service (Celery/Redis).
- **Benefits:** predictable latency per render, bounded memory, no extra infrastructure.
- **Trade-offs:** throughput is one video at a time; a second campaign waits in `queued`.
- **Failure modes:** a long render blocks the queue; a lost process on restart.
- **Mitigations:** per-render timeout; cancel kills the FFmpeg process group; startup recovery
  marks interrupted jobs `failed`.
- **Evidence:** `test_duplicate_render_is_refused_while_one_is_running`; one 720p encode peaks
  at 0.36–0.40 GB and keeps 4 threads busy (1080p: 0.66–0.72 GB); see the report.
- **Revisit when:** sustained queue wait exceeds render time. Raise the semaphore to 2 after
  measuring, then consider a worker process.

## ADR-013 OCR verification instead of manifest-only validation — *Implemented*
- **Context:** The producer's manifest says what it *intended* to render; a bad producer can lie.
- **Selected:** SENTINEL reads the real pixels. Phase 3 sampled the manifest's stable windows;
  Phase 4 computes positions **independently** from the approved plan and the probed duration
  (2 per scene + coverage every 1 s: 20 frames for 15 s), runs Tesseract with 4 whole-frame
  variants plus region crops on stable frames and 2 variants on coverage frames, and also fully
  decodes the file. The manifest only says *where to look*; a wrong box can cause a miss
  (→ review), never a pass.
- **Alternatives:** trust the manifest; hash-only checks; vision LLM.
- **Benefits:** detects a wrong discount even if the manifest claims the right one.
- **Trade-offs:** 13–17 s of OCR per 15 s video on this CPU (median 13.2 s, n = 6); OCR errors; design constraints
  on producers (legible type, numerals).
- **Failure modes:** misreads (serif numerals, struck-through prices, text on saturated colour).
- **Mitigations (found by measurement, not assumed):** NOVA numerals in a sans face; thinner
  translucent strike-through; ORBIT drops the strike line; region crops; 1× and ½× variants for
  very large glyphs.
- **Evidence:** first full run recovered 21/24 phrases (including misreads "O%" and "6-10"). After
  the fixes, 24/24 with a minimum confidence of 81.6 (`data/ocr_smoke.json`, `test_ocr_smoke.py`).
- **Revisit when:** OCR time dominates the latency budget. Sample fewer variants once
  per-producer reliability is known.

## ADR-014 Server-Sent Events instead of WebSockets — *Implemented* (Phase 5)
- **Context:** The UI needs a live feed of ledger events; clients only receive.
- **Selected:** SSE per campaign (`/api/campaigns/{id}/events/stream`), id = ledger `seq`,
  `Last-Event-ID`/`?after=` resume, DB polling every 250 ms (no in-memory broker), 15 s heartbeat
  comments. Commands stay ordinary POSTs.
- **Alternatives:** WebSockets; polling `/api/events?after=`.
- **Benefits:** plain HTTP, automatic reconnect, resume by sequence number, no extra library.
- **Trade-offs:** one-way only; browsers limit connections per origin over HTTP/1.1.
- **Failure modes:** dropped connections lose events; many observers multiply DB polls.
- **Mitigations:** resume from the last sequence (ids are permanent ledger numbers); `/timeline`
  returns the same objects for history; polling cost is one indexed query per observer.
- **Evidence:** `tests/test_orchestration.py` (ordering, two observers identical, Last-Event-ID
  and `?after` give exactly the missed ids, heartbeats); live demo: observer disconnected after
  20 events, reconnected with `Last-Event-ID: 286`, received the remaining 37, ids contiguous.
- **Revisit when:** the UI needs to send interactive commands over the same channel.

## ADR-015 Strict verification instead of maximum availability — *Implemented*
- **Context:** A faster "ship anyway" path would raise availability but risks publishing wrong
  prices.
- **Selected:** nothing is released until SENTINEL issues a verdict. Rendering ends in
  `pending_verification`. Previews carry `X-Verification-Status` and an UNVERIFIED notice and
  are re-hashed before serving. Low OCR confidence goes to a human, not an automatic pass.
- **Alternatives:** auto-approve on render success; approve on manifest only.
- **Benefits:** correctness and trust over throughput; reputation is earned only with evidence.
- **Trade-offs:** lower availability of finished videos; a verifier outage blocks delivery;
  more human review.
- **Failure modes:** SENTINEL unavailable; OCR false negatives cause excess reviews.
- **Mitigations:** the human review queue (Phase 4/5); discovery can select another eligible
  verifier; explicit states make the backlog visible.
- **Evidence:** `test_render_produces_persisted_pending_artifact`,
  `test_preview_is_marked_unverified_and_integrity_checked`; Phase 4: release only after PASS
  (or acknowledged NEEDS_REVIEW) + human approval + unchanged hash
  (`test_correct_campaign_is_verified_approved_and_released`, `test_tampered_and_changed_artifacts`);
  a FAIL can never be approved.
- **Revisit when:** never for releasing unverified work. Review thresholds can be tuned.

---

## ADR-016 Per-run sandbox for adversarial scenarios instead of the shared database — *Implemented* (Phase 6)
- **Context.** In the Phase 5 live demo, QUICKCUT was already below the discovery threshold in
  the real database, so the bad-work scenario could not run again. Running attacks against
  real data would also pollute real reputations.
- **Selected.** Every scenario run gets `data/scenarios/<run_id>/` with its own SQLite database,
  keys and artifacts, and a freshly seeded registry. The *real* app (`create_app` and its
  lifespan) starts there and is driven in-process through its HTTP API. The primary database is
  only opened read-only, for a before/after fingerprint.
- **Alternatives.**
  - Reset the main database: destroys history.
  - Tag rows with a run id in the main database: every query would need a filter, and one
    missed filter leaks scenario scores into real discovery.
  - Lower thresholds for demos: weakens the rules being demonstrated.
- **Benefits.** Runs are repeatable with identical starting state; production code paths and
  thresholds are unchanged; there is no contamination; the sandbox database is a complete
  audit artifact.
- **Trade-offs.**
  - Each run re-registers 10 agents (key generation takes milliseconds) and keeps about 3 MB of
    media.
  - A scenario's render can overlap one normal render, so at most 2 encodes run at once.
  - Only one scenario runs at a time.
- **Failure modes.** A copied settings object kept the primary database path. `model_copy`
  copies cached properties; this was found in the first test run, when the fingerprint check
  reported `unchanged=False`.
- **Mitigations.** Settings are rebuilt by validation, and `assert_isolated` refuses to start
  unless the database, keys and data all resolve inside the run directory. A test covers this.
- **Revisit when** scenarios need to interact with real long-lived agents (a staging copy).

## Reliability and consistency: how the system behaves

| Situation | Behaviour (implemented unless marked) |
|---|---|
| Duplicate submissions | Envelope id and nonce are unique (partial unique indexes), so replays are rejected and stored. A second render request while a job is active returns 409 `render_in_progress`. Cancelling twice returns 409. |
| Concurrent requests | One uvicorn worker. Background workers change status with compare-and-set (`UPDATE … WHERE status = expected`), so an operator's cancel can't be overwritten. This bug was found in a live test and fixed: `rollback()` with no open transaction did not refresh a cached row. |
| Interrupted rendering | Cancel kills the FFmpeg process group (SIGTERM, then SIGKILL after 3 s), removes temp files, discards any moved output, records `render.cancelled`, and releases nothing. |
| Agent unavailability | Discovery skips unavailable agents. A producer that became unavailable after planning sends a signed `task.decline`; the campaign moves to `render_failed` and can be re-planned. |
| Database write failures | Each stage commits in short transactions. On an exception: rollback, remove produced files, job `failed` with the error, campaign `render_failed`. A crash between file move and commit leaves an orphan file, which is quarantined at the next start. |
| Service restarts | `recover_interrupted()` at startup: queued/running jobs become `failed` ("interrupted"), campaigns become `render_failed`, temp dirs are removed, orphan files are quarantined, all audited. Jobs are not resumed automatically. |
| Partial task completion | An artifact row exists only for a fully validated, hashed and submitted file. A completed artifact is never deleted by a later cancel. |
| Reputation reward | *Phase 4 (planned):* reward only from a stored SENTINEL verdict (`evidence_ref`), with a unique (task, rule) key so the same completed task cannot be rewarded twice. |

## Cost

| Item | Amount |
|---|---|
| Additional infrastructure spend | **$0**: no cloud, no hosting, no paid services |
| API charges | **$0**: local Ollama only; no outbound network calls |
| Software licences | $0 (FFmpeg, Tesseract, Ollama, Python libs: open source) |
| Local compute | Existing laptop: i7-1185G7, 15 GB RAM in WSL2. Rendering is CPU-only (NVENC/QSV/VAAPI unavailable) |
| Storage | ≈ 0.45–0.85 MB per 15 s 720p MP4 plus a ~15 KB manifest; the qwen3:1.7b model is ~1.4 GB already installed |
| **Zero software spend ≠ zero operating cost** | Electricity, laptop wear and developer time are real costs; they are not itemised here |
| Possible future costs | A hosted VM for a public demo (CPU rendering), PostgreSQL, licensed fonts, stock imagery or music, a larger model or GPU |

## Five trade-offs to explain in an interview
1. **Monolith with a signed bus.** One process keeps it simple and cheap. Agents still
   can't impersonate each other, because every hand-off is a signed, permission-checked message.
   The bus is the seam where we would split into services later.
2. **The LLM proposes, code decides.** The model picks an angle, a hook and a scene order from a
   menu built from the facts. It never writes a price. That costs some creativity and buys
   correctness, the one thing a business cannot accept getting wrong.
3. **Strict verification over availability.** A video can be perfect and still wait for
   SENTINEL. Shipping an unverified ad is the failure we refuse, so we accept slower
   delivery and a human-review queue.
4. **OCR on pixels, not trust in the manifest.** The manifest says where to look; OCR reads what
   is actually there. Measuring OCR forced real design changes: sans numerals, no strike line on
   colour, region crops.
5. **SQLite with one worker and serial rendering.** Zero setup and correct transactions, at the
   cost of horizontal scale. Compare-and-set status updates and startup recovery make the single
   worker safe. Postgres plus a worker pool is the documented next step, not a rewrite.
