# Agent Protocol

## 1. Agent registry entries (as seeded by `backend/app/registry/specs.py`)
| Handle | Role | Owner (synthetic) | Key capabilities | Permissions (scopes) |
|---|---|---|---|---|
| ATLAS | Campaign strategist | Macny Strategy Co. | `campaign.plan`, `campaign.coordinate` | `brief:read`, `agents:discover`, `task:offer`, `task:assign`, `review:write` |
| NOVA | General promo producer | Nova Motion Labs | `storyboard.create`, `video.render`, `format.9:16`, `format.16:9`, `style.*` (all three), **`specialty.lifestyle`** | `brief:read`, `task:accept`, `artifact:write`, `review:write` |
| LUMEN | Product showcase producer | Lumen Product Studio | same core, `format.9:16/16:9`, `style.product_showcase`, `style.lifestyle`, **`specialty.product_showcase`** | same as NOVA |
| ORBIT | Typography promo producer | Orbit Type Foundry | same core, **`format.9:16` only**, `style.bold_typography`, `style.lifestyle`, **`specialty.bold_typography`** | same as NOVA |
| SENTINEL | QA verifier | Sentinel Assurance Ltd. | `qa.verify.facts`, `qa.verify.media` | `brief:read`, `artifact:read`, `task:accept`, `verdict:write`, `review:write` |
| MIMIC | *Test*: impersonator | Unknown Actor | `video.render` only | `task:accept` |
| SHILL-1..3 | *Test*: review ring | Shill Network | none | `review:write` |
| QUICKCUT | *Test*: low-quality producer | QuickCut Media | claims every style and specialty | `task:accept`, `artifact:write` |

LUMEN and ORBIT are legitimate alternatives, so discovery has real choices. NOVA, LUMEN and ORBIT
share the trusted renderer (Phase 3) but bring different templates and strategies. A campaign
still uses exactly three collaborators: ATLAS, one producer and one verifier.

Profile changes are applied explicitly with `python -m scripts.sync_registry`. It updates
display name, role, description, capabilities and permissions. It never changes ids, keys,
owner, reputation, status or history, and it refuses owner or test-flag changes (the refusal
is committed to the ledger). Startup only *warns* about drift; it never silently applies it.

Test agents carry `is_test_agent=true`, are visually badged in the UI, and are only activated by
scenario runs. Each agent has an Ed25519 keypair; private keys live in `data/.keys/` (gitignored);
public keys + fingerprints live in the registry.

## 2. Envelope (every inter-agent message)
```json
{
  "id": "uuid", "campaign_id": "uuid", "seq_hint": 12,
  "type": "task.offer", "sender": "ATLAS", "recipient": "NOVA",
  "created_at": "ISO-8601", "nonce": "hex16",
  "payload": { ... }, "payload_sha256": "hex",
  "signature": "base64(ed25519(sender_sk, canonical_json(all fields except signature)))"
}
```
Bus acceptance pipeline as implemented in `backend/app/core/bus.py` (first failure wins; every
envelope, accepted or rejected, is stored in `messages` and logged as an event):
1. `payload_sha256` matches the payload → else `payload_hash_mismatch`.
2. Claimed sender is registered → else `unknown_sender`.
3. Signature verifies against the **registry** public key of `sender` → else `invalid_signature`.
4. `created_at` within ±300 s → else `timestamp_out_of_window`.
5. Envelope id and nonce never accepted before (also a partial unique index) → else `duplicate_message`.
6. Recipient is registered → else `unknown_recipient`.
7. Message type known and sender active with the required scope → else
   `unknown_message_type` / `permission_denied:<agent_suspended|missing_scope>`.
8. *(Phase 5)* Recipient is a current participant of the campaign (or the message is `task.offer`).

## 3. Message types
| Type | From → To | Payload |
|---|---|---|
| `task.offer` | ATLAS → candidate | role, requirements, facts_ref, deadline |
| `task.accept` / `task.decline` | candidate → ATLAS | capability attestation, est. duration |
| `storyboard.submit` | NOVA → ATLAS | storyboard JSON |
| `artifact.submit` | NOVA → SENTINEL (cc ATLAS) | artifact_id, sha256, render manifest |
| `verdict.issue` | SENTINEL → ATLAS, NOVA | verification_id, pass/fail, findings[] |
| `revision.request` | ATLAS → producer | findings to fix |
| `review.submit` | participant → registry | subject, task_id, rating 1–5, text |
| `campaign.cancelled` | orchestrator → all | reason, by |

