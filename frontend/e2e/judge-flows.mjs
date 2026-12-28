// OPTIONAL real-browser check of the judge flows (not part of `npm test`, not a dependency).
// Needs the backend on :8000 and `npm run dev` on :5173, plus a Playwright Chromium:
//   npm i --no-save playwright && npx playwright install chromium
//   node e2e/judge-flows.mjs <screenshot dir> campaign|trust|all
// It creates real campaigns and scenario runs in your local database (synthetic data only).
// The campaign part deliberately triggers one 422 validation error, which Chromium logs to the console.
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = "http://127.0.0.1:5173";
const out = process.argv[2] ?? "shots";
const part = process.argv[3] ?? "all";
fs.mkdirSync(out, { recursive: true });
const results = [];
const t0 = Date.now();
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0)}s]`, ...a);
function record(n, name, ok, detail = "") {
  results.push({ n, name, ok, detail });
  log(ok ? "PASS" : "FAIL", n, name, detail);
}

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
const page = await ctx.newPage();
const consoleErrors = [];
page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
page.on("pageerror", (e) => consoleErrors.push(String(e)));
const shot = (name, full = true) => page.screenshot({ path: `${out}/${name}.png`, fullPage: full });

async function newCampaign(style) {
  await page.goto(`${BASE}/`);
  await page.getByRole("button", { name: "Load Macny Fashion demo" }).click();
  if (style) {
    await page.getByText("Optional: location, website and creative settings").click(); // collapsed by default
    await page.locator("#creative_style").selectOption(style);
  }
  await page.getByRole("button", { name: "Submit brief and lock facts" }).click();
  await page.getByRole("heading", { name: "Review locked facts" }).waitFor();
  await page.getByRole("button", { name: "Start autonomous execution" }).click();
  await page.waitForURL(/\/campaigns\/[0-9a-f-]+$/);
  return page.url().split("/").pop();
}
async function waitStatus(cid, pred, timeoutMs) {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const s = await (await page.request.get(`${BASE}/api/campaigns/${cid}/status`)).json();
    if (pred(s)) return s;
    if (Date.now() > end) throw new Error(`timeout; status ${s.status}`);
    await page.waitForTimeout(1000);
  }
}
const tab = (name) => page.getByRole("tab", { name: new RegExp(`^${name}`) }).click();
const eventCount = async () => Number((await page.getByText(/^\d+ events? · newest first$/).textContent()).split(" ")[0]);

if (part === "campaign" || part === "all") {
  // 1 startup
  await page.goto(`${BASE}/`);
  await page.getByRole("heading", { name: "Campaign Studio" }).waitFor();
  record(1, "Application startup", true, await page.title());
  await shot("01-studio-empty", false);

  // 2 demo brief
  await page.getByRole("button", { name: "Load Macny Fashion demo" }).click();
  const vals = {
    business: await page.locator("#business_name").inputValue(),
    discount: await page.locator("#discount_percent").inputValue(),
    start: await page.locator("#start_date").inputValue(),
    cta: await page.locator("#call_to_action").inputValue(),
  };
  record(2, "Demo brief population", vals.business === "Macny Fashion" && vals.discount === "30" && vals.start === "2027-01-08" && vals.cta === "Shop this Friday", JSON.stringify(vals));
  await shot("02-studio-demo-loaded");

  // validation error path (server-side 422 rendered per field)
  await page.locator("#business_name").fill("X");
  await page.getByRole("button", { name: "Submit brief and lock facts" }).click();
  await page.getByText("String should have at least 2 characters").waitFor({ timeout: 5000 });
  record("2b", "Validation errors shown per field (real 422)", true);
  await page.locator("#business_name").fill("Macny Fashion");

  // 3 create
  await page.getByRole("button", { name: "Submit brief and lock facts" }).click();
  await page.getByRole("heading", { name: "Review locked facts" }).waitFor();
  const claims = await page.getByText("30% off Summer dresses").count();
  record(3, "Campaign creation + locked facts review", claims > 0);
  await shot("03-facts-review");

  // 4 execution
  await page.getByRole("button", { name: "Start autonomous execution" }).click();
  await page.waitForURL(/\/campaigns\/[0-9a-f-]+$/);
  const cid = page.url().split("/").pop();
  record(4, "Actual execution started (/run) and navigated", true, cid);

  // 5 live events
  await page.getByText("Live stream connected").waitFor({ timeout: 15000 });
  await tab("Activity");
  await waitStatus(cid, (s) => ["rendering", "verifying", "awaiting_verification"].includes(s.status), 120000);
  await page.waitForTimeout(1500);
  const live1 = await eventCount();
  record(5, "Live event rendering over SSE", live1 > 10, `${live1} events while ${(await waitStatus(cid, () => true, 1)).status}`);
  await shot("05-live-running");

  // 6 refresh during execution
  await page.reload();
  await page.getByText(/events? · newest first/).waitFor();
  await page.waitForTimeout(2000);
  const afterReload = await eventCount();
  record(6, "Browser refresh reconstructs state", afterReload >= live1, `${live1} before, ${afterReload} after reload`);

  // wait for human gate
  const st = await waitStatus(cid, (s) => s.resting, 300000);
  await page.waitForTimeout(2500);
  // 7 producer selection
  await tab("Agent network");
  await page.locator("section[aria-label='Live agent network']").screenshot({ path: `${out}/06-network.png` });
  await page.locator("section[aria-label='Autonomous discovery']").screenshot({ path: `${out}/06b-discovery.png` });
  const selectedText = await page.locator("text=Selected:").first().textContent();
  const discoveryRows = await page.locator('table:has(caption:text("Discovery ranking")) tbody tr').count();
  record(7, "Producer selection (discovery panel)", selectedText.includes(st.partners.producer.handle) && discoveryRows >= 3, `${selectedText.trim()}; ${discoveryRows} candidates`);
  // 8 evidence
  await tab("Verification");
  await page.locator("section[aria-label='Verification evidence']").screenshot({ path: `${out}/08-evidence.png` });
  const factRows = await page.locator('table:has(caption:text("Required facts")) tbody tr').count();
  const sampled = await page.getByText(/Sampled frames, not every frame/).count();
  record(8, "Verification evidence displayed", st.verification && factRows >= 8 && sampled === 1, `verdict ${st.verification?.verdict}, ${factRows} fact rows`);
  // 9 video playback
  await tab("Overview");
  const v = page.locator("video");
  await v.evaluate((el) => new Promise((r) => (el.readyState >= 1 ? r() : el.addEventListener("loadedmetadata", r, { once: true }))));
  const meta = await v.evaluate(async (el) => {
    el.muted = true;
    await el.play().catch(() => undefined);
    await new Promise((r) => setTimeout(r, 1200));
    el.pause();
    return { w: el.videoWidth, h: el.videoHeight, d: el.duration, t: el.currentTime, box: [el.clientWidth, el.clientHeight] };
  });
  record(9, "Video playback (actual artifact)", meta.w === 720 && meta.h === 1280 && Math.abs(meta.d - 15) < 0.2 && meta.t > 0.5, JSON.stringify(meta));
  await shot("07-awaiting-approval");

  // 10 approval
  if (st.status === "verified") {
    await page.getByRole("button", { name: "Approve advertisement" }).click();
    await page.getByText(/Approved\. Ready to download/).waitFor({ timeout: 15000 });
    const dl = page.getByRole("link", { name: "Download video" });
    await dl.waitFor({ timeout: 10000 });
    const href = await dl.getAttribute("href");
    const res = await page.request.get(`${BASE}${href}`);
    const body = await res.body();
    const final = await waitStatus(cid, (s) => s.status === "released", 10000);
    record(10, "Human approval bound to sha256 + download", res.status() === 200 && body.length > 100000 && final.release.released, `release ${res.status()}, ${body.length} bytes, status ${final.status}`);
    await page.reload();
    await page.getByText("Released").first().waitFor();
    await shot("09-released");
  } else {
    record(10, "Human approval", false, `not verified: ${st.status}`);
  }
  // Replay controls
  await tab("Trust Replay");
  await page.getByRole("button", { name: "Previous decision" }).click();
  const replayPos = await page.getByText(/^Event \d+ of \d+/).textContent();
  record("10b", "Trust Replay navigation", /Event \d+ of \d+/.test(replayPos), replayPos);
  await page.locator("section[aria-label='Trust Replay']").screenshot({ path: `${out}/10-replay.png` });

  // 11 rejection
  const cid2 = await newCampaign("product_showcase");
  const st2 = await waitStatus(cid2, (s) => s.resting, 300000);
  await page.waitForTimeout(1500);
  if (st2.status === "verified") {
    await page.getByRole("button", { name: "Reject", exact: true }).click();
    await page.locator("#reject-reason").fill("Brand colour too saturated for the summer range");
    await page.getByRole("button", { name: "Confirm rejection" }).click();
    await page.getByText(/Rejected\. Your reason has been recorded/).waitFor({ timeout: 15000 });
    const s = await waitStatus(cid2, () => true, 1);
    record(11, "Human rejection with reason", s.status === "human_rejected", `producer ${st2.partners.producer.handle}, status ${s.status}`);
    await shot("11-rejected", false);
  } else record(11, "Human rejection", false, st2.status);

  // 12 cancellation (+ idempotency)
  const cid3 = await newCampaign("bold_typography");
  await page.getByRole("button", { name: "Stop campaign" }).click();
  await page.getByRole("button", { name: "Yes, stop" }).click();
  await page.getByText(/Cancelled \(was |Already cancelled/).waitFor({ timeout: 20000 });
  const s3 = await waitStatus(cid3, (s) => s.status === "cancelled", 20000);
  const again = await (await page.request.post(`${BASE}/api/campaigns/${cid3}/cancel`, { data: { reason: "repeat" } })).json();
  record(12, "Cancellation (idempotent)", s3.status === "cancelled" && again.already_cancelled === true, `stage ${s3.stage}; repeat already_cancelled=${again.already_cancelled}`);
  await shot("12-cancelled", false);

  // 13 agent profiles + 17 reputation history
  await page.goto(`${BASE}/agents`);
  await page.getByRole("heading", { name: "Synthetic scenario agents" }).waitFor();
  const prod = await page.locator('table:has(caption:text("Production agents")) tbody tr').count();
  const syn = await page.locator('table:has(caption:text("Synthetic scenario agents")) tbody tr').count();
  const privateKey = (await page.content()).includes("PRIVATE KEY");
  record(13, "Agent directory and profiles", prod === 5 && syn === 5 && !privateKey, `${prod} production, ${syn} synthetic, private key text present: ${privateKey}`);
  await shot("13-workforce");
  await page.goto(`${BASE}/agents/NOVA`);
  await page.getByRole("heading", { name: "Reputation ledger" }).waitFor();
  const ledgerRows = await page.locator('table:has(caption:text("Reputation ledger")) tbody tr').count();
  const chart = await page.locator("figure svg[role=img]").getAttribute("aria-label");
  record(17, "Reputation history (ledger + chart)", ledgerRows >= 1 && /Score from/.test(chart), `${ledgerRows} ledger rows; chart: ${chart}`);
  await shot("17-agent-nova");
}

if (part === "trust" || part === "all") {
  const scenarios = [
    [14, "impersonation", "Impersonation"],
    [15, "fake_reviews", "Fake reviews"],
    [16, "bad_work", "Bad work"],
  ];
  for (const [n, name, title] of scenarios) {
    await page.goto(`${BASE}/trust`);
    await page.getByRole("heading", { name: "Trust Centre" }).waitFor();
    if (n === 14) await shot("14a-trust-centre");
    const section = page.locator(`section[aria-label^="${n - 13}. ${title}"]`);
    await section.getByRole("button", { name: "Run" }).click();
    await page.waitForURL(/\/trust\/runs\//);
    const runId = page.url().split("/").pop();
    // overlap prevention in the UI
    await page.goto(`${BASE}/trust`);
    await page.getByText("A demonstration is running").waitFor({ timeout: 10000 });
    const disabled = await page.locator('section button:has-text("Run")').evaluateAll((bs) => bs.every((b) => b.disabled));
    await page.goto(`${BASE}/trust/runs/${runId}`);
    await page.getByText(/Running in an isolated sandbox/).waitFor({ timeout: 10000 });
    if (n === 16) await shot("16a-bad-work-running", false);
    await page.getByRole("heading", { name: "Checks against stored evidence" }).waitFor({ timeout: 400000 });
    await page.waitForTimeout(1000);
    const run = await (await page.request.get(`${BASE}/api/scenarios/runs/${runId}`)).json();
    const badge = await page.locator("h1 span span").last().textContent();
    const md = await page.request.get(`${BASE}/api/scenarios/runs/${runId}/report?format=md`);
    const expectedBadge = run.result === "pass" ? "Defence succeeded" : run.result === "fail" ? "Defence failed" : "Inconclusive evidence";
    record(n, `${title} demonstration`, run.status === "completed" && badge.includes(expectedBadge) && disabled, `result=${run.result} checks ${run.checks?.passed}/${run.checks?.total} in ${(run.duration_ms / 1000).toFixed(1)} s; UI badge "${badge}"; other Run buttons disabled while running: ${disabled}; markdown ${md.status()}`);
    if (n === 16) record(18, "Scenario reports (JSON view + Markdown link)", md.status() === 200 && (await md.text()).includes("#"), `md ${md.status()}`);
    await shot(`${n}-${name}-report`);
  }
}

const unexpected = consoleErrors.filter((e) => !e.includes("status of 422")); // the 422 is triggered on purpose in step 2b
record("console", "No unexpected browser console errors", unexpected.length === 0, unexpected.slice(0, 5).join(" | "));
fs.writeFileSync(`${out}/results-${part}.json`, JSON.stringify(results, null, 2));
await browser.close();
const failed = results.filter((r) => !r.ok);
log(`${results.length - failed.length}/${results.length} passed`);
process.exit(failed.length ? 1 : 0);
