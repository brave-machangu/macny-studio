# Finalist interview preparation

Short, honest answers. Each one points to the code or document that backs it.

## Design
**Why is it a "social network" of agents and not a pipeline?**
- Agents are registered with owners, keys, capabilities and permissions.
- They find each other through `discovery.find()` (`backend/app/core/discovery.py`) and talk only
  through signed envelopes on a message bus.
- They build a public, evidence-backed reputation.
- Replace NOVA's reputation history, and discovery picks a different producer.

**What does the LLM decide?**
- Only creative choices: the hook, beats and tone, chosen from allowlisted options built for each
  campaign.
- It never decides facts, permissions, partners, reputation or pass/fail (`AGENTS.md`, rule 1).

**How do you stop the model inventing an offer?**
- Facts are structured brief fields, locked and hashed at submission.
- On-screen text comes only from code-owned templates (`core/storyline.py`).
- The model's two free-text fields are never rendered.
- SENTINEL then checks the actual pixels.

## Trust
**How is impersonation stopped?**
- Every envelope is Ed25519-signed and checked against the registry key of the claimed sender.
- Nonces and a time window stop replays.
- Unregistered keys and look-alike handles are refused.
- The penalty goes only to the identity that provably signed (MIMIC −20, −10). Nobody is blamed
  for what cannot be attributed.

**How do fake reviews fail?**
- A review's task claims are checked against stored records.
- A claim that is provably false is penalised (−10 per review).
- Suspicious patterns are only flagged.
- Reviews never add points, so shilling cannot raise a score.

**Why not let SENTINEL use an LLM?**
- A verdict must be reproducible and explainable. OCR plus deterministic comparison gives the same
  answer every time and records the evidence.
- When the evidence is uncertain, the video goes to a human and no reputation changes.

**What if SENTINEL is wrong?**
- It happened. A large "30%" was read as "0%", and an innocent producer was penalised.
- Fixes: sans-serif numerals for facts, and a partial read can no longer confirm a contradiction.
- Uncertainty always routes to human review (incident 3 in `docs/AI_LOG.md`).

## Engineering
**What is the hardest bug you hit?**
- A cancellation race. A cached row overwrote an operator's "cancelled" with "render_failed".
- The fix: compare-and-set transitions (`transition_if`), with tests.

**How do you know the demonstrations don't touch real data?**
- Each one runs in its own sandbox directory with its own database and keys.
- A guard refuses any sandbox path that resolves to primary data.
- The report includes before and after fingerprints of the main database.
- An early bug wrote into a scratch main database. The fingerprint caught it.

**How long does it take, and on what hardware?**
- WSL2, CPU-only.
- A campaign takes about 1–2 minutes: planning a few seconds with Ollama, render about 10–27 s,
  verification about 11–24 s.
- The bad-work demonstration takes about 1.5 minutes.
- Figures are in `docs/PERFORMANCE_REPORT.md` and `docs/FINAL_RELEASE_REPORT.md`.

## AI assistance
**How much did AI write?**
- Most of the code was written by Claude Code (Claude Opus 5.5) under human direction and review.
- Every significant change is logged with its mistakes in `docs/AI_LOG.md`.

**Name a mistake the AI made.**
- The first interface used tiny type (around 480 elements at 12px or smaller) and buried the video
  below the fold.
- Independent design reviews measured it, and it was corrected.
- Separately, the final clean-clone check caught a source file that a `.gitignore` rule had
  excluded.

## Limitations to state before being asked
- SENTINEL samples 20 frames and checks text facts, not visual quality.
- One worker process; CPU-only rendering.
- The scope-word guard is a deny-list. It is safe only because model free text is never rendered.
- No screen-reader test.
- No licence has been chosen yet.
