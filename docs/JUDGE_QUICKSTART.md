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

## 3. Start the application (optional for the CLI, needed for the API and the web interface)
```bash
uvicorn app.main:app --app-dir backend --port 8000     # binds 127.0.0.1; loopback clients only
curl -s localhost:8000/health                          # {"status":"ok", "ffmpeg":true, ...}
```

## 3b. Open the web interface (recommended)
Needs Node.js 22.12 or newer (tested with 24.14.1) and npm. With the backend running (§3):
```bash
cd frontend
npm install          # first time only; about 210 packages, all free
npm run dev          # then open http://127.0.0.1:5173
```
The page opens on the **Campaign Studio**. Click **Load Macny Fashion demo**, then **Submit brief
and lock facts**, review the locked facts and click **Start autonomous execution**. You land on the
live workspace. The **Overview** tab shows the video beside your decision (approve, reject or
download, plus Stop while work is running). The other tabs are **Agent network**, **Activity**,
**Verification** (SENTINEL's evidence) and **Trust Replay**. A campaign takes about 1–2 minutes on this hardware.

The **Trust Centre** runs the three demonstrations below with a **Run** button each, shows live
events and elapsed time, then the report with checks, reputation before and after, and evidence.
Only one runs at a time. **AI Workforce** lists every agent with its ledger.

The dev server binds to 127.0.0.1 and forwards `/api` to the backend, so nothing is exposed
beyond this machine.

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

## 8. Troubleshooting
| Symptom | Cause and fix |
|---|---|
| Sidebar shows **API down**, or forms say "backend is not reachable" | Start uvicorn (§3) on port 8000. The UI expects `127.0.0.1:8000`; set `MACNY_API=http://127.0.0.1:<port>` before `npm run dev` to change it. |
| **Ollama down** in the sidebar | Optional. ATLAS uses its labelled template strategy; everything else is unchanged. `ollama serve` and `ollama pull qwen3:1.7b` enable the LLM. |
| `npm run dev` says port 5173 is in use | Stop the other process, or `npx vite --port 5174`. |
| `npm test` fails at startup with an engine error | Node is older than 22.12. Upgrade Node (the app itself runs on 20.19+). |
| A scenario's **Run** button is disabled | Another demonstration is running; the banner links to it. Runs take about 30–155 s. |
| "Connection lost; reconnecting" on a campaign | The page retries with backoff and recovers missed events from the timeline; the status snapshot keeps updating meanwhile. |
| 403 from the API | The backend only accepts loopback clients. Open the UI on the same machine. |

