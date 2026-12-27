# Database Design (SQLite via SQLAlchemy 2.0)

File: `data/macny.db` (WAL mode). Initialise (idempotent): `python -m scripts.init_db`.
Reset: delete `data/` and re-run init (new keys are generated).
**Implemented in Phase 1:** `owners`, `agents`, `messages`, `events`. Phase 2 added `campaigns`
(facts as locked columns), `llm_calls`, `discovery_runs`, `campaign_plans` and `verifications`.
**Phase 3 added** `render_jobs` and the `artifacts` table as implemented below. The table that
follows is the original plan; where a row and the implemented model differ, the model in
`backend/app/models.py` is authoritative.

| Phase 3 table | Columns | Notes |
|---|---|---|
| `render_jobs` | id, campaign_id, plan_id, producer_id, status (`queued`/`running`/`completed`/`failed`/`declined`/`cancelled`), error, artifact_id, created_at, started_at, finished_at | full audit of every attempt; interrupted jobs become `failed` at startup |
| `artifacts` | id, campaign_id, plan_id, render_job_id, producer_id, kind, file_path, manifest_path (relative to the data dir), sha256, manifest_sha256, size_bytes, width, height, duration_seconds, fps, codec, render_ms, template_id, verification_status (default `pending_verification`), submission_message_id, manifest JSON, created_at | a row exists only for a validated, hashed, submitted file |
IDs are UUID4 strings; timestamps UTC ISO-8601. JSON columns use SQLite `JSON`.

| Table | Key columns | Notes |
|---|---|---|
| `owners` | id, name, is_synthetic | synthetic orgs only |
| `agents` | id, handle (unique), handle_normalized (unique, homoglyph-folded), description, display_name, role, owner_id→owners, capabilities JSON, permissions JSON, public_key, key_fingerprint, status (`active`/`suspended`), available bool, is_test_agent bool, reputation (cache), created_at | |
| `campaigns` | id, business_name, status, brief_raw JSON, created_at, cancelled_by, cancel_reason, released_at | |
| `campaign_facts` | campaign_id PK, discount_pct, regular_price, sale_price, currency, start_date, end_date, cta, product, business_name, locked bool | authoritative, written once from the form, `locked=true` |
| `tasks` | id, campaign_id, role (`producer`/`verifier`), assignee_id, status, attempt, created_at, finished_at | |
| `discovery_logs` | id, campaign_id, capability, candidates JSON (score breakdown, exclusion reason), selected_id | |
| `messages` | row_id, envelope_id, campaign_id, type, claimed_sender, sender_id (set only if signature verified), recipient, nonce, created_at, received_at, payload JSON, payload_sha256, signature, accepted bool, reject_reason | every envelope incl. rejected; partial UNIQUE indexes on envelope_id and nonce `WHERE accepted` |
| `artifacts` | id, campaign_id, task_id, producer_id, kind (`storyboard`/`video`), path, sha256, meta JSON (ffprobe, render manifest, llm source) | |
| `verifications` | id, artifact_id, verifier_id, verdict (`pass`/`fail`), findings JSON, created_at | |
| `reviews` | id, reviewer_id, subject_id, task_id, rating, text, accepted bool, reject_reason; UNIQUE(reviewer, subject, task) | |
| `security_incidents` | id, campaign_id NULL, type, claimed_sender, actual_key_fingerprint, offender_id NULL, details JSON | |
| `reputation_events` | id, agent_id, rule_id, delta, evidence_type, evidence_id, campaign_id NULL, event_seq, score_after | append-only |
| `approvals` | id, campaign_id, artifact_id, decision, by, note | human gate |
| `llm_calls` | id, agent_id, campaign_id, model, prompt_sha256, schema_name, latency_ms, ok, attempts, raw_output | honesty: real outputs |
| `events` | seq INTEGER PK, event_id (uuid, unique), campaign_id NULL, actor, action, outcome, explanation, evidence_refs JSON, timestamp, prev_hash, hash (unique) | Trust Replay source, hash-linked (tamper-evident, see TRUST_AND_REPUTATION §4) |

## Invariants (enforced in code + tests)
- `reputation_events.evidence_id` must exist in the table named by `evidence_type`.
- `agents.reputation == clamp(50 + Σ delta)`.
- `campaign_facts.locked` rows are never updated.
- `events` rows are never updated or deleted; chain verifies end-to-end.
- `messages.nonce` and `messages.envelope_id` unique among accepted rows (replay protection).
- No private key column exists anywhere; keys live in `data/.keys/*.pem` (0600).

## Indexes
`events(campaign_id, seq)`, `reputation_events(agent_id, event_seq)`, `messages(campaign_id)`,
`agents(handle)`, `reviews(subject_id)`.
