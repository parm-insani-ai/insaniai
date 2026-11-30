// End-to-end smoke test of the running app, in a real browser.
//
// Needs the three processes running against an EMPTY database (API on 8000,
// worker, web on 3000) and Playwright:  npm install playwright && npx playwright install chromium
//   node scripts/e2e_smoke.js
//
// It creates the first admin, loads the MOCK dataset through the agents,
// checks evidence is shown, exercises the approval gate, generates and ranks
// opportunities, and confirms outreach is refused without consent. It uses
// no live data source and no AI key.
const { chromium } = require("playwright");
const WEB = process.env.WEB_URL || "http://localhost:3000";

const step = (name) => console.log("ok  " + name);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1360, height: 860 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const nav = async (label) => {
    await page.click(`nav >> text="${label}"`);
    await page.getByRole("heading", { name: label, exact: true }).waitFor();
  };
  const runsFinished = (n) =>
    page.waitForFunction(
      (count) => {
        const rows = [...document.querySelectorAll("tbody tr")];
        return rows.length >= count && rows.slice(0, count).every((r) => /succeeded|blocked awaiting approval/.test(r.textContent));
      },
      n,
      { timeout: 120000 },
    );

  await page.goto(WEB + "/login");
  await page.getByText("First-time setup").waitFor({ timeout: 15000 });
  await page.fill("[name=organization_name]", "Smoke Test Org");
  await page.fill("[name=name]", "Smoke Admin");
  await page.fill("[name=email]", "smoke@insani-test.com");
  await page.fill("[name=password]", "smoke-test-password-1");
  await page.click('button:has-text("Create administrator")');
  await page.getByRole("heading", { name: "Overview" }).waitFor();
  step("first-time setup and sign-in");

  await nav("Agents");
  for (const name of ["discovery dev", "discovery biz"]) {
    const card = page.locator(`.card:has(div.font-semibold:text-is("${name}"))`);
    await card.locator("select").selectOption("mock");
    await card.locator('button:has-text("Queue run")').click();
  }
  await page.locator('.card:has(div.font-semibold:text-is("diagnostic")) >> button:has-text("Queue run")').click();
  await runsFinished(3);
  step("agents ran (mock discovery x2, diagnostic waiting for approval)");

  await nav("Developments");
  await page.locator("tbody tr").first().click();
  await page.getByRole("heading", { name: "Evidence" }).waitFor();
  await page.locator("aside .break-all").first().waitFor();
  await page.click("aside >> text=Close");
  // The banner refreshes with the overview every 10 seconds.
  await page.getByText("MOCK DATA PRESENT").waitFor({ timeout: 20000 });
  step("developments show evidence; mock data is labelled");

  await nav("Approvals");
  await page.getByText("diagnostic.echo").waitFor();
  await page.click('button:has-text("Approve")');
  await page.getByText("Nothing here").waitFor();
  step("approval gate: approve resumes the run");

  await nav("Developments");
  await page.locator("tbody tr").first().click();
  await page.click('button:has-text("Work out trade opportunities")');
  await page.getByText("Queued — see Agents").waitFor();
  await page.click("aside >> text=Close");
  await nav("Agents");
  await runsFinished(1);
  await nav("Opportunities");
  await page.locator("a.card").first().click();
  await page.getByText("Inferred requirement, not a tender.").waitFor();
  step("opportunities generated and labelled as inferred");

  const match = page.locator(".space-y-2 > .card").first();
  if (await match.locator('button:has-text("Draft outreach")').count()) {
    await match.locator('button:has-text("Draft outreach")').click();
    await match.getByText("No draft was created").waitFor();
    step("outreach refused without a contact and consent");
  } else {
    step("no ranked company for this package (nothing to draft to)");
  }

  await page.click("text=Sign out");
  await page.waitForURL("**/login");
  step("sign-out");
  if (errors.length) throw new Error("browser errors: " + errors.join("; "));
  console.log("\nSMOKE TEST PASSED");
  await browser.close();
})().catch((e) => {
  console.error("\nSMOKE TEST FAILED: " + e.message.split("\n")[0]);
  process.exit(1);
});
