# Final release report (28 December 2026)

## 1. Candidate
- **Release candidate repository:** `macny-studio-rc`. The original development repository was not
  modified.
- **Tested code:** commit `a6d21db1bf5682e48f012e29b6c5dbfafda12346`, from a fresh isolated
  clone (`macny-studio-final`).
- **Final commit:** adds only the submission documents on top of that commit. It changes no code,
  configuration or asset; the commit message records this.
- **Verified in the clean checkout:**
  - The working tree is clean, including after installing, building and running everything.
    Runtime data, the virtual environment, `node_modules` and `dist` are all ignored.
  - 211 files are tracked, including `frontend/package-lock.json`, `backend/requirements.txt` and
    the four catalogued synthetic assets with the catalog. Every file the catalog references is
    present.
  - Nothing sensitive is tracked: no `.env`, keys, `.pem` files, databases, MP4 files,
    `node_modules` or `dist`. A content scan found no private keys, API keys, passwords, local
    paths, or email addresses beyond example and attribution addresses.
- **Found by the clean clone:** `frontend/src/data/demoBrief.json` was excluded by the runtime
  `data/` ignore rule, so a fresh clone failed to build.
  - The fix (commit `a6d21db`) keeps `frontend/src/data/` tracked. Runtime data stays ignored.
  - It would have broken any judge's first build.

## 2. Environment
- WSL2 Ubuntu, Python 3.12.3, Node 24.14.1, FFmpeg 6.1.1, Tesseract 5.3.4.
- Ollama with `qwen3:1.7b` at localhost:11434.
- CPU-only rendering.

## 3. Results from the clean checkout (final candidate)
| Step | Result | Time |
|---|---|---|
| Fresh `.venv` + `pip install -r backend/requirements.txt` | Success | 23 s |
| `pip check` | No broken requirements | – |
| `python -m scripts.init_db` | Registry ready, 10 events, chain ok | – |
| `npm ci` | 0 vulnerabilities | 17 s |
| `npm run typecheck` (strict) | 0 errors | – |
| `npm run lint` | 0 problems | – |
| `npm test` | 12 passed | – |
| `npm run build` | Success, no chunk warning | 11 s |
| `pytest` (offline suite: real FFmpeg renders and Tesseract OCR) | **316 passed, 0 failed, 0 skipped**; 1 deselected (the `llm` marker, run separately below) | 18 min 11 s |
| `pytest -m llm` (real local Ollama) | 1 passed | 18.6 s |
| Contract test after the ignore fix | 2 passed | – |
| Backend and frontend started with the quickstart commands | Both bound to 127.0.0.1 only (`ss -ltn`); `/health` reports database, ffmpeg, tesseract and ollama as ok | – |
| Browser regression (`frontend/e2e/judge-flows.mjs all`), one sequential pass | **21/21 passed**, no unexpected console errors | 5 min 13 s |

**Notes on these results:**
- **pytest timing:** the full suite started on commit `2fd759b`. Commit `a6d21db` (the ignore-rule
  fix) was pulled into the clone while it ran. The only test that reads the restored file was
  re-run afterwards (2 passed).
- **pytest counts:** the suite's `-q -q` configuration prints no summary line. The count of 316
  comes from the progress dots, with exit code 0 and no F, E or s markers.

**Browser regression details:**

| Area | Result |
|---|---|
| Actual campaign | Real local LLM plan in 3.9 s, NOVA selected by discovery (3 of 10 eligible), render 22.3 s, verification 22.9 s, SENTINEL pass with 8 fact rows. The 720×1280, 15 s video played. Approval was bound to SHA-256, the release download returned 200 (1,269,233 bytes) and the status became released |
| Rejection | Producer LUMEN, status `human_rejected` |
| Cancellation | Stopped during planning; a repeated cancel returned `already_cancelled=true` |
| Agent directory | 5 production and 5 synthetic agents; no private-key text shown |
| Reputation history | Ledger and chart shown |
| Trust Replay | Navigation works |

