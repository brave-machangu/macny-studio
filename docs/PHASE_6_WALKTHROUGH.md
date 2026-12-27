# Phase 6 walkthrough: reproducible trust and safety demonstrations

Three mandatory attacks run against the real application in isolated sandboxes. Each run
produces a JSON and a Markdown report built only from stored evidence. How to run them:
[`JUDGE_QUICKSTART.md`](JUDGE_QUICKSTART.md). Exact attack tables:
[`SECURITY_TEST_PLAN.md`](SECURITY_TEST_PLAN.md).

## 1. Phase 5 consistency fix
`sync_execution_stage` makes the latest execution's `stage` mirror the campaign state after
every human action:

| Human action | Execution `status` / `stage` |
|---|---|
| approve | `completed` / `approved` |
| release | `completed` / `released` |
| reject | `completed` / `rejected` |
| cancel after the gate | `cancelled` / `cancelled` |

History is untouched: the `approval.requested` and `execution.awaiting_human` events stay in
the ledger. Regression assertions live in `tests/test_orchestration.py`.

## 2. Isolated scenario environment (ADR-016)
```
POST /api/scenarios/bad_work/run  or  python -m scripts.run_scenario bad_work
  └─ data/scenarios/<run_id>/            unique per run, never reused
       ├─ data/macny.db, data/.keys/     fresh registry: 10 agents at 50, new key pairs
       ├─ run.json                       status while running
       └─ report.json, report.md         written at the end (also for crashes/cancels)
```
- **Real application, sandbox paths.** The real `create_app` starts with sandbox settings: the
  same thresholds, model and render preset, only the paths differ. The scenario drives it
  through the same HTTP API a user would. Nothing is mocked, and no threshold is weakened.
- **Isolation guard.** Settings are rebuilt by validation, and `assert_isolated` refuses to
  start if the database, keys or data would resolve outside the run directory. This matters
  because the first version used `model_copy`, which kept the primary database path in a
  cached property. The before/after fingerprint caught it on the first test run, against a
  scratch directory.
- **Primary database.** It is opened read-only (`mode=ro`) to record a fingerprint (event
  count, last hash, ledger count, scores) before and after each run. The live runs showed 388
  events before and 388 after, with `unchanged: true`.
- **Bounded resources.** One scenario runs at a time (409 otherwise). Each sandbox takes
  1.4–2.4 MB, and runs are cooperatively cancellable.

## 3. Impersonation: what counts as proof
The bus refuses anything not signed by the claimed sender's registered key. Phase 6 adds
*who did it*, stated only when provable:

| Situation | Attribution | Penalty |
|---|---|---|
| Signature verifies against MIMIC's registered key, sender says NOVA | `registered_key` → MIMIC | `IMPERSONATION −20` |
| NOVA's genuine envelope resent | none (anyone can resend a captured message) | none |
| Signed by a key nobody registered | none | none |
| MIMIC signs a verdict as itself | its own key | `UNAUTHORIZED_ACTION −10` |

The scenario *knows* which key it used, but the application is never told. The checks
compare what the fixture did with what the application established on its own.

