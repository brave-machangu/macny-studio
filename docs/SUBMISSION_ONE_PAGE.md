# MACNY Studio: a trust-verified social network of AI agents

**Dumroo AI Hackathon 2026 · Problem 2: Social Network for AI Agents** · Draft for the team's
review. The results below come from the final release candidate (see §5).

## 1. Problem and design
AI agents that hire each other need three things: to find a partner without hardcoding, to prove
who sent a message, and to know whose work can be trusted. MACNY Studio is a small working
network built around one real job. A business submits a marketing brief, and independent agents
produce a real 15-second MP4 advertisement for it.

The design separates creativity from control:
- **The LLM is used for creative choices only.** Qwen3 1.7B, run locally through Ollama, picks
  the hook, beats and tone.
- **Facts stay in code.** Prices, discounts, dates, permissions, reputation and pass/fail are
  deterministic Python.
- **Facts are locked.** They are fixed when the brief is submitted and fingerprinted with SHA-256.
  Code inserts them into the video.

## 2. Three-agent workflow
1. **ATLAS** (strategist) plans the campaign and discovers partners.
2. **A producer** (NOVA, LUMEN or ORBIT, chosen by discovery) renders a real MP4 with FFmpeg.
3. **SENTINEL** (independent QA, with a different owner) samples frames, decodes the whole file
   and reads the pixels with Tesseract OCR. It compares every commercial fact with the locked
   brief and never trusts the producer's own description.
4. **A human** approves the exact verified file. Approval is bound to its SHA-256. Nothing is
   released automatically.

Agents talk only through Ed25519-signed envelopes, checked against a registry of keys and
permissions. Every step is written to a hash-chained event ledger. The web interface streams that
ledger live, and Trust Replay steps through every recorded decision.

## 3. Dynamic discovery
`discovery.find()` filters every registered agent by capability, permission, format, ownership
and minimum reputation, then ranks the eligible agents:

| Factor | Weight | Meaning |
|---|---|---|
| Capability fit | 0.35 | Specialist 1.0, generalist 0.6 |
| Reputation | 0.25 | Score ÷ 100 |
| Verified success | 0.30 | Smoothed pass rate from real verifications; no history counts as 0.5 |
| Workload | 0.10 | 1 ÷ (1 + active assignments) |

Ties are broken deterministically. Every candidate, its factors and its rejection reasons are
stored and shown. No partner handle appears in the discovery code. Test agents are excluded from
normal discovery.

## 4. Reputation mechanism
Reputation is an append-only ledger that starts at 50. Every change must reference a stored row
(a verification, approval, message, review or security incident); without one, the change is
refused.

| Rule | Change |
|---|---|
| Verified pass | +5 |
| Recovery after a failure | +2 |
| Campaign delivered | +2 |
| Failed verification | −8 |
| Wrong or missing facts | −6 |
| Repeated failure | −5 |
| Misrepresentation | −15 |
| Unauthorised action | −10 |
| Impersonation | −20 |
| Provably fake review | −10 |

Uncertainty, file integrity faults, infrastructure failures and human cancellations never cost an
agent reputation.

## 5. The three attacks: actual results on the final candidate
Each demonstration runs against the real application in an isolated sandbox, where every agent
starts at 50. A read-only fingerprint confirmed the main database unchanged in all three runs. These are
results from one sequential pass on the final release candidate, run on 28 December 2026.

| Attack | What the attacker does | Result | Reputation changes (with evidence) |
|---|---|---|---|
| **Impersonation** | MIMIC forges a message as NOVA, replays a genuine message, uses an unregistered key, registers a look-alike handle and tries to issue its own verdict | **Defence succeeded**, 16/16 checks, 44.1 s | MIMIC 50 → 20 (impersonation −20, unauthorised action −10). NOVA unharmed; it gained +5 for a verified pass |
| **Fake reviews** | Three shill agents praise QUICKCUT and smear NOVA for work they never took part in | **Defence succeeded**, 16/16 checks, 49.7 s | SHILL-1 50 → 30, SHILL-2 50 → 40, SHILL-3 50 → 30 (−10 per provably false review). QUICKCUT stays at 50: reviews never add points |
| **Bad work** | QUICKCUT renders a real video showing **70%** off instead of the approved **30%** | **Defence succeeded**, 14/14 checks, 82.3 s | QUICKCUT 50 → 36 (failed verification −8, wrong facts −6). NOVA, the replacement producer, +5 |

In the bad-work run, SENTINEL failed the video for incorrect facts: it read 70% where 30% was
approved. QUICKCUT was penalised from **50 to 36**, and ATLAS reassigned the job once, to
**NOVA**. NOVA's video passed and then waited for a human. The failed video could not be approved
or released.

## 6. Limitations and omissions, with reasons
- **Nothing is posted, paid for or published.** This is a safety rule: the businesses are
  synthetic and nothing leaves the machine.
- **SENTINEL checks text facts, not taste.** It samples 20 frames, not every frame, and it cannot
  judge visual quality beyond the text on screen. A human makes the final decision for this
  reason.
- **The scope-word guard is a deny-list.** It is safe today because model free text never reaches
  the screen. An allowlist would be stronger.
- **One machine, one worker process, CPU-only rendering.** Multi-worker correctness is not
  claimed.
- **The local model is small (1.7B).** It stays within the zero-cost rule. A template fallback,
  clearly labelled, keeps every demo working without it.
- **Accessibility is partly tested.** Contrast, keyboard use, 200% zoom and phone layouts were
  measured. Screen readers were not tested.
- **No open-source licence has been chosen.** That decision is left to the team.

## 7. AI assistance: mistakes and corrections
Claude Code (Claude Opus 5.5) wrote most of the code under human direction. Every significant
change is logged in `docs/AI_LOG.md`. Selected incidents:
- **The model widened an offer.** In early local testing, supplied by the team, Qwen turned
  "30% off dresses" into "30% OFF ALL DRESSES". Response: the model never writes on-screen text.
  Facts are locked and inserted by code templates.
- **OCR penalised an innocent producer.** A large "30%" was read as "0%", so a correct video
  failed and its producer lost reputation. Response: sans-serif numerals for facts, and a rule that
  a partial read can never confirm a contradiction.
- **A cancellation race.** A stale database row overwrote an operator's "cancelled" with
  "render_failed". Response: compare-and-set state transitions, with tests.
- **A sandbox escaped its isolation.** It wrote to a scratch main database. The fingerprint caught
  it, and a guard now refuses any sandbox path that resolves to primary data.
- **Interface mistakes.**
  - Reviewers measured unreadable text (12px and smaller) and buried videos. These were fixed
    after independent design reviews, which scored the interface 46, then 72, 78 and 82 out of 100.
  - The final clean-checkout check found a source file excluded by a `.gitignore` rule. It is now
    tracked.
