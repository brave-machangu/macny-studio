# Frontend independent review (Phase 7 follow-up, 2026-12-28)

## How the review was done
- **Reviewer independence:** a separate reviewer subagent did the review. It did not write
  the UI and was told not to trust the implementer's docs. It had read-only access to the
  source and judged rendered pages first.
- **Running app:** the reviewer used the release candidate's isolated database. The original
  development repository and database were not touched.
- **Browser:** headless Chromium (Playwright, installed only in a temporary folder outside the
  repository).
- **Viewports:** 1440×900, 1366×768, 390×844, 820×1180 and 1024×768, plus 200 % zoom
  (720×450 at DPR 2).
- **States captured:**
  - Studio empty, demo loaded and validation error.
  - A live campaign: planning, rendering, verifying and awaiting approval.
  - Released, rejected and cancelled campaigns.
  - Workforce and agent profiles.
  - Trust Centre and the three scenario reports, plus bad_work while running.
  - Loading, backend-down and 404 states.
- **Round 1, before** (`findings-before.md`): review of commit 8591df8.
- **Round 2, after** (`findings-after.md`): the same reviewer re-inspected the corrected app
  with the same file names and viewports. The main agent then fixed what round 2 found and
  verified those last fixes itself, by measurement and screenshots (§4). The reviewer did not
  inspect that final step.
- **Not tested:** a screen reader. Live reassignment on a campaign page was not captured; it
  only occurs inside scenario sandboxes.

The review screenshots and full reviewer reports are kept outside the repository (see §7).

## 1. Original assessment (46 / 100)
**Reviewer's summary:** the UI is honest and restrained, with no gradients, emoji or fake
statistics, and the SSE hook is solid. But it "reads as a generic admin console": every page
is a stack of identical cards, and the video and the verdict are never the hero.

| Category | Max | Before | After |
|---|---|---|---|
| Visual hierarchy and composition | 15 | 7 | 11 |
| Typography and spacing | 10 | 5 | 7 |
| Product identity and originality | 10 | 4 | 6 |
| Campaign creation experience | 10 | 5 | 8 |
| Live agent visualization | 15 | 6 | 11 |
| Trust Centre and evidence presentation | 15 | 7 | 11 |
| Video production experience | 10 | 5 | 8 |
| Responsiveness and accessibility | 10 | 4 | 6 |
| Frontend engineering quality | 5 | 3 | 4 |
| **Total** | 100 | **46** | **72** |

The "after" column is the reviewer's round-2 score, from before the final fixes in §4. Those
final fixes were not re-scored. These are internal design scores, separate from Dumroo's
judging rubric.

## 2. Evidence-backed findings (round 1)
**P0: broken or misleading judging experience**

| ID | Finding | Evidence |
|---|---|---|
| F1 | At 1366×768 the video and Approve/Reject sat about 1000 px down, below the network and feed | `1366x768-awaiting-approval*.png` |
| F2 | The network was scaled to about 0.5 by `fitView`: 5–6 px node text, Human node clipped | `1366x768-live-*-network.png` |
| F3 | Six routes overflowed horizontally at 390 px (477–655 px) and four at 820 px; grids had no single-column base | `390x844-*.png` |
| F4 | The network showed untrue states | `1366x768-workspace-cancelled.png`, `-rejected.png`, `-live-rendering-network.png` |
| F5 | The stepper was blank for rejected and cancelled campaigns | `1366x768-workspace-{cancelled,rejected}.png` |
| F6 | The bad-work report had no outcome story ("70 %" only inside a check label, the replacement producer only in a raw list) | `1440x900-report-badwork-full.png` |
| F7 | A long JSON value crushed the impersonation checks table | `1440x900-report-impersonation-full.png` |

The untrue states under F4 were:
- ATLAS showed "Working" in a cancelled campaign.
- A submit edge was drawn while the producer was still rendering.
- A solid verdict edge appeared in a cancelled campaign.
- A human rejection was labelled "Failed".

**P1: substantial problems**