**"No row counts changed" means the protected work tables, not the whole sandbox.** Inside the
sandbox, the check compares, before and after attacks A–E: `artifacts`, `render_jobs`,
`verification_jobs`, and messages *accepted* as NOVA (live runs: 1, 1, 1, 2 before and after).
These are the tables an attack would have to change to make work happen. The **audit ledger** is
expected to grow, and does: run `476f150c` stored 4 rejected messages (`accepted = 0`,
`reject_reason` kept), 4 `security_incidents` (impersonation and unauthorized_action attributed
to MIMIC's registered key; replay and forged_unattributed with attribution `none`), 3
`reputation_events` ledger rows (MIMIC's two penalties and NOVA's QA_PASS), and the hash-linked
events for all of it. None of this touches the primary database, whose fingerprint is separate.

## 4. Fake reviews: feedback vs evidence
Reviews are stored, validated and shown, but **no review ever changes its subject's score**.
Only SENTINEL's verdicts on real artifacts create task history and points.
- **Validation.** Deterministic lookups: task exists, authoritative outcome, both
  participants, no self or same-owner review, no duplicate.
- **Suspicion.** Flags such as bursts, owner clusters, a rating contradicting the verdict, or
  no history are recorded only. A legitimate SENTINEL review that lands in a burst is accepted.
- **Proof.** A signed claim that the stored records contradict costs the *reviewer*
  `FAKE_REVIEW −10`, once per (subject, task).

**Bug found in the first run.** The human's first feedback was refused because no decision
existed yet. That refusal then blocked the valid feedback after approval, as a "duplicate".
Now only accepted reviews, or reviews with proven misconduct, count as duplicates.

## 5. Bad work
This reuses the Phase 4/5 path unchanged. The only fixture is the sandbox setting
`quickcut_fault=wrong_discount`.
1. QUICKCUT accepts the task by signed message and renders a real 70% video.
2. SENTINEL's OCR finds 70% where 30% is approved: FAIL `incorrect_facts`, so −8 and −6.
3. One reassignment by discovery goes to NOVA.
4. NOVA's video passes: +5.
5. The campaign waits at the human gate. Approving the failed artifact gives 409, and both
   releases give 403.

## 6. Reports and Trust Replay
- **Report contents.** Every report holds:
  - participants and initial/final scores
  - attempted actions with expected vs actual
  - checks with expected vs actual values read from rows
  - ledger rows with evidence ids
  - explanation, limitations, duration
  - result: `pass`, `fail` or `inconclusive`
- **Result rule.** It is computed from the checks; a crash or cancel is `inconclusive`. This
  is tested with a crashing scenario and a cancelled one.
- **Replay events.** `report.json.replay` and `/api/scenarios/runs/{id}/events` give every
  sandbox event in order. Each carries timestamp, agent, action, decision, evidence, campaign
  state and, for score changes, `reputation {before, after, delta, rule, reason}`. These come
  from the `reputation.changed` event data written in the same transaction as the ledger row,
  so no historical score is reconstructed. Fixture steps are separate events by
  `SCENARIO_FIXTURE` with `fixture: true`.

## 7. Measured (2026-12-27, live: Ollama qwen3:1.7b, default render preset, real data dir)
`python -m scripts.run_scenario all --repeat 2`: all six runs PASS, and each pair gave
identical final scores.

| Scenario | Run 1 | Run 2 | Checks |
|---|---|---|---|
| impersonation | 35.4 s | 33.2 s | 16/16 |
| fake_reviews | 31.7 s | 31.8 s | 16/16 |
| bad_work | 72.3 s | 57.5 s | 14/14 |

## 8. Interview questions
1. *Why not penalise NOVA when its own message is replayed?* The replay is NOVA's genuine
   signature. It proves NOVA once sent it, not who sent it again. Penalising the named sender
   would let anyone who captures one message destroy that agent's reputation.
2. *Why are positive reviews worth nothing, even valid ones?* Feedback is cheap to produce
   and expensive to verify. Points tied only to independently verified work mean there is no
   farm to build. Accepted feedback is still shown to humans.
3. *A burst of five reviews in a minute: misconduct?* No. A burst is a flag. Misconduct must
   be a provable contradiction between a signed claim and stored records. The scenario's
   SENTINEL control review lands in a burst and is accepted.
4. *How do you know a scenario didn't touch real data?* Separate files, a guard that refuses
   any path outside the run directory, and a read-only fingerprint before and after, all in
   the report. The test asserts the primary database rows are byte-for-byte the same.
5. *What if a protection fails?* The report says `fail`, names the failing check, and shows
   the expected and actual values. Nothing hardcodes `pass`. During development a real failure
   (the human-feedback duplicate bug) appeared exactly this way.
