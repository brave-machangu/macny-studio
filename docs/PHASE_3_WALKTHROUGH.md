# Phase 3 Walkthrough (for the developer)

What Phase 3 added: a real FFmpeg video engine, three producer agents with different creative
styles, verified artifacts, cancellation and an OCR smoke test. SENTINEL's verdict and
reputation are **Phase 4**. Every artifact made here stays `pending_verification`.

## New files at a glance
| File | Purpose |
|---|---|
| `backend/app/render/ir.py` | Storyboard data model: scenes, text, box and image layers, background |
| `render/fonts.py` | Static font files plus a tiny TrueType metrics reader (exact text widths) |
| `render/text.py` | Clean text (NFC, no control characters), glyph check, fit/wrap, WCAG contrast, text boxes |
| `render/timeline.py` | Scene timing with transition overlaps, stable windows, sample timestamps |
| `render/compiler.py` | Storyboard → FFmpeg filter graph script plus argv (no shell) |
| `render/ffmpeg.py` | Cancellable subprocess runner (process group kill), `ffprobe`, faststart check, frame extraction |
| `render/engine.py` | Writes the text files and filter script, runs FFmpeg, times it |
| `render/ocr.py`, `render/sampling.py` | Tesseract TSV OCR (4 frame variants plus region crops); OCR of an artifact from its manifest |
| `producers/base.py` | Shared studio helpers: plan validation, palette, readable colours, line layout |
| `producers/nova.py`, `lumen.py`, `orbit.py` | The three producer studios |
| `assets_catalog.py`, `assets/catalog.json` | Approved, licensed local product images (empty for now) |
| `production/pipeline.py` | One render job: signed offer/accept → decisions → render → validate → persist → signed submit |
| `production/manager.py` | Concurrency 1, cancellation, shutdown cleanup |
| `production/recovery.py` | Startup reconciliation after a crash or restart |
| `api/production.py` | Render, jobs, artifacts, preview, cancel endpoints |
| `core/timing.py` | Monotonic stopwatch plus median/p95 summaries |
| `scripts/render_demo.py`, `ocr_smoke.py`, `benchmark.py` | Demo renders, OCR report, isolated benchmark |

## 1. How FFmpeg generates the video
1. A studio turns the approved plan into a `Storyboard`: for each scene, a background (solid or
   slowly drifting gradient), text layers, boxes and optional images, each with an animation.
2. `compile_storyboard` writes one **filter chain per scene**. The background source is
   `color` or `gradients`. Then `drawbox` adds cards, bars and buttons, and `drawtext` draws
   each line using `textfile=…` with `expansion=none`. Alpha, x and y are expressions with a
   cubic ease, so text fades, slides or pops in and then **holds still**.
3. Scenes are joined with `xfade` (fade, slideleft, wipeup…). Every scene except the last is
   extended by the transition length T, so the overlaps cost no time and the export is exactly
   the campaign duration (15.000 s, 450 frames at 30 fps).
4. Output: libx264 High profile, `yuv420p`, CRF 20, `-movflags +faststart`, plus a silent AAC
   track for player compatibility. No hardware encoder works on this laptop (NVENC, QSV and
   VAAPI all fail), so it uses CPU only.

## 2. How the three producers differ
| | NOVA, lifestyle | LUMEN, product showcase | ORBIT, kinetic typography |
|---|---|---|---|
| Templates | `nova_evening` (elegant/confident tone) or `nova_daylight` | `lumen_gallery` (approved photo) or `lumen_type_card` (labelled fallback) | `orbit_brand_burst` (white on brand ≥ 3:1) or `orbit_mono_burst` |
| Type | Serif headlines, sans numerals, thin editorial frame, brand header | Sans, framed product card, discount badge | Huge uppercase, one word per line |
| Motion | Slow gradient drift, slide-up, fades (0.5 s) | Carousel slide-left (0.35 s), price pop | Words fly in from alternating sides, wipes (0.25 s) |
| Formats | 9:16, 16:9 | 9:16, 16:9 (card left, text right) | 9:16 only; declines 16:9 |

They share the engine but make their own choices. Each choice is a `Decision(decision,
choice, reason)` recorded in the ledger and the manifest.

## 3. How facts become visible text
- The plan holds **templates** such as `{{discount}} OFF`, never numbers. Before rendering, the
  studio re-checks the plan (`validated_scenes`):
  - The facts hash matches the locked campaign.
  - Every template is one of the approved hook, beat or CTA templates.
  - Every placeholder exists.
  - Durations sum to the campaign length.
  - The plan starts with the hook and ends with the CTA.
