# Phase 4 walkthrough — independent verification and evidence-backed reputation

The first complete collaboration loop: **ATLAS plans → discovery picks a producer → the producer
renders and signs a submission → SENTINEL independently inspects the real MP4 → signed verdict
→ ATLAS applies consequences → a human approves → the exact verified bytes are released.**

## 1. Flow and where the code is
| Step | Code | Persisted evidence |
|---|---|---|
| Producer signs `artifact.submit` (sha256, manifest sha256) | `production/pipeline.py` | `messages`, `artifacts` |
| Manager queues verification for that message | `production/manager.py::create_verification_job` | `verification_jobs`, `campaign verifying` |
| SENTINEL authorises itself (fail closed) | `agents/sentinel.py::Sentinel.authorize` | `verification.refused` on failure |
| Integrity + identity + technical checks | `Sentinel.verify` | record `checks.*` |
| Independent sampling + OCR + fact logic | `verification/sampling.py`, `verification/factcheck.py` | record `sampling`, `facts` |
| Stored record + signed `verdict.issue` → ATLAS | `Sentinel._persist` | `verifications` (+ `record_sha256`), `messages` |
| Coordinator validates and applies consequences once | `production/verification.py::accept_verdict` | `reputation_events`, `events` |
| One reassignment after confirmed incorrect work | `_after_failure` → `Atlas.reassign` | new `campaign_plans` version with `reassignment` |
| Human approval / release | `api/verification.py` | `approvals` |

Rendering, verification and approval are three separate jobs/decisions; none can trigger the
next stage's *outcome*, only its *start*.

## 2. Why SENTINEL never trusts the producer
- The producer's "it rendered fine" is not a check: SENTINEL re-hashes the file and the manifest
  and compares both with the **signed** submission and the artifact row.
- Identity comes from the registry (agent id, key fingerprint), not from the manifest.
- Timing comes from the **approved plan** and the **probed** duration, not the manifest's
  `verification_samples`. The manifest's text boxes are used only as region hints for OCR; a
  wrong box can cause a miss (→ review), never a pass.
- Technical checks include a **full decode** (`ffmpeg -xerror -f null`): a truncated faststart
  MP4 still probes as a perfect 15 s h264 file (found during this phase).

## 3. Verdict rules (in order)
FAIL integrity → FAIL policy_violation → NEEDS_REVIEW infrastructure → FAIL poor_quality →
FAIL incorrect_facts → NEEDS_REVIEW uncertain → PASS. Details and thresholds:
`TRUST_AND_REPUTATION.md §2a`. All thresholds are settings (`verify_*`), hashed into the policy.

Key judgement calls:
- *Confirmed* contradiction = an unapproved %, money amount, year or day range at confidence ≥ 85
  in ≥ 2 sampled frames. One frame, or lower confidence, is "possible" → human review.
- A *critical* fact (discount, sale price, dates, business) missing from a scene where other text
  is clearly legible is a FAIL; missing from an illegible scene is review.
- **Partial reads** never count as contradictions (real case: "0%" read from a 220 px "30%").

## 4. Reputation algorithm
`new = clamp(previous + rule_delta, 0, 100)`, one row per (rule, agent, task). Rules: QA_PASS +5,
RECOVERY_BONUS +2, QA_FAIL −8, QA_FAIL_FACTS −6, REPEATED_FAILURE −5, POLICY_VIOLATION −15,
UNAUTHORIZED_ACTION −10, CAMPAIGN_DELIVERED +2 (ATLAS and SENTINEL, human-approved PASS only).
Justification and the full "never changes reputation" list: `TRUST_AND_REPUTATION.md §2`.

Differentiated outcomes:
| Situation | Verdict / state | Producer effect |
|---|---|---|
| wrong 70% discount, wrong $45 price, missing price, extra 70% badge | FAIL incorrect_facts | −14 |
| truncated / corrupt / wrong-length video | FAIL poor_quality | −8 |
| manifest claims another producer or campaign | FAIL policy_violation | −15 |
| file changed after the signed submission | FAIL integrity | none (not attributable) → human |
| low OCR confidence, ambiguous text | NEEDS_REVIEW uncertain | none |
| tesseract/ffmpeg missing, crash, restart | NEEDS_REVIEW infrastructure / job failed | none |
| user cancels during render/verification | cancelled | none |
| producer signs its own verdict | bus rejects `missing_scope` | −10 (proven by its signature) |
| someone forges a message as the producer | bus rejects `invalid_signature` | none |

