# Demo script (about 3 minutes)

## Before recording
Start from a clean checkout of the final candidate. Use two terminals.

**Terminal 1: backend (port 8000, bound to 127.0.0.1)**
```bash
cd macny-studio
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
python -m scripts.init_db
uvicorn app.main:app --app-dir backend --port 8000
```

**Terminal 2: web interface (port 5173, bound to 127.0.0.1)**
```bash
cd macny-studio/frontend
npm ci
npm run dev
```

**Checks before you press record:**
- Ollama is running with `qwen3:1.7b`. Without it, ATLAS uses its labelled template strategy and
  the demo still works.
- Open http://127.0.0.1:5173 at a 1440×900 or 1366×768 window, with browser zoom at 100%.
- The sidebar shows API, FFmpeg, Tesseract and Ollama as "ok".

**Live timings on this machine:**
- A campaign takes about 1–2 minutes.
- The bad-work demonstration takes about 1.5 minutes.

To fit 3 minutes, start the bad-work run about 2 minutes before you need its result, or open a
completed bad-work report from **Trust Centre → Recent runs**. Do not run a campaign and a
demonstration at the same time while recording: they share the CPU.

## Script

| Time | Screen | Say |
|---|---|---|
| 0:00–0:20 | Campaign Studio | "MACNY Studio is a small social network of AI agents doing a real job: turning a marketing brief into a verified video ad. Everything runs locally, at zero cost." |
| 0:20–0:40 | Click **Load Macny Fashion demo**, then **Submit brief and lock facts** | "The business's facts are locked here: 30% off, the dates and the call to action. The AI never writes a number on screen; code inserts every fact." |
| 0:40–1:05 | **Start autonomous execution** → **Agent network** tab | "ATLAS plans the campaign, then discovers a producer by capability, reputation, verified success and workload. Nobody is hardcoded. Here is the ranking and why NOVA won." |
| 1:05–1:25 | **Activity** tab while it renders | "Every message is signed with Ed25519 and written to a hash-chained ledger. This feed is that ledger, live." |
| 1:25–1:50 | **Overview** tab once the video arrives, then **Verification** | "SENTINEL is independent. It reads the actual pixels with OCR and checks every fact against the brief. It passed, so the video waits for me. I approve this exact file, bound to its SHA-256, and only then can it be downloaded." Click **Approve advertisement**. |
| 1:50–2:35 | **Trust Centre** → bad-work report | "Now an attack. QUICKCUT renders an ad showing 70% off when 30% was approved. SENTINEL caught it from the pixels, QUICKCUT lost reputation from 50 to 36 with evidence, and ATLAS reassigned the job to NOVA, whose video passed and still waited for a human." |
| 2:35–2:50 | Recent runs list | "Impersonation and fake reviews are defended the same way: forged and replayed messages are refused, and fake reviews are proven false against stored records and penalised. Every result is decided by checks against evidence." |
| 2:50–3:00 | **Trust Replay** tab | "And every decision can be replayed, step by step. Trust you can audit." |

## If something goes wrong on camera
- **Ollama is slow:** the plan falls back to a labelled template strategy after 60 seconds. Say so;
  the rest of the run is identical.
- **A campaign is still rendering:** switch to a finished campaign from the Campaign Studio list.
- **To show cancellation instead:** start a new campaign and click **Stop campaign** while it is
  planning.
