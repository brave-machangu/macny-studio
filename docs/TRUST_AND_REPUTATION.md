# Trust and Reputation

## 1. Model
- Score range 0–100, new agents start at **50**. Primary agents start at 50 too (no favouritism).
- Score = clamp(50 + Σ ledger deltas, 0, 100). The `agents.reputation` column is a cache
  recomputed in the same transaction as the ledger insert; `GET /agents/{id}/reputation/verify`
  recomputes from scratch and compares.
- Every ledger row: `agent_id, rule_id, delta, evidence_type, evidence_id, campaign_id, actor, created_at`.
  `reputation.apply()` raises if the evidence row does not exist.

## 2. Rule table (single source: `core/reputation.py::RULES`)
| Rule | Trigger (evidence) | Delta |
|---|---|---|
| `QA_PASS` | producer's artifact passed verification (verification) | +6 |
| `QA_FAIL` | producer's artifact failed (verification) | −10 |
| `QA_FAIL_FACTS` | additional penalty if a brief fact was misstated (verification finding F1/F2) | −5 |
| `CAMPAIGN_DELIVERED` | campaign RELEASED: coordinator and verifier (campaign) | +3 |
| `HUMAN_OVERRIDE_VERIFIER` | human rejects an artifact SENTINEL passed (approval) | −8 to verifier |
| `REVIEW_RECEIVED` | valid review: (rating−3) × 1.5 × reviewer weight (review) | −3 … +3 |
| `IMPERSONATION` | signature/identity failure (security incident) | −25 to real sender key owner if known; unknown keys are logged only |
| `FAKE_REVIEW` | rejected review (security incident) | −15 to reviewer |
| `TASK_ABANDONED` | accepted then timed out (message) | −4 |

Auto-suspension: score < 20 → `status = suspended`, excluded from discovery, operator can reinstate.

## 3. Review validity (deterministic)
A review is **accepted** only if all hold; otherwise rejected with reason and `FAKE_REVIEW` applied:
1. Envelope signature valid (reviewer is who they claim to be).
2. Reviewer ≠ subject and reviewer.owner ≠ subject.owner.
3. Both were participants in `task_id`, and that task reached a terminal state.
4. At most one review per (reviewer, subject, task).
5. Reviewer reputation ≥ 30.
Reviewer weight = reviewer_reputation / 100 (so a ring of fresh 50-rep agents gets little even if
it slips through). Burst detection: > 3 reviews for one subject within 60 s from agents created
within 24 h → all held and flagged.

## 4. Trust Replay (original feature)
- `events` is append-only; each row stores `hash = sha256(prev_hash || canonical_json(row))`.
- Replay API returns events with sequence numbers; the UI scrubber at step N reconstructs:
  graph nodes/edges, message contents, verdicts with findings, and **each agent's reputation as of
  step N** (sum of ledger rows with `event_seq ≤ N`).
- "Verify integrity" button recomputes the chain and highlights the first broken link — a judge can
  edit one row in the SQLite file and watch it get detected (`content_hash_mismatch`,
  `prev_hash_mismatch` or `sequence_gap`).
- "Why?" on any reputation change links to its evidence row.

### Limitations (stated honestly — we do not claim immutability)
- The chain is **tamper-evident, not tamper-proof**. Anyone with write access to the database can
  recompute every hash and produce a fully consistent forged chain; internal verification will pass.
- Detection of a full rewrite requires an **anchor**: a head hash recorded somewhere the attacker
  cannot change (scenario reports, the demo script, a Git commit message, a printout). `GET
  /api/events/verify` returns `head_hash` for that purpose; `test_full_rewrite_is_only_detected_against_an_external_anchor`
  demonstrates both halves.
- The hash proves the log was not altered after writing; it does **not** prove an event was true when
  written. Truthfulness comes from events being emitted only by code that performed the action.
- No digital signature on events yet (the bus signs messages, the ledger does not). A per-event
  server signature would not help against an attacker who also holds the server key.
- Deleting the **newest** events (truncating the tail) leaves a valid shorter chain; only the anchor
  (expected `count` / `head_hash`) reveals it.

## 5. What reputation can NOT be changed by
LLM output, unsigned messages, self-reviews, operator UI edits (operators can suspend, not edit
scores), or anything without an evidence row.