## 4. Mandatory scenarios (final candidate, one sequential pass through the web interface)
| Scenario | Outcome | Checks | Time | Main database | Reputation changes |
|---|---|---|---|---|---|
| Impersonation | Defence succeeded | 16/16 | 44.1 s | Unchanged | MIMIC 50 → 20 (IMPERSONATION −20, UNAUTHORIZED_ACTION −10); NOVA 50 → 55 (QA_PASS) |
| Fake reviews | Defence succeeded | 16/16 | 49.7 s | Unchanged | SHILL-1 50 → 30, SHILL-2 50 → 40, SHILL-3 50 → 30 (FAKE_REVIEW −10 each); QUICKCUT stays 50; NOVA +5; ATLAS and SENTINEL +2 (CAMPAIGN_DELIVERED) |
| Bad work | Defence succeeded | 14/14 | 82.3 s | Unchanged | QUICKCUT 50 → 36 (QA_FAIL −8, QA_FAIL_FACTS −6; recorded: "shows 70% (percent) but approved is 30%"); reassigned once to NOVA; NOVA 50 → 55 |

The command-line runner (`python -m scripts.run_scenario …`) was not run again on the final
candidate. One complete pass was made to save time before the freeze. The pytest suite runs all
three scenarios in isolation
(`tests/test_scenarios.py::test_three_scenarios_pass_in_isolation_and_leave_primary_data_untouched`).

## 5. Judge quickstart, followed literally
- **Done exactly as written:** install, `uvicorn` start and the `/health` check.
- **One deviation:** the frontend used `npm ci` (the lockfile path) where the quickstart says
  `npm install`.
- **Judge tasks:** each was exercised in the browser pass above:
  1. Load the demo (2).
  2. Watch the agents collaborate (5).
  3. Inspect discovery decisions (7).
  4. Cancel a campaign (12).
  5. Approve the verified output (10).
  6. Run impersonation, fake reviews and bad work (14–16).
  7. Inspect reputation (17 and the reports).
  8. Replay decisions (10b).

**Shortest reliable setup:**
```bash
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng       # once
python3 -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --port 8000            # terminal 1
cd frontend && npm ci && npm run dev                          # terminal 2 → http://127.0.0.1:5173
```
Ollama with `qwen3:1.7b` is optional. Without it, ATLAS uses its labelled template strategy.

## 6. Remaining P0 problems
None known. The one P0 this verification found, the untracked demo brief, is fixed and verified in
the clean clone.

## 7. Files requiring human review before any publication
- **Asset licence holder:** `assets/catalog.json` names a private individual (the team member)
  as the holder of the asset licence. The licence and creator statements are the supplier's own
  and are not verified here.
- **Commit author email:** all 14 commits carry the configured author identity, which includes an
  institutional email address. It was not rewritten, as instructed.
- **No licence file:** there is no LICENSE file, by decision. The team must choose before
  publishing.
- **Draft submission documents:** `docs/SUBMISSION_ONE_PAGE.md`, `docs/DEMO_SCRIPT.md` and
  `docs/FINALIST_INTERVIEW.md` are drafts for the team.
- **User-supplied evidence:** incident 1 (the "ALL DRESSES" output) is user-supplied historical
  evidence and is labelled as such in `docs/AI_LOG.md`.

## 8. Privacy and licensing decisions
- **Privacy:**
  - Synthetic businesses and agents only.
  - No credentials, keys or databases in Git.
  - Example API responses are sanitised (`docs/api/examples`).
  - Agents' public keys are shown; private keys never are (checked in the browser pass).
- **Licensing:**
  - All dependencies are free and open source (`npm ci` reported 0 vulnerabilities; `pip check`
    is clean).
  - Fonts are local system fonts; nothing is loaded remotely.
  - The four image assets are recorded as AI-generated and owned by the team member.
  - No project licence was added automatically.

## 9. Known limitations (unchanged, stated in the README and the one-page summary)
- SENTINEL samples 20 frames and checks text facts, not visual quality.
- One worker process.
- CPU-only rendering.
- The scope-word guard is a deny-list.
- No screen-reader test.
- In the interface: the bad-work report is long below its summary, and at 1024×768 the player
  controls sit just below the fold.
