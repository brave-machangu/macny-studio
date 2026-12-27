# Judge quickstart

The three mandatory trust and safety demonstrations, reproducible on one machine. Everything is
local and synthetic: no paid services, no external targets, nothing published.

## 1. Environment
- Linux or WSL2 Ubuntu, Python 3.12, 4+ cores, about 2 GB free RAM.
- `ffmpeg` and `ffprobe` (tested with 6.1), and `tesseract` 5.x with English data.
- Optional: [Ollama](https://ollama.com) on `localhost:11434` with `qwen3:1.7b`. Without it,
  ATLAS uses its labelled template fallback and every scenario still runs and is judged the
  same way. Strategy text is the only difference.

## 2. Install
```bash
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng   # Ubuntu/WSL2 system tools
ollama pull qwen3:1.7b        # optional, about 1.4 GB (1,359,293,444 bytes measured)
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
```

## 3. Start the application (optional for the CLI, needed for the API)
```bash
uvicorn app.main:app --app-dir backend --port 8000     # binds 127.0.0.1; loopback clients only
curl -s localhost:8000/health                          # {"status":"ok", "ffmpeg":true, ...}
```

## 4. Run the scenarios
Command line (no server needed):
```bash
python -m scripts.run_scenario impersonation
python -m scripts.run_scenario fake_reviews
python -m scripts.run_scenario bad_work
python -m scripts.run_scenario all              # all three; add --repeat 2 to show repeatability
```
Each run prints `PASS|FAIL|INCONCLUSIVE`, the number of checks that passed, the duration, and
`primary unchanged=True|False`. The exit code is 0 only if everything passed.

Over the API:
```bash
curl -s -X POST localhost:8000/api/scenarios/bad_work/run            # → {"run_id": "...", ...}
curl -s localhost:8000/api/scenarios/runs/<run_id>                   # status, checks, scores
curl -s "localhost:8000/api/scenarios/runs/<run_id>/report?format=md"
curl -s "localhost:8000/api/scenarios/runs/<run_id>/events?after=0"  # Trust Replay feed
curl -s -X POST localhost:8000/api/scenarios/runs/<run_id>/cancel
```
Only one scenario runs at a time; a second request gets 409.

**Run things one after another.** For judging, run the scenarios, and any normal campaign,
sequentially, and do not start a campaign on the main app while a scenario is running.
Nothing prevents the overlap (a scenario has its own database and render worker), and an
overlap does not corrupt data, but it does three misleading things:
- The `primary_database` fingerprint compares the main database before and after the run. A
  campaign running on the main app at the same time adds events, so the report shows
  `unchanged: false` even though the sandbox wrote nothing there.
- Two FFmpeg encodes (4 threads each) and parallel OCR share one CPU, so reported durations
  grow. Verdicts don't change (frame sampling and OCR are deterministic), and timeouts
  (300 s) are far above measured stage times (10–19 s).
- Both ATLAS instances call the same local Ollama. A plan that waits past the 60 s LLM timeout
  falls back to ATLAS's labelled template strategy. The scenario still runs and is judged the
  same way, but the strategy text differs from a solo run.

## 5. Inspect the results
Every run has its own folder, `data/scenarios/<run_id>/`:
- `report.md`: readable report with participants, attempted actions, expected vs actual
  response, checks, reputation ledger rows, evidence ids, key events and limitations.
- `report.json`: the same content, plus `replay`, every stored event in order.
- `data/macny.db`: the sandbox database. Open it to audit any row the report cites.

**Isolation.** Each run starts from a fresh registry with every agent at 50, so results don't
depend on earlier runs. Your normal campaigns and scores in `data/macny.db` are never written:
the report's `primary_database` block shows a read-only fingerprint taken before and after.

## 6. Reading the reputation changes
Scores run from 0 to 100 and start at 50. Points come only from SENTINEL's verdicts on real
videos. Every change is one ledger row with its evidence id.

| Scenario | Expected outcome |
|---|---|
| Impersonation | MIMIC 50 → 30 (`IMPERSONATION −20`, proven by its own key) → 20 (`UNAUTHORIZED_ACTION −10`). NOVA 50 → 55 from its real verified work only. The replay and the unregistered-key forgery cost **nobody** anything. |
| Fake reviews | QUICKCUT stays **50** despite 4 positive reviews. NOVA stays 55 despite a 1★ smear. Shills lose 10 per proven false claim (SHILL-1 30, SHILL-2 40, SHILL-3 30). Accepted reviews have effect 0. |
| Bad work | QUICKCUT 50 → 42 → 36 (`QA_FAIL −8`, `QA_FAIL_FACTS −6`) for the 70% claim. NOVA 50 → 55 for the replacement that passed. |

A *flag* (burst, shared owner) is suspicion and never changes a score. Only *proven* acts do:
a signature from the agent's own key, or a claim that contradicts stored records.

## 7. Known limitations
- **Attribution proves key possession.** A stolen key would be attributed to its owner; there
  is no revocation yet.
- **Sampled frames.** SENTINEL checks 20 frames per 15 s video, so a claim shown for under
  about 0.5 s could be missed. The report says so.
- **Review flags are judgement calls.** The thresholds only flag, so a slow, spread-out shill
  network would go unflagged. It still cannot gain points.
- **Shared CPU.** A scenario can render at the same time as one normal campaign; run them
  sequentially for judging (§4). Scenario folders keep their MP4s (1.4–2.4 MB per run, measured).
- **Local demo only.** There is no authentication; the API refuses non-loopback clients.