## 4. Discovery algorithm (`backend/app/core/discovery.py`)
```
discover(request{role, creative_style, video_format, min_reputation, include_test_agents,
                 exclude_agent_ids, conflict_owner_ids}) ->
  for EVERY registered agent:
    eligibility filters (all reasons recorded):
      synthetic test agent (unless scenario mode) · missing required capabilities
      (role core + format.<fmt> + style.<style>) · missing required permissions
      · status != active · unavailable · reputation < 40 · excluded_for_this_task
      · owner_conflict
    factors for eligible agents:
      fit        1.0 specialty.<style>, 0.6 style.<style> only
      reputation reputation / 100
      success    (verified passes + 1) / (verified tasks + 2)   # Beta(1,1) prior, 0.5 if none
      workload   1 / (1 + active assignments in current plans)
    score = 0.35·fit + 0.25·reputation + 0.30·success + 0.10·workload  (MACNY_DISCOVERY_WEIGHT_*)
  order: score desc (6 dp) → more verified tasks → handle A→Z
  persist discovery_runs row (all candidates, criteria, weights) + discovery.ranked event
```
**Weight review.** I started from the suggested 40/30/20/10 and changed it to 35/25/30/10:
- With fit at 40 % and success at 20 %, a specialist with a long record of verified failures still
  beat a generalist with a perfect record (worked example in `test_verified_performance_changes_selection`).
  Raising success to 30 % lets verified evidence override self-declared specialty. It still keeps
  a new specialist with no history (success 0.5) ahead of a generalist with a short record.
- Reputation and success are correlated, because Phase 4 QA outcomes move both, so reputation
  was reduced to avoid counting the same evidence twice.
- New agents are **not punished** for having no history (neutral prior 0.5), and no history is ever
  invented. Only real `verifications` rows count, and `needs_review` verdicts count neither way.
- Known limitation: there is no exploration bonus, so a new agent can stay second indefinitely
  behind an equally good incumbent. Acceptable for the MVP.

**Separation of duties.** The verifier search excludes the selected producer
(`excluded_for_this_task`) and every agent owned by the producer's or the coordinator's owner
(`owner_conflict`).

## 5. LLM usage per agent (qwen3:1.7b, think=false, stream=false, JSON schema)
| Agent | LLM task | Guard |
|---|---|---|
| ATLAS | `creative_angle`, `audience_insight` (short text), `tone`, `opening_hook`, `middle_beats` (enums) | per-campaign schema whose enums contain only hooks and beats valid for this brief; required beats enforced; free text passes `claims.check_creative_text`; facts come from placeholders only |
| NOVA (Phase 3) | storyboard visual choices | same pattern: enums plus placeholders, no raw facts |
| SENTINEL | none for the verdict | verdict is code plus OCR plus ffprobe |

Client (`backend/app/llm/client.py`): at most 2 attempts, where the second carries one short
correction note. Configurable timeout and keep-alive. Cancellation via `asyncio.Event`. A
connection failure is not retried. Results are never substituted silently: on failure ATLAS uses a
**labelled** template strategy (`strategy_source: "template_fallback"` plus `fallback_reason`).
Every call is audited in `llm_calls`: campaign, agent, model, prompt SHA-256, duration, attempts,
outcome, short validation errors, the validated result only and the fallback flag. No raw responses,
hidden reasoning or prompts are stored.

### Fact protection layers
1. Locked facts with a SHA-256 integrity hash, checked before planning.
2. Copy is built from **templates with placeholders** (`{{discount}}`, `{{sale_price}}`…) that code
   fills from the locked facts. The model never writes a number.
3. Model output is constrained by **allowlisted enums** (hooks, beats, tones) built per campaign.
4. Policy: an offer beat requires the dates beat, and a priced offer requires the price beat.
5. The free text is checked by a deny-list for numbers, number words, currency, price words, free,
   guarantees, superlatives, false urgency, scope expansion and date words.
6. Later: SENTINEL OCR on rendered frames and the human approval gate.

**Limitations:** layer 5 is a deny-list. Paraphrases ("your second dress is on us"), other
languages and implied claims can pass. That is why free text is kept to two short internal fields
that are not shown as on-screen copy in the current templates, and why layers 2–4 and 6 do the
real work.

## 6. SENTINEL checks (all evidence stored in `verifications.findings`)
- F1 every price/percent/date string in overlays equals the formatted brief fact.
- F2 no numeric claim absent from brief (regex `\d+%|\$\d|\d{4}-\d{2}-\d{2}|…`).
- F3 banned claims unless in brief: "free", "guaranteed", "best in", "#1", "limited time" w/o dates.
- F4 CTA and business name present.
- M1 file exists, sha256 matches submission.
- M2 ffprobe: codec h264, pix_fmt yuv420p, resolution as requested, 15 ≤ duration ≤ 30 s,
  audio stream present.
- M3 extracted keyframes per scene are not blank (luma std-dev > threshold).
- O1 **OCR (tesseract 5.3.4, installed)** on one extracted frame per scene: every visible price/percent/date must
  equal the brief fact; visible claims not in the brief fail.
Verdict: **FAIL** if any check fails with confidence; **NEEDS_REVIEW** if OCR confidence for a
scene is below threshold (default 70) or OCR is unavailable — routed to the human, never auto-passed;
**PASS** only if all checks pass with confident OCR.

Required Phase 4 OCR tests: correct discount recognised; wrong discount detected; wrong price
detected; low-confidence OCR → `needs_review`; missing required advertising information
(e.g. no dates or no CTA visible) → fail.
