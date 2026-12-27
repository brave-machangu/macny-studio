# Trust and Reputation

> Implemented in Phase 4 (`backend/app/core/reputation.py`, `agents/sentinel.py`,
> `production/verification.py`). The Phase 0 plan had different deltas (+6/−10/−5, +3); the
> implemented values below supersede it. Phase 6 added `IMPERSONATION` and `FAKE_REVIEW`
> (both penalties for proven acts). The planned `REVIEW_RECEIVED` reward was **dropped on
> purpose**: reviews never add points. `TASK_ABANDONED` is not implemented.

## 1. Model
- Score range 0–100. Every agent (primary or test) starts at the neutral **50**.
- `agents.reputation` is a **cache** of the last ledger row's `new_score`; it is written in the
  same transaction as the ledger row and its `reputation.changed` audit event.
- Each `reputation_events` row: `agent_id, previous_score, delta (after clamping), rule_delta,
  new_score, rule_id, category, evidence_type, evidence_id, task_ref, campaign_id, explanation,
  idempotency_key, event_seq, created_at`.
- Clamping is applied **stepwise** (`new = clamp(prev + rule_delta)`), so a ledger replay uses the
  same arithmetic. `recompute()` replays rows in `event_seq` order from 50 and checks both the
  final score and the chain (each `previous_score` = prior `new_score`).
  `GET /api/agents/{id}/reputation/verify` exposes it; tampering with the cached score is detected.

## 2. Rule table (single source: `core/reputation.py::RULES`)
| Rule | Delta | Evidence | When |
|---|---|---|---|
| `QA_PASS` | +5 | verification | producer's exact artifact passed SENTINEL |
| `RECOVERY_BONUS` | +2 | verification | a PASS whose previous verified outcome was a FAIL |
| `QA_FAIL` | −8 | verification | FAIL, category `incorrect_facts` or `poor_quality` |
| `QA_FAIL_FACTS` | −6 | verification | additional, FAIL `incorrect_facts` (wrong/missing commercial claim) |
| `REPEATED_FAILURE` | −5 | verification | ≥ 2 FAILs within the producer's last 3 verified outcomes |
| `POLICY_VIOLATION` | −15 | verification | FAIL `policy_violation` (manifest misstates producer/key/campaign) |
| `UNAUTHORIZED_ACTION` | −10 | message | a **correctly signed** message rejected `permission_denied:missing_scope` (e.g. a producer issuing its own verdict) |
| `CAMPAIGN_DELIVERED` | +2 | approval | ATLAS and SENTINEL, when a human approves an artifact that **passed** |
| `IMPERSONATION` | −20 | incident | (Phase 6) a message claiming another identity whose signature verifies against **this** agent's registered key |
| `FAKE_REVIEW` | −10 | review | (Phase 6) a signed review with a provably false task claim or an owner conflict; charged to the *reviewer*, once per (subject, task) |

Why these numbers: a failure costs more than a success earns (−8 vs +5). **Correction
(Phase 5):** that asymmetry alone does *not* prevent farming — three passes (+15, or +17 with
`RECOVERY_BONUS`) outweigh one wrong-price claim (−14), so a producer that is right ~75 % of the
time drifts upward. What actually limits farming is structural, not arithmetic: (1) only
SENTINEL's signed verdict on a real artifact earns points, and SENTINEL is never the producer or
its owner; (2) one unique ledger row per (rule, agent, task), so a task cannot be counted twice;
(3) the success-rate factor in discovery (Beta(2,2)) and the 3-consecutive-fail suspension react
to failure *rate*, not only the score; (4) human reviews never add points (Phase 6 keeps it so);
(5) below 40 an agent receives no new work at all, so it cannot earn its way back — see §2c
probation. Wrong prices/discounts cost extra (−14 total) because they
are the commercial harm the system exists to prevent; one failure from neutral (50 → 36) already
drops a producer below discovery's minimum reputation (40), so a second campaign does not go to
it until a human reinstates/reviews. The values are judgement calls, not tuned on data.

### Never changes reputation (`reputation.NO_EFFECT`, asserted in tests)
| Outcome | Why |
|---|---|
| `needs_review` (low OCR confidence, ambiguous or possible contradictions) | uncertainty is not evidence |
| FAIL `integrity` (file differs from the signed submission) | cannot be attributed to the producer; logged as a security finding, sent to a human |
| infrastructure (missing tesseract/ffmpeg, crashes, restarts) | not the agent's fault |
| cancellation during render or verification | a human decision, not a failure |
| a forged message (bad signature) naming an agent | proves nothing about the named agent |
| self-reviews, endorsements, reviews in general | no rule uses review evidence |
| LLM output, operator edits | no code path; operators can suspend/reinstate but not set scores |

