# Phase 2 Walkthrough (for the developer)

What Phase 2 added, in plain language, with the file to open for each part.

## New files at a glance
| File | Purpose |
|---|---|
| `backend/app/core/facts.py` | Decimal money maths, canonical formatting, `CampaignFacts`, placeholders |
| `backend/app/core/claims.py` | Deny-list guard for short model-written text and business-approved text |
| `backend/app/core/storyline.py` | Allowlisted hooks, beats and tones; required beats; scene timing |
| `backend/app/core/discovery.py` | Eligibility filters, scoring, tie-break, audit record |
| `backend/app/campaigns/schemas.py` | `CampaignCreate` validation rules |
| `backend/app/campaigns/service.py` | Create (locked), versions, refused edits, state transitions, lock guard |
| `backend/app/campaigns/demo.py` | The synthetic Macny Fashion brief |
| `backend/app/llm/client.py` | Ollama structured-output client (≤ 2 attempts, timeout, cancel) |
| `backend/app/llm/audit.py` | Writes `llm_calls` rows plus an `llm.call` ledger event |
| `backend/app/agents/atlas.py` | ATLAS: strategy → scenes → discovery → plan → explanation |
| `backend/app/api/campaigns.py`, `api/discovery.py` | The new endpoints |
| `scripts/sync_registry.py` | Explicit profile update that keeps identities |

## 1. How campaign facts are protected
1. **Validation at the door.** `CampaignCreate` rejects bad pricing, discounts, dates, formats,
   durations, styles, real websites and risky CTAs. Money is `Decimal`; the sale price must equal
   `original × (100 − discount) / 100`, rounded half-up to the cent ($50, 30% → $35).
2. **Locked on submit.** A campaign is created `locked=True`. A database-level hook
   (`_guard_locked_facts`) raises `FactsLockedError` if *any* code tries to change a fact column.
   `PATCH` returns 409 and the refusal is written to the ledger. To change something, create a
   new version (`POST /versions`), which is validated again and points to its parent.
3. **Integrity hash.** `facts_sha256` is recomputed before planning; a mismatch stops the plan.
4. **Placeholders, not numbers.** Scene text is a template like `"{{discount}} OFF"`; code fills
   in `30%` from the locked facts. An unknown or missing placeholder is an error, never a blank.

## 2. How Ollama structured outputs work
- We POST to `http://localhost:11434/api/chat` with `stream: false`, `think: false` and
  `format: <JSON schema>`. Ollama forces the model's output to match that schema.
- We still parse and validate the reply with Pydantic (types, lengths, enums), then run a policy
  validator (required beats, banned words).
- If anything fails, there is **one** retry, with a short note saying what was wrong. A
  connection failure is not retried. A timeout counts as an attempt. Setting an `asyncio.Event`
  cancels the request.

## 3. How ATLAS makes decisions
```
check permissions (brief:read, agents:discover) → status planning
→ build a schema just for this campaign (only hooks/beats whose facts exist)
→ LLM chooses angle, insight, tone, hook, beat order   (or a labelled template on failure)
→ code builds scenes and splits 15 s exactly (hook 2.5 s, CTA 3.0 s, rest evenly)
→ discover producer (style + format) → discover verifier (not the producer, not its owner)
→ save plan v1 + explanation → status planned (or planning_failed if nobody is eligible)
```
The model never chooses partners, numbers, timing or capabilities.

## 4. How discovery ranking works
For each eligible agent: `score = 0.35·fit + 0.25·reputation + 0.30·success + 0.10·workload`.
- **fit:** 1.0 if the agent is a specialist in the requested style, 0.6 if it only supports it.
- **reputation:** reputation divided by 100.
- **success:** `(passes + 1) / (verified tasks + 2)`, so an agent with no history gets a fair 0.5.
- **workload:** `1 / (1 + active assignments)`.

Ties are broken by more verified tasks, then alphabetically, so the same input always gives the
same answer. Real result for the demo (lifestyle, 9:16): NOVA 0.725, LUMEN 0.585, ORBIT 0.585.
Product showcase → LUMEN; bold typography → ORBIT; bold typography in 16:9 → NOVA (ORBIT can't
do 16:9).

## 5. How candidates are rejected
Every agent is checked, and every failed rule is recorded: `synthetic_test_agent_excluded`,
`missing_capabilities:…`, `missing_permissions:…`, `status_suspended`, `unavailable`,
`reputation_below_40`, `excluded_for_this_task` (the producer can't verify itself), and
`owner_conflict` (a verifier can't share an owner with the producer or the coordinator).
The full list is saved in `discovery_runs.candidates` and summarised in a `discovery.ranked` event.

## 6. How fallback behaviour works
If the model is unavailable, times out twice, or gives invalid or unsafe output twice, ATLAS uses
`fallback_strategy()`: a fixed, safe template. The plan says `strategy_source:
"template_fallback"` plus the exact `fallback_reason`; the `llm_calls` row has
`fallback_used: true`; and the explanation says "labelled template fallback". It is never
presented as AI output.

## 7. How AI-generated decisions are audited
- `llm_calls`: campaign, agent, model, prompt SHA-256, duration, attempts, outcome, short
  validation errors, the **validated** result and the fallback flag. No raw text, hidden
  reasoning or prompts are stored.
- `discovery_runs`: criteria, weights and every candidate with factors or rejection reasons.
- `campaign_plans`: the full plan, the explanation, and links to the LLM call and discovery runs.
- The ledger links them all through `evidence_refs` (`llm_call:…`, `discovery:…`, `plan:…`).

## 8. Running it
```bash
. .venv/bin/activate
python -m scripts.sync_registry
uvicorn app.main:app --app-dir backend --port 8000
pytest                 # offline
pytest -m llm -s       # real Ollama
```

## 9. Finalist interview questions
1. **"How do you stop the model from inventing a discount?"** It never writes one. Facts are
   locked, scene text uses placeholders that code fills from those facts, and the model can only
   choose enums built from the facts that exist. The free text is also checked for numbers and
   claims, and SENTINEL will OCR the final video.
2. **"Show that discovery is not hardcoded."** `test_atlas_and_discovery_code_do_not_name_partners`
   searches the code for handles. Changing the style switches the selection between NOVA, LUMEN and
   ORBIT, and making NOVA unavailable selects LUMEN (`test_discovery.py`).
3. **"Why those weights?"** With 40 % fit and 20 % success, a specialist with five verified
   failures still beat a generalist with five verified passes. Moving to 30 % success lets
   evidence win, while a new specialist with no history still ranks first. Reputation was
   lowered because it correlates with success.
4. **"What if Ollama is down during the demo?"** The plan is still produced, marked
   `template_fallback`, with the reason shown. Nothing pretends to be AI output.
   `/health` shows `ollama: unreachable`.
5. **"How would you change a fact after submission?"** You can't edit it in place; the database
   guard and the 409 prevent that. `POST /api/campaigns/{id}/versions` with the changes creates
   version 2, validated again and linked to version 1, and the original stays untouched for audit.
