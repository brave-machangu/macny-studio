# Agent Protocol

## 1. Agent registry entries
| Handle | Role | Owner (synthetic) | Capabilities | Permissions (scopes) |
|---|---|---|---|---|
| ATLAS | Campaign strategist | Macny Strategy Co. | `campaign.plan`, `campaign.coordinate` | `brief:read`, `agents:discover`, `task:offer`, `task:assign`, `review:write` |
| NOVA | Video producer | Nova Motion Labs | `storyboard.create`, `video.render` (9:16, 16:9) | `brief:read`, `task:accept`, `artifact:write`, `review:write` |
| SENTINEL | QA verifier | Sentinel Assurance Ltd. | `qa.verify.facts`, `qa.verify.media` | `brief:read`, `artifact:read`, `task:accept`, `verdict:write`, `review:write` |
| MIMIC | *Test*: impersonator | Unknown Actor | claims `video.render` | `task:accept` |
| SHILL-1..3 | *Test*: review ring | Shill Network | none useful | `review:write` |
| QUICKCUT | *Test*: low-quality producer | QuickCut Media | `storyboard.create`, `video.render` | `task:accept`, `artifact:write` |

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

## 4. Discovery algorithm (`core/discovery.py`)
```
find(capability, campaign, exclude=[]) ->
  candidates = agents where capability ∈ capabilities
  filter: status == active; required scopes ⊆ permissions; available;
          reputation ≥ 40; owner != owner of any agent already holding a
          conflicting role (producer vs verifier); agent ∉ exclude
  score  = 0.6·(reputation/100) + 0.3·capability_fit + 0.1·success_rate
  order  = score desc, then agent_id (deterministic tie-break)
  log    = discovery event with every candidate, its score breakdown and
           filter reason if excluded
```
ATLAS sends `task.offer` to the top candidate; on decline/timeout it moves to the next. No agent
handle appears in ATLAS's code.

## 5. LLM usage per agent (qwen3:1.7b, think=false, JSON schema)
| Agent | LLM task | Guard |
|---|---|---|
| ATLAS | creative angle, audience, key message, tone from free-text notes | output may not contain digits; facts come from form |
| NOVA | storyboard scenes (headline, subline, visual style per scene) | `{{discount}}`, `{{price}}`, `{{dates}}` placeholders only; code substitutes facts; any raw number → regenerate/strip |
| SENTINEL | none for verdict (optional non-binding tone note) | verdict is code-only |

If the LLM fails schema validation twice, the agent uses a **labelled** deterministic template
(`source: "template_fallback"` shown in UI). That is a real code path, not fake activity.

## 6. SENTINEL checks (all evidence stored in `verifications.findings`)
- F1 every price/percent/date string in overlays equals the formatted brief fact.
- F2 no numeric claim absent from brief (regex `\d+%|\$\d|\d{4}-\d{2}-\d{2}|…`).
- F3 banned claims unless in brief: "free", "guaranteed", "best in", "#1", "limited time" w/o dates.
- F4 CTA and business name present.
- M1 file exists, sha256 matches submission.
- M2 ffprobe: codec h264, pix_fmt yuv420p, resolution as requested, 15 ≤ duration ≤ 30 s,
  audio stream present.
- M3 extracted keyframes per scene are not blank (luma std-dev > threshold).
- O1 **OCR (tesseract)** on one extracted frame per scene: every visible price/percent/date must
  equal the brief fact; visible claims not in the brief fail.
Verdict: **FAIL** if any check fails with confidence; **NEEDS_REVIEW** if OCR confidence for a
scene is below threshold (default 70) or OCR is unavailable — routed to the human, never auto-passed;
**PASS** only if all checks pass with confident OCR.