- Studio line templates may contain only placeholders plus a short list of literal words
  ("Now", "Was", "Valid", "by", "OFF"…). A test parses the studio source to enforce it.
- `render_placeholders` fills in canonical values from the locked facts ($35, 30%,
  8–10 January 2027). No LLM free text is ever drawn.
- Text is written to files and FFmpeg reads it with `expansion=none`, so `'`, `%`, `:`, `\`,
  `€` and `–` are drawn literally and cannot alter the filter graph.

## 4. How producer decisions are recorded
The pipeline logs `producer.decisions` with the template, palette, motion, transition and
placement, each with a reason. Fallbacks are explicit, e.g. "FALLBACK: no approved product
image…" plus the exact asset needed. The manifest repeats them in full.

## 5. Artifact integrity
After rendering:
1. `ffprobe` validates codec, pixel format, resolution, fps, duration (± 1 frame) and faststart.
2. The file is moved atomically into `data/artifacts/<campaign>/<artifact>.mp4`.
3. Its SHA-256 is computed.
4. A manifest is written next to it with scenes, timings, text, boxes, decisions, assets,
   sample timestamps, technical metadata and stage timings. Its file hash is stored too.

The producer then sends a signed `artifact.submit` to the verifier that discovery selected.
Status is **`pending_verification`**. The preview endpoint re-hashes the file before serving
it and adds `X-Verification-Status` plus an UNVERIFIED notice.

## 6. Cancellation and recovery
- `POST /cancel` commits `cancelled` first, then signals the job. FFmpeg runs in its own process
  group and gets SIGTERM, then SIGKILL after 3 s. Temp files are removed, any moved output is
  deleted, and `render.cancelled` is logged. Nothing is released. Completed artifacts are
  never deleted.
- Worker status changes use compare-and-set. The first live test found that a cancelled campaign
  was flipped to `render_failed` by a stale cached row; the fix plus a test came with it.
- On startup, interrupted jobs become `failed` and their campaigns `render_failed`, temp dirs
  are removed, and orphan files are quarantined.

## 7. OCR frame extraction
Each scene has a **stable window**: after the last entrance animation ends and before the next
transition starts, lasting at least 0.7 s. The midpoint is the sample timestamp in the manifest.
`ocr_artifact` extracts those frames and runs Tesseract on:
- gray 1×, gray 2×, inverted 2× and gray ½× (very large type is lost at 2×), and
- each text box as a crop (text inside buttons or on saturated colour is skipped by page
  segmentation).

The crop still reads real pixels, so a lying manifest can cause a miss but never a pass.
The first run recovered 21/24 facts: NOVA "30%" was read as "O%", "8–10" as "6-10", and a
struck "$50" as "$56". After the design fixes it recovered 24/24, minimum confidence 81.6.

## 8. Running it
```bash
. .venv/bin/activate
uvicorn app.main:app --app-dir backend --port 8000
python -m scripts.render_demo       # three campaigns via the API; discovery picks the producer
python -m scripts.ocr_smoke         # OCR report for those artifacts → data/ocr_smoke.json
python -m scripts.benchmark         # isolated temp data dir → data/benchmarks/*.json
pytest                              # offline suite, includes real FFmpeg and Tesseract tests
```

## 9. Interview questions
1. **"How do you guarantee the video shows the right price?"** Three layers. Facts are locked
   and hashed. The video only contains placeholder templates that code fills from those facts,
   and the producer re-validates the plan before rendering. Then OCR reads the actual frames.
   A test also checks that every number on screen comes from the facts.
2. **"How is the producer chosen, and what if it's down?"** By `discovery` scores in ATLAS's plan.
   Style alone moves the choice between NOVA, LUMEN and ORBIT. If the chosen producer becomes
   unavailable, it sends a signed `task.decline`, the campaign goes to `render_failed`, and
   re-planning picks someone else.
3. **"What stops text from breaking FFmpeg, i.e. injection?"** Text never appears in the filter
   graph. It goes into a file read with `expansion=none`. Paths must match a strict allowlist
   regex, and FFmpeg is called with an argv list, never a shell.
4. **"What happens if you cancel mid-render or the server dies?"** Cancel kills the whole FFmpeg
   process group, removes temp output and logs it, and nothing is released. A restart marks
   interrupted jobs as failed, campaigns as retryable, and quarantines orphan files.
5. **"Why not use a video-generation AI?"** It can't guarantee exact prices, costs money, and
   raises licensing questions. FFmpeg templates are deterministic, free, fast on a CPU (seconds
   per 15 s video) and verifiable by OCR. LUMEN already supports real product photos when a
   licensed image is in the catalogue.
