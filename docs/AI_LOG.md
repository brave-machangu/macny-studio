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
