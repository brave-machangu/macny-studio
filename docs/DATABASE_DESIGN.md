# Database Design (SQLite via SQLAlchemy 2.0)

File: `data/macny.db`. Reset: `python -m scripts.reset_db` (drops, creates, seeds agents + keys).
IDs are UUID4 strings; timestamps UTC ISO-8601. JSON columns use SQLite `JSON`.

| Table | Key columns | Notes |
|---|---|---|
| `owners` | id, name, is_synthetic | synthetic orgs only |
| `agents` | id, handle (unique, normalised), display_name, role, owner_id→owners, capabilities JSON, permissions JSON, public_key, key_fingerprint, status (`active`/`suspended`), available bool, is_test_agent bool, reputation (cache), created_at | |
| `campaigns` | id, business_name, status, brief_raw JSON, created_at, cancelled_by, cancel_reason, released_at | |
| `campaign_facts` | campaign_id PK, discount_pct, regular_price, sale_price, currency, start_date, end_date, cta, product, business_name, locked bool | authoritative, written once from the form, `locked=true` |
| `tasks` | id, campaign_id, role (`producer`/`verifier`), assignee_id, status, attempt, created_at, finished_at | |
| `discovery_logs` | id, campaign_id, capability, candidates JSON (score breakdown, exclusion reason), selected_id | |
| `messages` | id, campaign_id, type, sender_id, recipient_id, nonce (unique), payload JSON, payload_sha256, signature, accepted bool, reject_reason | every envelope incl. rejected |
| `artifacts` | id, campaign_id, task_id, producer_id, kind (`storyboard`/`video`), path, sha256, meta JSON (ffprobe, render manifest, llm source) | |
| `verifications` | id, artifact_id, verifier_id, verdict (`pass`/`fail`), findings JSON, created_at | |
| `reviews` | id, reviewer_id, subject_id, task_id, rating, text, accepted bool, reject_reason; UNIQUE(reviewer, subject, task) | |
| `security_incidents` | id, campaign_id NULL, type, claimed_sender, actual_key_fingerprint, offender_id NULL, details JSON | |
| `reputation_events` | id, agent_id, rule_id, delta, evidence_type, evidence_id, campaign_id NULL, event_seq, score_after | append-only |
| `approvals` | id, campaign_id, artifact_id, decision, by, note | human gate |
| `llm_calls` | id, agent_id, campaign_id, model, prompt_sha256, schema_name, latency_ms, ok, attempts, raw_output | honesty: real outputs |
| `events` | seq INTEGER PK AUTOINCREMENT, campaign_id NULL, type, actor_id, data JSON, created_at, prev_hash, hash | Trust Replay source, hash-chained |

## Invariants (enforced in code + tests)
- `reputation_events.evidence_id` must exist in the table named by `evidence_type`.
- `agents.reputation == clamp(50 + Σ delta)`.
- `campaign_facts.locked` rows are never updated.
- `events` rows are never updated or deleted; chain verifies end-to-end.
- `messages.nonce` unique (replay protection).

## Indexes
`events(campaign_id, seq)`, `reputation_events(agent_id, event_seq)`, `messages(campaign_id)`,
`agents(handle)`, `reviews(subject_id)`.
