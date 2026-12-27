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