### Idempotency and duplicates
`idempotency_key = "{rule}:{agent}:{task_ref}"` is **UNIQUE** and inserted with
`INSERT … ON CONFLICT DO NOTHING`. `task_ref` is `artifact:<id>` (or `message:<id>` for
unauthorized actions). Consequences: a duplicate submission, a replayed verdict message (the bus
already rejects it as `duplicate_message`), a re-delivered verdict to the coordinator
(`verification.consequences_applied` flag) and a second verification of the same task all
produce **at most one** effect per rule. A verification is cached per
`(artifact_id, artifact_sha256, policy_hash)` (unique index) so the same bytes under the same
policy are never re-judged.

### Concurrency
`apply()` first executes `UPDATE agents SET reputation = reputation WHERE id = ?`, which takes
SQLite's write lock **before** the current score is read; concurrent appliers queue (default
5 s busy timeout) instead of losing updates. Tested with 24 threads racing on 12 tasks: 12 rows,
stored score = recomputed score. No savepoints are used (pysqlite's legacy transaction handling
makes an outermost `SAVEPOINT/RELEASE` behave like BEGIN/COMMIT).

### Who may validate whom
SENTINEL refuses to verify (fail closed, `verification.refused` event) unless: the submission is
an accepted, signed `artifact.submit` from the artifact's producer to this verifier; the verifier
is the one selected in the approved plan; verifier ≠ producer; **owners differ**; it holds
`verdict:write` and `artifact:read` and is active. The coordinator re-checks the same rules plus
`record_sha256` before applying any consequence. A producer cannot send `verdict.issue` at all
(policy), and trying to is itself a proven violation.

## 2a. Verdicts (SENTINEL)
Order of rules (`verification/factcheck.py::decide`):
1. **FAIL integrity**: file/manifest hash ≠ signed submission / artifact record, facts hash changed.
2. **FAIL policy_violation**: manifest producer id/key fingerprint/campaign ≠ registry, producer
   lacks `artifact:write`.
3. **NEEDS_REVIEW infrastructure**: ffmpeg/ffprobe/tesseract unavailable.
4. **FAIL poor_quality**: unreadable or undecodable video (full decode, not only ffprobe), wrong
   codec/pix_fmt/resolution/fps, duration outside ±0.1 s, no faststart, scene structure ≠ plan.
5. **FAIL incorrect_facts**: a *confirmed* contradiction (a %, money amount, year or day range not
   in the approved facts, read at confidence ≥ 85 in ≥ 2 frames), or a *critical* fact (discount,
   sale price, dates, business) missing from a scene that is otherwise legible.
6. **NEEDS_REVIEW uncertain**: any required fact below 70 confidence, missing secondary fact,
   weak contradiction, missing fact in an illegible scene, or a fact seen only as a partial read.
7. **PASS** otherwise.

Partial reads: Tesseract sometimes drops a glyph of very large text (a real run read a 220 px
"30%" as "0%" at confidence 93 in three frames). A token whose digits are a strict prefix/suffix of
an approved value is recorded under `partial_reads` and can never confirm a contradiction. Cost:
a genuinely wrong value that happens to be a fragment of the right one ("0%" for "30%") becomes
NEEDS_REVIEW, not FAIL — the safe direction.

### Sampling (limits stated in every record)
Positions come from the **approved plan's scene durations and the probed real duration**, never
the producer's manifest: per scene the most stable point `end − min(0.3, 0.15·d)` (all OCR
variants + manifest boxes as region *hints*), a second point at `0.72·d`, plus coverage frames
every 1.0 s (cheaper OCR variants). For the 15 s demo that is 20 of 450 frames (4.4 %). The record
stores every timestamp, `frames_inspected`, `video_frames` and `complete_coverage: false`. A claim
shown for less than the sampling gap (~0.5 s) between samples can be missed; density is
configurable (`verify_samples_per_scene`, `verify_coverage_interval_seconds`).

### Signed verification record
Stored in `verifications.record` and sent as the `verdict.issue` payload (SENTINEL → ATLAS,
Ed25519-signed): verification id, campaign id, artifact id + sha256 + manifest sha256, producer
and verifier identity (id, handle, key fingerprint), submission message id, all integrity,
identity and technical checks, expected facts, extracted tokens with confidence, required-fact
results, contradictions, partial reads, lowest OCR confidence, sampling timestamps, verdict,
category, reasons, explanation, policy (version, thresholds, hash), monotonic timings, timestamp.
`record_sha256` = SHA-256 of its canonical JSON.

## 2b. Success rate and fairness
Discovery's success factor used Laplace smoothing `(passes + 1) / (verified + 2)` (Beta(1,1)).
Phase 4 makes the prior configurable and defaults to **Beta(2,2): `(passes + 2) / (verified + 4)`**.

| History | Beta(1,1) | Beta(2,2) |
|---|---|---|
| new agent, 0/0 | 0.500 | 0.500 |
| 1 lucky pass, 1/1 | 0.667 | 0.600 |
| 1 unlucky fail, 0/1 | 0.333 | 0.400 |
| 5/5 | 0.857 | 0.778 |
| 0/5 | 0.143 | 0.222 |
| 50/50 | 0.981 | 0.963 |

