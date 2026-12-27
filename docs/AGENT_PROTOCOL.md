# Agent Protocol

## 1. Agent registry entries
| Handle | Role | Owner (synthetic) | Capabilities | Permissions (scopes) |
|---|---|---|---|---|
| ATLAS | Campaign strategist | Macny Strategy Co. | `campaign.plan`, `campaign.coordinate` | `brief:read`, `agents:discover`, `task:offer`, `task:assign`, `review:write` |
| NOVA | Video producer | Nova Motion Labs | `storyboard.create`, `video.render` (9:16, 16:9) | `brief:read`, `task:accept`, `artifact:write`, `review:write` |
| SENTINEL | QA verifier | Sentinel Assurance Ltd. | `qa.verify.facts`, `qa.verify.media` | `brief:read`, `artifact:read`, `verdict:write`, `review:write` |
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
Bus acceptance pipeline (deterministic, in order; any failure → reject + `security.incident` event):
1. Sender exists and is not suspended.
2. Signature verifies against **registry** public key of `sender` (not a key in the message).
3. Nonce unused (replay protection) and `created_at` within ±5 min.
4. `policy.allow(sender, action_for(type), resource)`.
5. Recipient is a current participant of the campaign (or the message is `task.offer`).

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
Verdict = PASS iff all checks pass.