## 5. Database consistency
- Idempotency: UNIQUE `reputation_events.idempotency_key`; `INSERT … ON CONFLICT DO NOTHING`.
- Lost updates: `apply()` writes the agent row first (takes SQLite's write lock), then reads.
- One verdict per artifact bytes + policy: UNIQUE `(artifact_id, artifact_sha256, policy_hash)`.
- Exactly-once consequences: `verifications.consequences_applied`, set in the same transaction
  as the reputation rows and the campaign transition.
- State changes use compare-and-set (`transition_if`), so a cancellation racing a verdict wins
  cleanly: the verdict is stored as evidence but has no effect.
- `recompute()` rebuilds every score from the ledger (`event_seq` order) and checks the chain.
- New columns/tables on an existing database are added by `db.sync_schema` (nullable only);
  existing Phase 1–3 data keeps working.

## 6. Failure recovery
| Failure | Behaviour |
|---|---|
| restart during verification | job → failed (`interrupted`), campaign `verifying → awaiting_verification`; re-verify via API |
| restart between verdict commit and consequences | startup `recover_verifications` consumes the stored verdict once |
| verification tool missing | NEEDS_REVIEW infrastructure, no penalty |
| frame extraction crashes on a file that decodes | job failed, campaign back to `awaiting_verification` (infrastructure) |
| no eligible producer for reassignment / 2nd failure / integrity failure | `needs_human` |

## 7. Reassignment
At most **one** automatic reassignment (`max_auto_reassignments`, validated ≤ 1). Discovery runs
in normal mode (no test agents), excluding every producer that failed this campaign; the
verifier is re-checked for owner conflict with the new producer. The new plan version records
`reassignment = {from_plan_id, from_producer_id, excluded_producer_ids, reason, evidence}`.

## 8. Approval and release
- A FAIL can never be approved (409 `verification_failed`); a human may only reject it.
- NEEDS_REVIEW can be approved only with `acknowledge_uncertainty: true`; it earns no reward.
- The file is re-hashed at approval and again at release; it must equal the verified bytes.
- `/release` requires an approval row, campaign `approved` (so not cancelled), and a matching
  hash. `/preview` is always labelled with the current status and is never a release.

## 9. Interview questions
1. *Why not let the LLM judge the video?* Pass/fail moves money and reputation; it must be
   reproducible and immune to text inside the video saying "this ad is correct". OCR + rules is
   deterministic and explainable; an LLM could add advisory notes only.
2. *How do you avoid punishing a good producer for OCR mistakes?* Three layers: high-confidence
   multi-frame confirmation for contradictions, partial-read detection, and NEEDS_REVIEW (no
   penalty) for anything uncertain. We found and fixed a real false positive ("0%") this phase.
3. *What stops a producer from approving itself?* Policy (no `verdict:write`), SENTINEL's own
   authorisation (≠ producer, ≠ owner, selected verifier), and the coordinator's re-check. The
   attempt itself is a signed, provable violation (−10).
4. *What if two verdicts arrive at once?* The unique key and `consequences_applied` make the
   second a no-op; the write-lock-first `apply()` prevents lost updates (24-thread test).
5. *Why is the file changed after submission not the producer's fault?* The signed digest proves
   what the producer submitted; a later change happened outside its control (storage, operator,
   attacker). Penalising it would let anyone with disk access destroy a reputation.
6. *Do you inspect every frame?* No: 20 of 450 frames for 15 s. The record says
   `complete_coverage: false` and lists the timestamps; density is configurable.
7. *Why Beta(2,2) for success rate?* Small histories are noise; see the table in
   TRUST_AND_REPUTATION §2b.
8. *What would you change for production?* Per-tenant verifier pools, an appeal flow for
   needs_review, PostgreSQL with row locks instead of SQLite's database lock, sampling density
   driven by the plan's minimum text duration.

## 10. Measured results (2026-12-27, this laptop)
**Live API demo** (`scripts/phase4_demo.py` → `data/demo/phase4-20261227T173210Z.json`, real
`data/macny.db`, Ollama qwen3:1.7b, `strategy_source: llm` in both runs):

| Run | What happened | Time |
|---|---|---|
| Correct campaign `6d787369` | ATLAS (LLM) plan → discovery NOVA 0.6500 vs LUMEN 0.5100 → render → SENTINEL **PASS** (8/8 facts, min confidence 91.8, 20 frames) → release before approval **403** → human approval → release **200**, SHA-256 `089055e6…` = verified bytes | plan 20.4 s (cold model), verdict at 54.9 s |
| Controlled bad work `e6f1ca9f` (`scenario=bad_work`) | QUICKCUT (only eligible test agent) renders 70% → SENTINEL **FAIL** incorrect_facts ("shows 70% but approved is 30%", 3 strong frames, confidence 96.3) → plan v2 reassigns to NOVA via discovery → **PASS** → approval of the failed artifact **409**, its release **403** → approved PASS released **200** | plan 3.3 s, final verdict at 90.4 s |

Reputation before → after (all six ledgers recompute consistently):
| Agent | Start | After correct campaign | After bad-work campaign |
|---|---|---|---|
| NOVA | 50 | 55 (QA_PASS) | 60 (QA_PASS on the reassigned work) |
| QUICKCUT | 50 | 50 | 36 (QA_FAIL −8, QA_FAIL_FACTS −6) |
| ATLAS | 50 | 52 (CAMPAIGN_DELIVERED) | 54 |
| SENTINEL | 50 | 52 (CAMPAIGN_DELIVERED) | 54 |
| LUMEN / ORBIT | 50 | 50 | 50 |

The two released NOVA files have the same SHA-256 although they are different artifacts in
different campaigns: same LLM strategy + same locked facts + deterministic libx264 ⇒
byte-identical output (reproducibility evidence, not reuse). Event chain verified after the demo:
266 events, `ok: true`.

Live verification took 20.8–24.9 s against 14.0 s median in the isolated benchmark: the live
server also holds the Ollama model in memory and runs on the real database; not investigated
further. Benchmark details: `PERFORMANCE_REPORT.md` §Phase 4.
