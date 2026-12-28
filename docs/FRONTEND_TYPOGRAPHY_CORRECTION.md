# Frontend typography and workspace correction (2026-12-28)

This follows a product design review of the running site. The review measured undersized text
(main heading 20px, section headings 14px, about 480 text elements at 12px or smaller) and a
campaign page about 4,300 CSS pixels tall. Scope: presentation only. No backend, API, security or
event-streaming changes.

## 1. Method
- **Before:** screenshots and computed styles of 10 routes at 1440×900, 1366×768, 1280×800 and
  390×844 (100% zoom, headless Chromium), captured before any change.
- **After:** the same routes and viewports, plus each campaign tab.
- **Metrics:** computed font size of every visible text element, control heights, page height and
  horizontal overflow. The probe script is kept with the screenshots, outside the repository.
- **Independent review:** a separate reviewer subagent, read-only on source, judged the live app
  from its own screenshots and computed styles (§6).

## 2. Typography system
- **Tokens:** semantic rem tokens in `frontend/src/index.css` (`@theme`), each with its own line
  height:

  | Token | Size | Use |
  |---|---|---|
  | `text-meta` | 14px | Technical metadata, table headers, timestamps |
  | `text-label` | 15px | Form labels, status indicators |
  | `text-body` | 16px | Body, buttons, inputs, event descriptions (line height 1.6) |
  | `text-lead` | 17px | Lead paragraphs, navigation |
  | `text-sub` | 18px | Subheadings |
  | `text-section` | 22px | Section headings |
  | `text-title` | 32px | Page titles (28px under 640px) |
  | `text-metric` | 36px | Headline evidence numbers |

  Agent names in the network are 20px.
- **Class replacement:**
  - Every `text-xs`, `text-[10px]`, `text-[11px]`, `text-[12px]` and `text-[13px]` (121 uses) became
    `text-meta`. `text-sm` became `text-body`.
  - Each use was then reviewed by purpose. Event descriptions, form labels, legends, headings,
    navigation, agent names, Replay labels and Workforce names were moved up the scale.
  - Uppercase micro-labels were replaced by sentence-case subheadings.
- **No scaling tricks:** no zoom, transform or global enlargement. The fonts are still local system
  fonts, so the app works offline.

## 3. Controls
- **Buttons:** primary 48px, secondary and ghost 44px, 16px text.
- **Inputs:** 48px tall with 16px text.
- **Other controls:** navigation links 44px, tabs 48px, disclosure summaries 44px. Colour swatches
  and the add/remove buttons are 44px.

## 4. Campaign workspace
- **Header:** the business name sits with an inline status badge, followed by one line of product
  copy. A compact stepper and the elapsed timer share one row.
- **Tabs:** Overview, Agent network, Activity (with event count), Verification and Trust Replay.
  The selected tab is kept in the URL as `?tab=` and follows the WAI-ARIA tabs pattern (arrow keys,
  Home and End).
- **Overview:**
  - The portrait player with its status ribbon sits on the left.
  - One panel on the right holds three parts: the decision (approve, reject, download or stop),
    the campaign facts and timings, and the latest four decisions.
  - The file's technical identity (artifact ID, SHA-256) is behind a disclosure.
- **Verification:** the verdict, the facts table and any contradiction stay visible. OCR readings,
  the sampling plan and the integrity checks moved into one disclosure.
- **Agent network:**
  - The flow now runs top to bottom (ATLAS, producers, verifier, human), so it renders at zoom 1
    instead of being scaled down.
  - Text sizes: name 20px, role 16px, status 15px.
  - Under 768px the graph is replaced by a readable list of the same nodes.
  - Only eligible candidates appear in the discovery table. Excluded agents and the raw selection
    record are behind disclosures.
- **Copy:**
  - "Your advertisement has been approved."
  - "Approved. Ready to download."
  - "Download video"
  - "Approve advertisement"
  - Plain stage descriptions. Precise wording stays in the technical disclosures.
- **Context-sensitive actions:**
  - "Stop campaign" appears only while automated work is running.
  - It is hidden for campaigns that are awaiting a decision, approved, released, rejected or
    cancelled, even where the backend still allows a cancel.
  - Approve and reject appear only for an artifact awaiting a decision.
  - Download appears only when the backend reports `release.eligible` or `released`.
  - The backend checks are unchanged.

## 5. Trust Centre
- **Headline tiles:** the scenario report opens with tiles built only from the recorded report:
  - Approved discount **30%**.
  - Shown in the advertisement **70%**. Both figures are parsed from SENTINEL's recorded QA_FAIL
    explanation and are shown only when that text is present.
  - QUICKCUT reputation **50 → 36**.
  - Producer **QUICKCUT → NOVA**, taken from the `discovery.partner_selected` events.
- **Report layout:** the reputation table is full width. Trust Replay and the event history moved
  into tabs below the report, so the raw log is no longer the primary view.

## 6. Measurements (computed, 100% zoom)
"Before" is the state before this correction. "After" is the corrected app. Font sizes are
computed CSS pixels at 1366×768 unless stated otherwise.

