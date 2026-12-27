# Performance Report (Phase 3)

**Status:** measured 2026-12-27 on one development laptop. These numbers are **indicative, not
guarantees**. Most samples are small (n = 2–6), so p95 equals the maximum and is marked
unreliable where n < 20. Re-run with `python -m scripts.benchmark`.

## Method
- `scripts/benchmark.py` creates a **throwaway data directory** (`/tmp/macny-bench-*`, deleted
  afterwards) with its own SQLite database, keys and artifacts. It refuses to run against
  `data/`, so real campaign history and future reputation records are never touched.
- Durations use the monotonic clock (`time.perf_counter`, `core/timing.py`). The production
  code records stage timings in the plan (`timings_ms`) and in the manifest
  (`render.stages_ms`), so every real artifact carries its own measurements.
- Statistics: median, nearest-rank p95, max, failure rate. "Cold" means the first call after
  `keep_alive: 0` unloads the model (LLM), or the first call in a fresh process (bus, discovery).
- Raw results: `data/benchmarks/benchmark-20261227T161038Z.json` (gitignored).

**Hardware:** Intel i7-1185G7 (4 cores, 8 threads), 15.5 GB RAM visible to WSL2 (Ubuntu, kernel
6.18), NVIDIA T500 4 GB. Python 3.12.3, FFmpeg 6.1.1, Tesseract 5.3.4, Ollama with qwen3:1.7b.
**Hardware encoders (tested, all unavailable):**
- `h264_nvenc`: "No capable devices found" (the T500 has no NVENC).
- `h264_qsv`: "Error creating a MFX session: -9".
- `h264_vaapi`: "No VA display found … Device creation failed: -22".

Rendering therefore uses libx264 on the CPU (preset medium, CRF 20, 4 threads).

## Results
| Operation | n | Cold | Median | p95 | Max | Failures |
|---|---|---|---|---|---|---|
| Message sign (Ed25519 envelope) | 199 | 0.7 ms | 0.4 ms | 0.6 ms | 2.2 ms | 0 |
| Message verify + store + ledger + commit | 199 | 7.8 ms | 5.4 ms | 9.3 ms | 12.4 ms | 0 |
| Discovery (10 agents, persisted run + event) | 199 | 10.5 ms | 6.5 ms | 8.6 ms | 43.3 ms | 0 |
| LLM strategy inference (qwen3:1.7b) | 5 warm | 9.6 s | 3.6 s | 4.1 s* | 4.1 s | 0 of 6 fell back |
| Campaign planning (LLM + scenes + 2 discoveries) | 5 warm | 9.7 s | 3.7 s | 4.2 s* | 4.2 s | 0 |
| Render 720x1280, 15 s: NOVA | 2 | — | 13.2 s | — | 14.0 s | 0 |
| Render 720x1280, 15 s: LUMEN | 2 | — | 15.5 s | — | 15.5 s | 0 |
| Render 720x1280, 15 s: ORBIT | 2 | — | 6.0 s | — | 6.5 s | 0 |
| Render pipeline stages (all 6) | 6 | — | handshake 22 ms · decisions 2 ms · encode 13.2 s · ffprobe/faststart validation 79 ms | | | 0 |
| Frame extraction (6 stable frames) | 6 | — | 0.93 s | 1.25 s* | 1.25 s | 0 |
| OCR of one artifact (6 frames × 4 variants + region crops) | 6 | — | 13.2 s | 17.0 s* | 17.0 s | 0 |
| Campaign end to end (create → plan → render → awaiting verification) | 6 | — | 18.1 s | 24.0 s* | 24.0 s | 0 |
| Cancellation (POST returns after FFmpeg stopped + cleanup) | 3 | — | 0.60 s | — | 0.60 s | 0 |

\* p95 from fewer than 20 samples is effectively the maximum.

**Render-time variance is large.** A separate direct run minutes later (no API, model idle)
gave NOVA 7.2 s, LUMEN 11.4 s and ORBIT 3.7 s for the same 720p boards. The demo renders
earlier the same day took 5.8–15.9 s. Turbo, thermal state and a resident Ollama model all
affect this laptop, so treat ranges, not single numbers, as the result. LUMEN is slowest because
of its gradient plus card layers; ORBIT is fastest (solid backgrounds).