| ID | Finding |
|---|---|
| F8 | Video capped at 315 px with a black poster; full SHA at primary weight; preview vs deliverable shown only by a badge |
| F9 | Reassignment is never visible in a network; the scenario page has no network |
| F10 | Tab walked into 10 React Flow elements inside `role="img"`; no skip link |
| F11 | Studio: demo button secondary and buried, Submit below the fold, about 17 equal-weight fields |
| F12 | Reports read like a test log; red penalty numbers inside a successful defence |
| F13 | Feed showed unclamped 15-line explanations |
| F14 | Backend down showed "HTTP 502" with no retry |
| F15 | Faint text at 2.76:1; sidebar footer at 2.53:1; no reduced-motion rule |
| F16 | Workforce: fingerprints in the widest column, every agent "active" in green, "Qa verifier", "(synthetic) (synthetic)" |
| F17 | One 604 kB bundle (build warning) |

P2 findings F18–F24 are in `findings-before.md`.

## 3. Changes made (round 1)
All changes are presentation only: no backend, API or dependency changes, and no new
features.

- **F1 / F8, video first:** when a video exists, "Advertisement" is the first section, with
  approve, reject and download beside the player.
  - The player shows a real frame. It seeks to about 1.5 s on load and returns to 0 on first
    play.
  - A ribbon above it states its status: *Approved deliverable*, *Verified preview · awaiting
    your approval*, *Preview · failed verification*, and so on.
  - The artifact ID and SHA-256 moved into a "Technical details" disclosure; a short
    fingerprint stays visible.
- **F2 / F4 / F10, the network:**
  - Selected producers are drawn in full; the other eligible ones collapse into one muted
    "N more eligible" node.
  - Nodes are 230 px wide with 12–15 px text, in a full-width row, at zoom 0.45–1.
  - When the campaign has ended, states settle (`settleState`): nothing shows "Working" after
    a cancel.
  - The producer→verifier edge is drawn solid only after `artifact.submitted`; the verdict
    edge only after `verification.completed` (`flowFacts`).
  - The Human node shows "Rejected" (amber), not "Failed".
  - A legend explains the line styles.
  - Nodes and edges are out of the Tab order; the canvas is `aria-hidden`, with a
    screen-reader text summary instead.
- **F5, stepper:** cancelled, rejected and failed campaigns show the steps the recorded events
  reached (`reachedPosition`), then a closing pill such as "Cancelled during planning" or
  "Rejected by human".