| Component | Font before | Font after | Control height before | Control height after | Remaining issue |
|---|---|---|---|---|---|
| Page title (h1) | 20 | 32 (28 at 390) | – | – | – |
| Section heading (h2) | 14 | 22 | – | – | Visually hidden headings inside tab panels are 16 (not visible) |
| Subheading (h3) | 12, uppercase | 18 | – | – | – |
| Sidebar navigation | 14 | 17 (16 on the phone bar) | 32 | 44 | – |
| Body text | 14 | 16–17 | – | – | – |
| Event description | 12–13 | 16 | – | – | Event type names stay 14px monospace |
| Event agent / time | 12 / 11 | 16 / 14 | – | – | – |
| Status badge | 10–12 | 14 | – | – | – |
| Primary button | 14 | 16 | 32 | 48 | – |
| Secondary / ghost button | 14 | 16 | 32 | 44 | – |
| Form label | 12 | 15 | – | – | – |
| Form input | 14 | 16 | 34 | 48 | – |
| Tabs | – | 16 | – | 48 | – |
| Agent node name / role / status | 15 / 12 / 12, then scaled down by the graph's fit-to-width zoom (reviewer: about 0.5) | 20 / 16 / 15 at zoom 1 (reviewer measured the viewport transform scale 1) | – | – | Graph is about 860px tall at 1366 |
| Report headline value | – | 36 | – | – | – |
| Report links (Markdown, JSON) | 14 | 16 | 32 | 44 | – |

**Whole pages (1366×768):**

| Page | Page height before → after | Text elements ≤12px before → after | Text elements <14px before → after |
|---|---|---|---|
| Released campaign | 4,085 → 1,304 | 534 → 0 | 595 → 0 |
| Awaiting approval | 4,125 → 1,393 | 516 → 0 | 572 → 0 |
| Rejected campaign | 4,107 → 1,333 | 520 → 0 | 578 → 0 |
| Cancelled campaign | 2,005 → 1,077 | 79 → 0 | 86 → 0 |
| Bad-work report | 2,874 → 3,738 | 585 → 0 | 691 → 0 |
| Campaign Studio | 1,771 → 2,509 | 60 → 0 | 60 → 0 |
| Trust Centre | 1,204 → 2,006 | 70 → 0 | 70 → 0 |

- **Released campaign, all visible text:** before, 534 of 707 elements were 10–12px. After, the
  smallest is 14px (31 elements); the rest are 15–32px.
- **Above the fold:** with the video loaded, the player and its controls end at y = 700 (released)
  and 722 (awaiting) at 1366×768, and at 732 and 754 at 1280×800. Approve and Reject start at y = 381.
- **Horizontal overflow:** 0 on every captured page at 1440, 1366, 1280 and 390 px, and at 200%
  zoom (reviewer).
- **Taller pages:** Studio, Workforce, Trust Centre and the bad-work report are taller because their
  text is larger. Their content is a form, tables or a report rather than a workspace. The
  bad-work report's headline tiles now start at y = 303.


## 7. Review, regression and remaining issues
### Independent review
- **Round 1: 78/100.** The reviewer verified that no text element is under 14px on any page (there
  were 534–595 per campaign page before), that every text element passes 4.5:1 contrast, and that
  no page overflows horizontally, including at 200% zoom.
- **Round 1 P1 findings, both fixed:**
  - The stepper wrapped and pushed the player below the fold. It now stays on one row at 1280px
    and wider, and the player is capped.
  - The bad-work report put its tiles below a redundant execution card. The tiles now come
    directly under the title.
- **Round 1 P2 findings fixed:** tile alignment, 44px report links, and 44px Workforce links.
- **Round 2: 82/100.** The reviewer confirmed the P1 fixes with its own measurements. It found one
  new P1, which I caused: below 1024px the Approve button had moved about 1,100–1,400px above the
  video.
- **Fix for that P1:** the order on small screens is now decision, then video, then details.
  - At 900px, Approve is at y = 531 and the video starts at y = 666.
  - At 390px, they are at y = 612 and y = 817.
  - The reviewer did not re-inspect this last fix; I measured it myself.

### Regression (final code)
| Check | Result |
|---|---|
| `npm run typecheck` (strict) | Clean |
| `npm run lint` | Clean |
| `npm test` | 12 passed |
| `npm run build` | Clean, no chunk warning (largest chunk 303 kB) |
| Browser regression, full run (`frontend/e2e/judge-flows.mjs all`) | 21/21 passed, no unexpected console errors |
| Browser regression, campaign checks again after the last layout change | 17/17 passed |

- **Full run covered:** campaign playback, approval bound to SHA-256 with download, rejection with a
  reason, idempotent cancellation, and the three Trust Centre demonstrations run one after another.
- **Demonstration results:** impersonation 16/16, fake reviews 16/16, bad work 14/14, all
  "Defence succeeded".
- **Stop during an active stage:** the cancellation check clicks "Stop campaign" while the campaign
  is planning, so Stop is still offered while work is running.

### Still open
- **Bad-work report length:** the page is still about 3,700px tall at 1366 (6,600px at 390). The
  tiles are above the fold; the checks, reputation table and limitations follow below.
- **Producer tile:** "QUICKCUT → NOVA" wraps onto two lines.
- **Mobile tab strip:** the tabs scroll sideways with no visual cue at 390–900px.
- **1024×768:** the stepper wraps and the player controls fall just below the fold
  (video bottom at y = 819).
- **Smaller laptop player:** the player is narrower than before at 1366 (218px wide) so that it fits
  above the fold.
- **Smaller items:**
  - The Refresh button is not aligned with the title row.
  - The inner Producer/Verifier tabs do not use a roving tabindex.
  - Long cancellation reasons are clamped to three lines in the latest-decisions list.
  - Workforce agent-name links are 22px tall; the Profile link beside each is 44px.
  - The network graph is about 860px tall.
- **Not tested:** screen readers. The reviewer did not see a live campaign mid-run; the browser
  regression did.