**1080x1920 (optional profile):**

| Producer | Render | Size | Peak FFmpeg RSS | OCR facts recovered |
|---|---|---|---|---|
| NOVA | 18.4 s (16.3 s re-run) | 1.32 MB | 711 MB | 8/8 |
| LUMEN | 21.1 s (21.1 s) | 1.03 MB | 721 MB | 7/8 (struck "$50" missed) |
| ORBIT | 8.6 s (7.3 s) | 0.64 MB | 664 MB | 7/8 ("Shop this Friday" missed) |

**Peak FFmpeg memory at 720p:** 359–402 MB (direct `/usr/bin/time` measurement, n = 3). The
720p RSS field in the benchmark JSON (≈ 47 MB) is **invalid**: the pipeline's later
`ffmpeg -version` call overwrote the wrapper's log. The wrapper now measures encodes only.

**OCR readability (720p, Tesseract):** 8/8 required facts in all 6 benchmark artifacts and in the
3 demo artifacts. Minimum confidence: NOVA 85.5, LUMEN 81.6, ORBIT 90.1. Wrong values (40%, $45,
$30, other dates) are not reported as found (`test_ocr_smoke.py`).

**Output size:** 0.45–0.85 MB per 15 s 720p video; about 15 KB per manifest.

## Recommended settings
- **720x1280, libx264 preset medium, CRF 20, 4 threads, concurrency 1** (current defaults).
  Renders take 4–16 s, use about 0.4 GB, and give the best OCR results.
- 1080x1920 is viable as an **optional export** (7–21 s, about 0.7 GB). It is not the default:
  OCR recovered 7/8 facts on two producers, and it doubles memory.
- Keep rendering serial. One encode already uses most of the 4 physical cores, and parallel
  renders would compete with OCR and Ollama.

## Where the time goes (one campaign ≈ 18 s median)
Planning is about 3.7 s (almost all LLM), rendering 6–16 s (almost all x264 encode).
Signing, verification, discovery and ledger writes add up to well under 100 ms. Phase 4 OCR
verification will add about 13–17 s per artifact; the obvious optimisation is fewer variants
per frame once per-producer reliability is known.

## Limitations
- One machine, one day, small n. There is no load test: the system is single-user and
  single-worker by design (ADR-001/002/012).
- The LLM cold start was measured once. The model was already on disk, so download time is
  not included.
- Wall-clock results depend on CPU turbo and thermal state under WSL2.

## Phase 4 — verification and reputation (measured 2026-12-27)
Source: `scripts/benchmark_verification.py --runs 5` → `data/benchmarks/verification-20261227T172916Z.json`
(isolated temp data dir, 720x1280 libx264 `veryfast`, Tesseract 5.3.4, monotonic clock,
same laptop as Phase 3, nothing else running). n = 5, so p95 is effectively the maximum
(`p95_reliable: false`).

| Operation | Median | p95 / max | Notes |
|---|---|---|---|
| Full campaign: plan (labelled fallback) → render → SENTINEL verdict | 22.7 s | 26.6 s | 5/5 PASS |
| SENTINEL verification, end to end (job path) | 14.0 s | 16.5 s | 20 sampled frames |
| ffprobe | 60 ms | 85 ms | |
| Full decode (`-xerror -f null`) | 575 ms | 669 ms | added this phase: catches truncated files ffprobe accepts |
| Frame extraction, 20 frames, sequential | 3.75 s | 4.01 s | Phase 3 behaviour |
| Frame extraction, 20 frames, 4 in parallel | **1.76 s** | 2.07 s | now used by SENTINEL |
| OCR, 20 frames, 4 parallel single-thread Tesseract | 12.4 s | 13.0 s | dominant cost (~88 %) |
| Fact evaluation (pure Python) | 6.7 ms | 10.9 ms | |
| Reputation `apply` + commit | 6.8 ms | 10.5 ms (max 40 ms) | n = 200 |
| Reputation recompute, 200 ledger rows | 6.5 ms | — | consistent |
| Peak RSS: Python process / largest child (FFmpeg encode) | 96 MB / 287 MB | — | `getrusage` |

