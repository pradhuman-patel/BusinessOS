import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { spawn, execFileSync } from "node:child_process";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { once } from "node:events";
const folder = await mkdtemp(tmpdir() + "/businessos-");
const server = spawn(
  "../server/.venv/bin/python",
  ["-m", "uvicorn", "backend:app", "--app-dir", "../server", "--port", "0"],
  {
    env: { ...process.env, BUSINESSOS_DB: folder + "/test.db" },
    stdio: ["ignore", "ignore", "pipe"],
  },
);
let browser;
try {
  let url;
  for await (const message of server.stderr.iterator({
    destroyOnReturn: false,
  })) {
    url = message.toString().match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    if (url) break;
  }
  assert(url);
  browser = await chromium.launch({ channel: "chrome" });
  const page = await browser.newPage({
    viewport: { width: 1360, height: 850 },
  });
  page.setDefaultTimeout(4000);
  await page.goto(url);
  await page.waitForSelector("#name");
  await page.screenshot({ path: folder + "/desktop.png" });
  console.log(folder);
  await page.keyboard.press("Tab");
  assert(await page.locator("#name:focus").count());
  await page.keyboard.press("Enter");
  await page.waitForSelector("small");
  await page.fill("#name", "Example Inn");
  await page.fill("#location", "Test City");
  await page.selectOption("#currency", "USD");
  await page.selectOption("#timezone", "America/Chicago");
  await page.fill("#start_date", "2026-01-01");
  await page.fill("#rooms", "38");
  await page.setViewportSize({ width: 360, height: 800 });
  const fits = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  await fits();
  await page.route("**/api/profile", (r) => r.fulfill({ status: 503 }), {
    times: 1,
  });
  await page.click("button");
  await page.waitForSelector("[role=alert]");
  assert.equal(await page.inputValue("#name"), "Example Inn");
  await page.click("button");
  await page.getByText("Incomplete setup").waitFor();
  await fits();
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.getByText("Back up Testing", { exact: true }).click();
  await page.getByText("Testing backup created and verified.").waitFor();
  await fits();
  await page.click(".backups summary");
  await page.fill("#rooms", "41");
  await page.keyboard.press("Enter");
  await page.getByText("Incomplete setup").waitFor();
  await page.reload();
  await page.getByText("41 rooms · USD").waitFor();
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.locator(".backups li button").click();
  assert(await page.locator(".backups .restore").isDisabled());
  await page.fill(".backups input", "Testing");
  await fits();
  await page.locator(".backups .restore").click();
  await page.getByText("38 rooms · USD").waitFor();
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.getByText(/Before restore/).waitFor();
  await page.locator(".backups li button").first().click();
  await page.fill(".backups input", "Testing");
  await page.locator(".backups .restore").click();
  await page.getByText("41 rooms · USD").waitFor();
  console.log("Backup and safety restore checks passed");
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const submit = () =>
    page
      .locator("dialog button[type=submit],dialog .actions button:last-child")
      .first()
      .click();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: folder + "/dashboard.png" });
  await click("Add account");
  await page.fill("dialog input[name=name]", "Operating");
  await page.getByPlaceholder("Enter amount").fill("1250.50");
  await page
    .getByPlaceholder("Statement date or cash count reference")
    .fill("Synthetic statement");
  await page.check("dialog input[type=checkbox]");
  await submit();
  await page.locator(".entry").waitFor();
  await page.locator(".metrics").getByText("$1,250.50").waitFor();
  await click("Accounts");
  await page.waitForSelector(".filters");
  await page.setViewportSize({ width: 360, height: 800 });
  await fits();
  await click("Add account");
  await page.selectOption("dialog select", "Loan");
  await page.fill("dialog input[name=name]", "Operating");
  await submit();
  await page.waitForSelector("dialog [role=alert]");
  await page.fill("dialog input[name=name]", "Loan A");
  await submit();
  await page.getByText("Owed", { exact: true }).waitFor();
  await fits();
  const entry = (name) =>
    page.locator(".entry").filter({ hasText: name }).click();
  await entry("Loan A");
  await page.fill("dialog input[name=name]", "Loan B");
  await page.getByPlaceholder("Enter amount").fill("200");
  await page
    .getByPlaceholder("Statement date or cash count reference")
    .fill("Example loan reference");
  await page.check("dialog input[type=checkbox]");
  await fits();
  await submit();
  await entry("Loan B");
  await click("Archive account");
  await submit();
  await click("Archived (1)");
  await entry("Loan B");
  await submit();
  await page.reload();
  await page.fill("input[type=search]", "loan b");
  await page.getByText("Owed", { exact: true }).waitFor();
  assert.equal(await page.locator(".entry").count(), 1);
  await fits();
  await entry("Loan B");
  await page.getByPlaceholder("Enter amount").fill("201.25");
  await page.check("dialog input[type=checkbox]");
  await submit();
  await page.locator(".entry").getByText("$201.25").waitFor();
  await click("Dashboard");
  await page.getByText("$1,049.25").waitFor();
  await fits();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: folder + "/summary.png" });
  await entry("Operating");
  await page.screenshot({ path: folder + "/form.png" });
  await click("Close");
  await click("Upload");
  const chooseDocument = async () => {
    await page.setInputFiles("input[type=file]", {
      name: "test.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        "Date,Description,Amount,Balance\n2026-01-01,Sample,20.00,1270.50",
      ),
    });
    await page.selectOption("select[name=source]", "Bank");
    await page.selectOption("select[name=account_id]", { label: "Operating" });
    await page.fill("input[name=source_date]", "2026-01-01");
    await click("Preview document");
    await page.getByText("Review document", { exact: true }).waitFor();
  };
  await page.setInputFiles("input[type=file]", {
    name: "uneven.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Date,Value\nMon,20\nTue,30,extra"),
  });
  await page.selectOption("select[name=source]", "Other");
  await page.fill("input[name=source_date]", "2026-01-01");
  await click("Preview document");
  await page.getByText("Expected 2 columns, found 3").waitFor();
  assert.equal(await page.locator("tbody tr").count(), 1);
  assert(await page.getByText("Approve import").isDisabled());
  await click("Preview again");
  await page.getByText("Preview refreshed.", { exact: false }).waitFor();
  await click("Change file or source");
  await chooseDocument();
  await page.screenshot({ path: folder + "/preview.png" });
  await page.setViewportSize({ width: 360, height: 800 });
  await fits();
  await click("Approve import");
  await page.locator(".entry").filter({ hasText: "test.csv" }).waitFor();
  await fits();
  await page.reload();
  await entry("test.csv");
  await page.getByText("Sample", { exact: true }).waitFor();
  execFileSync("../server/.venv/bin/python", [
    "-c",
    `
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as db:
    db.execute("""INSERT INTO merchant_pending(id,hotel_id,account_id,version,units,currency,expected_since,source)
        SELECT 'synthetic',hotel_id,id,version,2000,'USD','2026-01-01','Test' FROM account_revision
        WHERE name='Operating' ORDER BY version DESC LIMIT 1""")
`,
    folder + "/test.db",
  ]);
  await click("Process transactions");
  await click("Preview transactions");
  await page.getByText("Money in", { exact: true }).waitFor();
  await fits();
  await click("Save to activity");
  await page.locator(".activity-row").waitFor();
  await click("Dashboard");
  await page.locator(".metrics").getByText("$1,270.50").waitFor();
  await page.getByText(/Ledger .*Difference/).waitFor();
  await fits();
  await page.screenshot({
    path: folder + "/mobile-overview.png",
    fullPage: true,
  });
  await page.getByText("Review deposit").click();
  await page.getByText("Possible match", { exact: true }).waitFor();
  await page.screenshot({
    path: folder + "/mobile-review.png",
    fullPage: true,
  });
  await fits();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: folder + "/pending.png" });
  await page.locator(".waiting .entry").click();
  await page.selectOption("dialog select", "synthetic");
  await page.check("dialog input[type=checkbox]");
  await click("Approve and post");
  await page.getByText("No imported transactions need review.").waitFor();
  assert.equal(await page.locator(".waiting").count(), 0);
  await click("Activity");
  await page.getByText("Posted", { exact: true }).waitFor();
  await click("Dashboard");
  await page.locator(".metrics").getByText("$1,270.50").waitFor();
  await click("Transactions");
  await click("Activity");
  await page.locator(".activity-row").click();
  await click("Confirm reversal");
  await page.getByText("Reversed", { exact: true }).waitFor();
  console.log("Bank activity checks passed");
  await click("Upload");
  await chooseDocument();
  assert(await page.getByText("Approve import").isDisabled());
  await click("Transactions");
  await page.getByText("Awaiting bank credit").waitFor();
  await click("Import history");
  await entry("test.csv");
  await click("Withdraw import");
  await page.getByLabel("Reason for withdrawal").fill("Synthetic check");
  await click("Confirm withdrawal");
  await page.getByText("Import withdrawn.", { exact: false }).waitFor();
  await click("Dashboard");
  await page.getByText("$1,049.25").waitFor();
  await click("Upload");
  const line = "2025-08-03,Example merchant,-20.00";
  await page.setInputFiles("input[type=file]", {
    name: "pair.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(["Date,Description,Amount", line, line].join("\n")),
  });
  await page.selectOption("select[name=source]", "Bank");
  await page.selectOption("select[name=account_id]", { label: "Operating" });
  await page.fill("input[name=source_date]", "2025-08-03");
  await click("Preview document");
  await page.check(".imports input[type=checkbox]");
  await click("Approve import");
  await entry("pair.csv");
  await click("Process transactions");
  await click("Preview transactions");
  await click("Save to activity");
  await page.locator(".activity-row").first().waitFor();
  await click("Pending review");
  await page.getByRole("heading", { name: "Pending review" }).waitFor();
  await page.locator(".activity-row").click();
  await click("Mark as duplicate");
  await click("Confirm decision");
  await page.getByText(/Second row marked/).waitFor();
  await click("Activity");
  await page
    .locator(".activity-row")
    .filter({ hasText: "Marked duplicate" })
    .click();
  await click("Reopen decision");
  await click("Confirm decision");
  await page.getByText(/Decision reopened/).waitFor();
  await click("Pending review");
  await page.getByRole("heading", { name: "Pending review" }).waitFor();
  await page.setViewportSize({ width: 360, height: 800 });
  await page.locator(".activity-row").click();
  await fits();
  await click("Two separate valid transactions");
  await click("Confirm decision");
  await page.getByText(/Both transactions confirmed/).waitFor();
  await page.reload();
  await page.getByText("No imported transactions need review.").waitFor();
  await click("Review history");
  await page.getByRole("heading", { name: "Review history" }).waitFor();
  await page.getByLabel("Search decisions").fill("Example merchant");
  await page.getByText("Confirmed separate", { exact: true }).waitFor();
  await fits();
  assert.equal(await page.locator(".audit article").count(), 3);
  await click("Undo decision");
  await click("Cancel");
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText("Decision reopened. Check Pending review.").waitFor();
  await page.getByText("Superseded").first().waitFor();
  await click("Pending review");
  await page.locator(".activity-row").waitFor();
  console.log("History checks passed");
  await click("Upload");
  await page.setInputFiles("input[type=file]", {
    name: "loan.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "Date,Type,Amount,Principal,Interest,Escrow,Late Charge,Balance\n01-01-2026,Payment,50,30,20,0,0,171.25",
    ),
  });
  await page.selectOption("select[name=source]", "Loan");
  await page.selectOption("select[name=account_id]", { label: "Loan B" });
  await page.fill("input[name=source_date]", "2026-01-01");
  await click("Preview document");
  await page.locator(".loan-report").getByText("$171.25").waitFor();
  await fits();
  await click("Approve import");
  await entry("loan.csv");
  await page.getByText(/0 of 1 payments matched/).waitFor();
  await click("Dashboard");
  await page.getByText(/Loan B · CSV 2026-01-01/).waitFor();
  await fits();
  console.log("Loan synchronization checks passed");
  console.log("Duplicate review checks passed");
  console.log("Import browser checks passed");
  console.log("Account browser checks passed");
  console.log("Profile browser checks passed");
} finally {
  await browser?.close();
  if (server.exitCode === null) {
    server.kill();
    await once(server, "exit");
  }
}
