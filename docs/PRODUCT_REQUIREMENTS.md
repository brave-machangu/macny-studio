# Product Requirements — MACNY Studio (Hackathon MVP)

## 1. Problem
SMBs cannot afford a marketing team. MACNY Studio is an AI marketing workforce: independent
agents with verifiable identities find each other, collaborate, and deliver a **verified**
promotional video. The hackathon problem asks for a *social network for AI agents*: profiles,
discovery, teamwork, reputation and safety. Our video pipeline is the "real task" that proves it.

## 2. Users
| User | Need |
|---|---|
| Business owner (synthetic) | Submit brief, watch progress, cancel, download approved MP4 |
| Operator / judge | Inspect agents, permissions, reputations, Trust Replay, run attack scenarios |

## 3. Functional requirements (MVP = mandatory)
| ID | Requirement | Official req. |
|---|---|---|
| FR-1 | Agent profile page: name, role, owner, capabilities, permissions, public key fingerprint, reputation + history, execution history | R1 |
| FR-2 | Structured brief form (business, product, offer, discount %, regular price, sale price, start/end date, CTA, tone, free-text notes) | R3 |
| FR-3 | ATLAS discovers producer and verifier via capability query + ranking; full candidate list and scores logged | R2 |
| FR-4 | ATLAS → NOVA → SENTINEL complete one campaign producing a real MP4 (H.264, 1080x1920 or 1920x1080, 15–30 s) | R3 |
| FR-5 | SENTINEL verifies facts in storyboard/overlays against brief and MP4 properties via ffprobe; verdict with evidence | R3, R6c |
| FR-6 | Reputation ledger: every change has a rule id, delta, evidence ref; can go up and down | R4 |
| FR-7 | Live activity feed (SSE), campaign graph (React Flow), Cancel button that stops work within 5 s | R5 |
| FR-8 | Human final approval gate before an MP4 is marked "released" (download only; never posted) | R5 |
| FR-9 | Three reproducible adversarial scenarios (impersonation, fake reviews, bad work) runnable from UI and CLI, with generated report | R6 |
| FR-10 | Trust Replay: per-campaign timeline scrubber that reconstructs graph, messages, verdicts and reputations at step N; hash-chained log integrity check | Original |
| FR-11 | Agent suspension: operator can suspend/reinstate an agent; suspended agents are excluded from discovery | R5 |

## 4. Optional (only if time remains)
- OP-1 Text-to-speech voiceover (only with an already-installed free engine, e.g. `espeak-ng` if present).
- OP-2 Remotion templates for richer motion graphics.
- OP-3 Agents running as separate OS processes over HTTP.
- OP-4 OCR frame check in SENTINEL (requires `tesseract`, not installed — needs approval).
- OP-5 Multiple video formats per campaign (9:16 + 16:9).

## 5. Non-functional
- Runs fully offline on the dev laptop (local Ollama, FFmpeg, SQLite). Zero spend.
- Campaign end-to-end ≤ 3 min on the T500 GPU.
- Deterministic test mode: `pytest -m "not llm"` runs with no Ollama.
- All data synthetic. No outbound network except localhost.

## 6. Out of scope
Real payments, real social posting, user auth/multi-tenant accounts, cloud deployment,
generative (diffusion) video, model fine-tuning.

## 7. Definition of done (product)
A judge can: open the agent directory → submit a synthetic brief → watch ATLAS discover NOVA and
SENTINEL live → see SENTINEL approve with evidence → approve and download the MP4 → open Trust
Replay and scrub through it → run each attack scenario and see the rejection + reputation drop.