Choices driven by these numbers:
- **Reliability before latency:** the full decode (≈ 0.6 s) was added even though it is pure cost
  on a good file, because it turned a stuck campaign into a correct FAIL.
- Parallel frame extraction halved that stage at no accuracy cost (same frames, same order).
- OCR is ~88 % of verification. Coverage frames use 2 variants instead of 4 and no region crops;
  stable scene frames keep the full set. Further cuts (fewer coverage frames) would trade
  coverage for speed and were **not** made.
- **No redundant OCR:** a verdict is cached per `(artifact_id, artifact_sha256, policy_hash)`; any
  change to the bytes or to a threshold/sampling setting forces a fresh inspection.
- Verification shares the single job slot with rendering (concurrency 1), so OCR never competes
  with an encode for the 4 cores.

## Phase 5 — orchestration and live events (measured 2026-12-27)
Live server (`uvicorn`, real `data/macny.db`, Ollama qwen3:1.7b warm, FFmpeg, Tesseract), single
runs — not a statistical benchmark (`data/demo/phase5-20261227T182043Z.json`,
`data/demo/phase5-badwork.json`). All durations are monotonic-clock measurements in the code.

| Measurement | Correct campaign | Bad work + reassignment (scratch DB) |
|---|---|---|
| `/run` server acknowledge | 4.4 ms (client round trip 97 ms) | 14.0 ms |
| planning total (LLM) | 18.1 s (LLM 18.0 s) | 5.8 s (LLM 5.3 s) |
| discovery (2 roles) | 43 ms | 254 ms |
| render | 15.9 s | 22.1 s + 15.9 s |
| verification | 29.3 s | 28.3 s + 17.4 s |
| reassignment decision | — | 35 ms |
| automated total | 63.4 s | 89.9 s |
| approve + release (client) | 158 ms | — |
| human waiting time (kept separate) | 161 ms (script approved immediately) | — |

| Cancel (during rendering, live) | |
|---|---|
| server `stopped_ms` (CAS + process group kill + task stopped) | 763.8 ms |
| client round trip | 770.9 ms |
| repeat cancel | 200 `already_cancelled`, 0 ms |

Observations (not investigated further, stated honestly):
- Verification on the live server (17–29 s) is slower than the isolated Phase 4 benchmark
  (14.0 s median) and Phase 5 tests (~11 s with `veryfast`); the live server also holds the
  Ollama model and an SSE observer polls the DB every 250 ms.
- For the correct campaign the **wall-clock** span of verification (job `started_at` →
  `finished_at`, 59 s) is twice the monotonic measurement (29.3 s, two independent timers
  agree). `CLOCK_BOOTTIME − CLOCK_MONOTONIC` ≈ 0, so it was not a suspend; the most likely
  cause is a WSL2 wall-clock correction. This is why durations use the monotonic clock and only
  human waiting time uses wall-clock timestamps.

## Phase 6 — scenario runs (measured 2026-12-27)
Live: `python -m scripts.run_scenario all --repeat 2`, Ollama qwen3:1.7b, default render
preset, no server running. Durations are monotonic, measured by the runner (whole run including
sandbox start-up) and by the sandbox execution (stage metrics).

| Run | Total | Planning (LLM) | Render | Verification | Reassignment decision |
|---|---|---|---|---|---|
| impersonation #1 | 35.4 s | 13.9 s (cold model) | 9.9 s | 10.8 s | – |
| impersonation #2 | 33.2 s | not extracted | | | – |
| fake_reviews #1 / #2 | 31.7 s / 31.8 s | 3.4 s (#1) | 12.1 s (#1) | 15.1 s (#1) | – |
| bad_work #1 | 72.3 s | 3.5 s | 12.9 + 17.9 s | 18.8 + 18.4 s | 17 ms |
| bad_work #2 | 57.5 s | 3.9 s | 11.9 + 11.7 s | 13.2 + 16.2 s | 12 ms |

- Sandbox start-up (schema plus 10 fresh key pairs) is part of the totals. It was not
  measured separately.
- Each sandbox takes 1.4–2.4 MB on disk.
- The two bad_work runs differ (72 vs 58 s) in render and OCR time on a shared laptop. This
  was not investigated further.
