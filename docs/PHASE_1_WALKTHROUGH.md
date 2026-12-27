# Phase 1 Walkthrough (for the developer)

A short guide to what was built, written so you can explain it and change it in the live interview.

## 1. What each file does
| File | Purpose |
|---|---|
| `backend/app/config.py` | Settings from env vars (`MACNY_*`): data folder, DB URL, Ollama URL, render size 720x1280 |
| `backend/app/db.py` | Creates the SQLite engine (foreign keys, WAL), session factory, `create_schema()` |
| `backend/app/models.py` | Database tables: `Owner`, `Agent`, `Message`, `Event`. No private-key column exists |
| `backend/app/core/canonical.py` | `canonical_json()` gives one exact byte encoding for signing and hashing |
| `backend/app/core/identity.py` | Ed25519 keys: `KeyStore.create/sign`, `verify()`, `fingerprint()` |
| `backend/app/core/handles.py` | `normalize_handle()` folds look-alikes (`N0VA` → `nova`) |
| `backend/app/core/policy.py` | Permission rules: which scope each message type needs; `check()` / `require()` |
| `backend/app/core/bus.py` | `Envelope`, `build_envelope()` (sign), `MessageBus.submit()` (verify, store, log) |
| `backend/app/core/eventlog.py` | `append()` adds a hash-linked event; `verify_chain()` checks the whole ledger |
| `backend/app/registry/specs.py` | The 8 agent profiles and 6 synthetic owners, as plain data |
| `backend/app/registry/service.py` | `register_agent()` and idempotent `init_registry()` |
| `backend/app/schemas.py` | API response shapes (public fields only) |
| `backend/app/errors.py` | Errors as JSON `{type, title, status, detail}`; 500s never leak internals |
| `backend/app/api/*.py` | Routes: `/health`, `/api/agents`, `/api/events`, `/api/events/verify` |
| `backend/app/main.py` | `create_app()`: on startup it creates the schema and registry, then mounts the routes |
| `scripts/init_db.py` | CLI to initialise the DB and print the ledger head hash |
| `tests/*.py` | 67 tests (see §8) |
| `pyproject.toml` | Ruff and pytest configuration |

## 2. How an agent identity works
- Each agent has an **Ed25519 key pair**. The private key is a file `data/.keys/<handle>.pem` that
  only your Unix user can read (0600). The public key is stored in the `agents` table and shown in
  the API, along with a short **fingerprint** (a SHA-256 prefix) that humans can compare.
- To prove "I am NOVA", NOVA signs the message bytes with its private key. Anyone can check the
  signature with NOVA's public key **from the registry**. MIMIC doesn't have NOVA's private key,
  so it cannot produce a valid signature for NOVA.
- Look-alike names are blocked at registration: `N0VA`, `nova` and `N-O-V-A` all normalise to
  `nova`, which already exists.

## 3. How permissions are enforced
- Each agent has a list of **scopes**, e.g. NOVA has `artifact:write` and SENTINEL has `verdict:write`.
- `policy.MESSAGE_SCOPES` maps every message type to the scope it needs
  (`verdict.issue` → `verdict:write`).
- `policy.check(agent, scope)` returns `None` (allowed), `"missing_scope"` or `"agent_suspended"`.
  It is plain Python with no LLM involved, so the same input always gives the same answer.

## 4. How messages travel
```
agent → build_envelope(sign with own key) → MessageBus.submit(env)
          1 payload hash ok?  2 sender registered?  3 signature valid vs registry key?
          4 timestamp fresh?  5 not a duplicate?    6 recipient exists?  7 type + permission ok?
       → store row in `messages` (accepted or rejected, with reason)
       → append `message.accepted` / `message.rejected` event to the ledger → commit
```
A replayed message is rejected at step 5. A forged sender is rejected at step 3, and its
`sender_id` stays empty because we could not verify who really sent it.

## 5. How database persistence works
- SQLite file `data/macny.db`, accessed through SQLAlchemy ORM classes in `models.py`.
- `initialize()` creates tables if they're missing and registers any agent that isn't there yet.
  Running it twice changes nothing (same agents, same keys, same events). If a key file and the DB
  disagree, startup stops with `key_mismatch` instead of silently creating a new identity.
- Tests use a temporary folder, so they never touch your real database.

## 6. How the event ledger works
- Every event stores `prev_hash` (the hash of the previous event) and `hash` =
  SHA-256 of its own content plus `prev_hash`. The first event links to `000…0`.
- `verify_chain()` walks the events in order and recomputes each hash. Editing a row gives
  `content_hash_mismatch`; deleting a middle row gives `sequence_gap`.
- **Limitation:** someone with DB write access can rewrite *every* hash consistently, or delete
  the newest rows, and the internal check would still pass. That's why `/api/events/verify` returns
  `head_hash`: write it down somewhere else (an anchor) and compare later. Two tests demonstrate this.

## 7. How to run the application
```bash
cd ~/projects/macny-studio && . .venv/bin/activate
python -m scripts.init_db
uvicorn app.main:app --app-dir backend --reload --port 8000
# open http://localhost:8000/docs
```

## 8. How to run tests and lint
```bash
pytest                      # all tests
pytest tests/test_bus.py -v # one file, verbose
ruff check . && ruff format --check .
```
The test files cover: identity (`test_identity.py`), the registry and idempotency
(`test_registry.py`), permissions (`test_policy.py`), message authentication, replay, tampering and
permissions (`test_bus.py`), the ledger and tamper detection (`test_eventlog.py`), and the API,
errors and private-key leakage (`test_api.py`).

## 9. Likely interview questions
1. **"How do you stop one agent pretending to be another?"** Every message is signed with Ed25519,
   and the bus verifies it against the public key stored in the registry, not one supplied in the
   message. A forged envelope fails at `invalid_signature` and is recorded as evidence
   (`test_impersonation_with_wrong_key_is_rejected`).
2. **"What if an attacker resends a genuine message?"** Each envelope has a unique id and a random
   nonce. Once one is accepted, the same id or nonce is rejected as `duplicate_message`, and the
   database's partial unique index blocks it even under a race. Old timestamps (over 5 min) are
   also rejected.
3. **"Is your log immutable?"** No. It is tamper-evident: editing or deleting a stored event breaks
   the chain. Someone with DB access could rewrite the whole chain, so we expose a head hash to
   anchor externally. `test_full_rewrite_is_only_detected_against_an_external_anchor` shows both halves.
4. **"Are the agents really independent if they share a process and a model?"** They are
   logically isolated: separate keys, owners, permissions and histories, with all interaction
   through the bus. We don't claim OS-level isolation. The verifier's decisions are deterministic
   code, so they don't depend on the shared LLM.
5. **"Show me how to give SENTINEL a new permission / deny an action."** Edit its `permissions` list in
   `registry/specs.py` (new DB) or the scope map in `core/policy.py`, then run
   `pytest tests/test_policy.py`. For a new message type, add one line to `MESSAGE_SCOPES`.