Trade-off: the stronger prior is fairer to new and unlucky agents (one bad sample cannot sink
them) at the cost of rewarding genuinely good agents more slowly. With the small histories a
hackathon (and an early marketplace) has, variance dominates, so the stronger prior is the
better choice; it converges to the raw rate as history grows.

**Double counting.** A single verdict currently influences ranking twice: through the
reputation factor (weight 0.25, delta ±5…14 points) and through the success factor (weight 0.30).
This is deliberate but bounded: reputation also carries non-verdict evidence (policy violations,
delivery) and has no time decay, while success rate is purely verdict-based. One FAIL from
neutral moves the discovery score by about 0.25·0.14 + 0.30·0.10 ≈ 0.065. The alternative
(success rate *only* from reputation, or reputation without QA rules) was rejected because then
either policy violations or task quality would disappear from ranking. needs_review verdicts are
excluded from both.

## 2c. Suspension, recovery and reassignment
- Automatic suspension (`enforce_suspension`, after each verdict): score < 20
  (`reputation_suspend_below`) or 3 consecutive verified FAILs
  (`reputation_consecutive_fail_suspend`). Suspended agents are excluded from discovery and
  cannot send authorised messages; history is kept.
- Recovery is human-controlled: `POST /api/agents/{id}/reinstate {reason}` lifts the suspension
  but **never edits the score**; an agent below 40 still is not selected until a human picks it
  or the threshold changes. A later PASS after a FAIL earns `RECOVERY_BONUS`.
- **Supervised probation (Phase 5).** Below the discovery minimum an agent would never get
  another task, so it could never recover. A human may place it on probation
  (`POST /api/agents/{id}/probation {reason}`): no points are granted, the score is unchanged,
  and the agent is selectable **only** when a human runs a campaign with `scenario=probation`
  (discovery `probation_only`). Each probation verdict settles it
  (`reputation.settle_probation`): FAIL → suspended (`probation_failed`); PASS that lifts the
  score to ≥ 40 → probation ends (`probation_completed`); otherwise it continues. Points still
  come only from SENTINEL verdicts on real work. An agent cannot place itself on probation (it
  is a human endpoint, not a bus message type), and no human review adds points.
- Reassignment: after a FAIL in `incorrect_facts`, `poor_quality` or `policy_violation`, ATLAS
  re-runs discovery in normal mode (no test agents) **excluding every producer that failed the
  campaign**, records `plan.reassignment {from_plan_id, from_producer_id, reason, evidence}`
  and renders once more. `max_auto_reassignments` is capped at 1 by validation. Integrity
  failures, a second failure, or no eligible producer → `needs_human`.

## 3. Reviews, feedback and security incidents (Phase 6, implemented)
Four signals, kept apart:

| Signal | Source | Changes reputation? |
|---|---|---|
| Verified task outcome | SENTINEL's signed verdict on a real artifact | **yes**: the only source of points (`QA_*`) |
| Independent verification evidence | stored verification record, frames, OCR | no; it *is* the evidence |
| Agent feedback | signed `review.submit` (`POST /api/reviews`) | **never** for the subject |
| Human feedback | `POST /api/campaigns/{id}/feedback` after a human decision | never |

**Review checks** (`core/reviews.py`). Every check is a deterministic lookup:
- The task exists (an artifact).
- It has an authoritative outcome (a consequence-applied verdict).
- The reviewer and the subject both took part, as planner, producer or verifier.
- It is not a self-review, and the two agents do not share an owner.
- It is not a duplicate. A duplicate is an earlier review that was accepted or carried proven
  misconduct. A review refused only for a condition that can change, such as "no human decision
  yet", does not block a later valid one.

**Suspicious vs proven.**

| | Examples | Effect |
|---|---|---|
| *Flags* (suspicious) | ≥3 reviews of one subject in 120 s; reviewers sharing an owner; rating that contradicts the verified outcome; reviewer with no task history | stored on the review and shown to humans; **never** change a score. A legitimate SENTINEL review in a burst is accepted. |
| *Misconduct* (proven) | a signed review claims participation in a task the records show the reviewer did not take part in; cites a task that does not exist; is a self-review or a same-owner review | the **reviewer** pays `FAKE_REVIEW −10`, once per (subject, task). The subject is never affected. |

**Security incidents** (`security_incidents`, `core/incidents.py`). Every security-relevant bus
refusal is recorded: invalid signature, replay, stale message, unknown sender, tampered payload,
missing permission, and look-alike registration (a registry event).

Attribution is `registered_key` **only** when the signature verifies against exactly one
registered agent's public key. `IMPERSONATION −20` applies only then. Replays carry the genuine
sender's signature and prove nothing about who resent them, so they are never attributed.
Unregistered keys are unattributable. Neither case changes anyone's score.

**Limitation.** A stolen key would be attributed to its owner; there is no revocation flow yet.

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
LLM output, unsigned or forged messages, self-reviews, reviews/endorsements, duplicate or replayed
messages, needs-review or infrastructure outcomes, cancellations, operator edits (operators can
suspend and reinstate, not set scores), or anything without a persisted evidence row.