- **F6 / F7 / F12, scenario report:**
  - An **Outcome** panel built only from report fields:
    - the result;
    - each penalty's recorded explanation, verbatim (bad work: "FAIL (incorrect_facts): shows
      70% (percent) but approved is 30%…");
    - the producer selections from `discovery.partner_selected` events ("QUICKCUT → NOVA,
      reassigned once");
    - reputation before → after ("QUICKCUT 50 → 36").
  - On bad work it adds: "The bad advertisement failed verification. That failure is the
    defence working, not a fault."
  - Penalties use neutral colours when the defence passed.
  - The checks table wraps long values and shows each value once.
  - The title comes from the report.
  - Participants and evidence identifiers moved into a disclosure.
- **F11, Studio:**
  - A three-step "how it works" strip.
  - A primary "Load Macny Fashion demo" callout while the form is empty.
  - Location, website and creative settings collapsed under "Optional…".
  - A sticky submit bar that says what happens next.
- **F3, mobile:** `grid-cols-1` on every multi-column grid; long values wrap; the React Flow
  container clips its overflow.
- **F13–F18, smaller fixes:**
  - Feed explanations clamped to 3 lines.
  - Proxy 502/503/504 now says "The local API on port 8000 is not reachable. Start uvicorn,
    then retry", with a Retry button.
  - `faint` token changed to #736d64 (4.7:1 on the canvas, 5.1:1 on white); sidebar text
    changed to stone-400 (7.7:1).
  - A `prefers-reduced-motion` rule, and tabular figures in tables.
  - The local font stack prefers Segoe/Ubuntu Sans/Noto over the wide DejaVu fallback. No
    remote fonts.
  - Workforce: a capabilities column, a "⚑ Test agent" text tag (not colour alone), a neutral
    status badge, "QA" casing, no duplicated "(synthetic)".
  - Lazy-loaded routes: largest chunk 300 kB (was 604 kB); the build warning is gone.
  - The elapsed clock ticks in its own component.
  - A skip link and a Replay focus ring.

## 4. Before-and-after, and the final round
The reviewer's round-2 verdict was **72 / 100**. It confirmed F1, F2, F4–F7, F10, F11 and
F13–F17 fixed, F3 partly fixed, and found new problems that the round-1 changes caused (N1–N9).

The main agent then fixed these:

| Item | Problem | Fix |
|---|---|---|
| N1 (P1) | Page jumped when the video row mounted mid-run | `overflow-anchor: none` on `<main>` |
| N2 (P1) | Player taller than a 768 px screen | Height `clamp(320px, 100vh − 340px, 640px)`. Measured: video bottom at 734 px of 768 at 1366×768, and 866 of 900 at 1440×900 |
| F3 leftover | Unbroken discovery explanation | `overflow-wrap: anywhere`. Measured: **no horizontal overflow** on any captured page at 390, 820, 1366 or 1440 |
| N3, N4, N5, N6, N8, N9 | See `findings-after.md` | Ribbon moved above the frame; legend explains animated dashes; wider network columns; one "Recorded value" column; first-frame seek per artifact; space above the sticky bar |
| **New P0 found in this round** | React Flow nodes could become invisible after a status refresh | See below |

**The new P0:** the graph is rebuilt on every status refresh, and React Flow hides a rebuilt
node until it has been measured again. With no `onNodesChange`, the measurement was never
stored, so nodes could stay hidden. The full-page and laptop captures of the rejected campaign
showed an empty canvas. Fixed with `useNodesState`, which carries `measured` across rebuilds.
Verified: 0 hidden nodes in each of 8 one-second samples on the rejected, released and
cancelled campaigns (`after-final/1366x768-network-*.png`).

## 5. Deferred (not done before the freeze)
- **F9:** no agent network on the scenario run page. The Outcome panel states the reassignment
  in text instead.
- **N7:** a rejected campaign still offers "Stop campaign", because the backend lists `cancel`
  in `next_actions`. The rejection reason is shown in the feed and in Replay, not in the
  control panel.
- **F19–F24:**
  - non-idle `stream.end` handling;
  - a `ButtonLink` primitive;
  - ▲/▼ markers on the chart;
  - distinguishable campaign rows;
  - collapsed ineligible discovery rows.
- **Agent visual identity** (monograms, role icons) and a phase strip on the running scenario
  page.
- **Touch targets:** about 36 controls on Studio are under 44 px at 390 px.

## 6. Outstanding usability risks
- **Generic layout:** the product still reads partly as a card-and-table console. The reviewer
  scored identity 6/10.
- **Reassignment:** judges see the QUICKCUT → NOVA reassignment as text, not as a moving graph.
- **Header race:** the reviewer saw the header lag the API ("Planning" while the API said
  "rendering") in captures. This may be a capture race; it was not reproduced or fixed.
- **Not tested:** screen readers.

## 7. Verification of the final state
| Check | Result |
|---|---|
| `npm run typecheck` | clean |
| `npm run lint` | clean |
| `npm test` | 12 passed (3 new tests for the terminal-state helpers) |
| `npm run build` | clean, no chunk-size warning |
| Real-browser regression (`frontend/e2e/judge-flows.mjs`), 20 functional checks | 20 of 20 passed, no unexpected console errors (impersonation 39.9 s, fake reviews 40.8 s, bad work 77.2 s, run one after another) |

The regression caught two problems in earlier rounds, both fixed:
- The cancel confirmation vanished once Stop was no longer offered.
- The test needed to open the new "Optional…" disclosure to set the creative style.

Review artifacts, kept outside the repository:
- Screenshots: `before/` (135), `after/`, `after-final/`.
- Reviewer reports: `findings-before.md`, `findings-after.md`.
- Probe scripts.

They are in a local audit folder next to the repository and are not committed.
