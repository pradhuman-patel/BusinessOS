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
  await page.getByText("Set up a financial account").waitFor();
  await fits();
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.getByText("Back up Testing", { exact: true }).click();
  await page.getByText("Testing backup created and verified.").waitFor();
  await fits();
  await page.click(".backups summary");
  await page.fill("#rooms", "41");
  await page.keyboard.press("Enter");
  await page.getByText("Set up a financial account").waitFor();
  await page.reload();
  await page.getByText("Set up a financial account").waitFor();
  assert.equal(
    (await (await page.request.get(url + "/api/setup")).json()).profile.rooms,
    41,
  );
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.locator(".backups li button").click();
  assert(await page.locator(".backups .restore").isDisabled());
  await page.fill(".backups input", "Testing");
  await fits();
  await page.locator(".backups .restore").click();
  await page.getByText("Set up a financial account").waitFor();
  assert.equal(
    (await (await page.request.get(url + "/api/setup")).json()).profile.rooms,
    38,
  );
  await page.getByText("Edit profile").click();
  await page.click(".backups summary");
  await page.getByText(/Before restore/).waitFor();
  await page.locator(".backups li button").first().click();
  await page.fill(".backups input", "Testing");
  await page.locator(".backups .restore").click();
  await page.getByText("Set up a financial account").waitFor();
  assert.equal(
    (await (await page.request.get(url + "/api/setup")).json()).profile.rooms,
    41,
  );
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
  await click("Set up a financial account");
  await page.fill("dialog input[name=name]", "Operating");
  await page.getByPlaceholder("Enter amount").fill("1250.50");
  await page
    .getByPlaceholder("Statement date or cash count reference")
    .fill("Synthetic statement");
  await page.check("dialog input[type=checkbox]");
  await submit();
  await page.locator(".entry").waitFor();
  await page.locator(".metrics").getByText("$1,250.50").waitFor();
  await page.getByText("No pending items.").waitFor();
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
  await page
    .locator(".entry")
    .filter({ hasText: "Loan A" })
    .getByText("Loan", { exact: true })
    .waitFor();
  await fits();
  const entry = (name) =>
    page.locator(".entry").filter({ hasText: name }).click();
  await click("Dashboard");
  await page
    .locator("#attention")
    .getByText("Enter opening balance · Loan A")
    .click();
  await page.fill("dialog input[name=name]", "Loan B");
  await page.getByPlaceholder("Enter amount").fill("200");
  await page
    .getByPlaceholder("Statement date or cash count reference")
    .fill("Example loan reference");
  await page.check("dialog input[type=checkbox]");
  await fits();
  await submit();
  await page.getByText("No pending items.").waitFor();
  await click("Accounts");
  await entry("Loan B");
  await click("Archive account");
  await submit();
  await click("Archived (1)");
  await entry("Loan B");
  await submit();
  await page.reload();
  await page.fill("input[type=search]", "loan b");
  await page
    .locator(".entry")
    .filter({ hasText: "Loan B" })
    .getByText("Loan", { exact: true })
    .waitFor();
  assert.equal(await page.locator(".entry").count(), 1);
  await fits();
  assert.deepEqual(await page.locator(".entry small").allTextContents(), [
    "Loan",
  ]);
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
  await page.locator("#upload-form").waitFor();
  assert.equal(await page.locator("#upload-form label").count(), 4);
  assert.equal(await page.locator("#upload-form p").count(), 0);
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
    await page.getByText("File details", { exact: true }).waitFor();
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
  assert.deepEqual(await page.locator(".file-heading span").allTextContents(), [
    "Date",
    "File name",
    "Account",
    "Status",
  ]);
  assert.deepEqual(
    await page.locator(".entry.file-grid span").allTextContents(),
    ["2026-01-01", "test.csv", "Operating", "Ready to process"],
  );
  await fits();
  await click("Dashboard");
  await click("Process test.csv");
  await page.getByText(/SHA-256/).waitFor();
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
  const operating = page
    .locator(".directory .entry")
    .filter({ hasText: "Operating" });
  await operating.getByText("$1,270.50", { exact: true }).waitFor();
  assert.deepEqual(await operating.locator("small").allTextContents(), [
    "Checking",
  ]);
  await fits();
  await page.screenshot({
    path: folder + "/mobile-overview.png",
    fullPage: true,
  });
  const depositRow = page.locator(".deposit-list button");
  await page.locator("#attention button").filter({ hasText: "Sample" }).click();
  await page.getByRole("dialog").waitFor();
  await click("Close");
  await click("Dashboard");
  await depositRow.click();
  await page.locator(".waiting").waitFor();
  await click("Close");
  assert.equal(await depositRow.locator(":scope > span").count(), 5);
  assert.equal(await page.getByText("Review match").count(), 0);
  await page.getByText("Possible match", { exact: true }).waitFor();
  await page.screenshot({
    path: folder + "/mobile-review.png",
    fullPage: true,
  });
  await fits();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: folder + "/pending.png" });
  await depositRow.click();
  await page.locator(".waiting .entry").click();
  await page.selectOption("dialog select", "synthetic");
  await page.check("dialog input[type=checkbox]");
  await click("Approve and post");
  await page.getByText("No imported transactions need review.").waitFor();
  assert.equal(await page.locator(".waiting").count(), 0);
  await click("Activity");
  await page.getByText("Posted", { exact: true }).waitFor();
  assert.deepEqual(
    await page.locator(".activity-head > span").allTextContents(),
    ["Date", "Description", "Account", "Amount", "Status"],
  );
  assert.equal(await page.locator(".activity-row small").count(), 0);
  await click("Dashboard");
  await page.locator(".metrics").getByText("$1,270.50").waitFor();
  await click("Transactions");
  await click("Activity");
  await page.locator(".activity-row:not(.deposit-list *)").click();
  await page.locator("dialog").getByText("Money in", { exact: true }).waitFor();
  await click("Confirm reversal");
  await page.getByText("Reversed", { exact: true }).waitFor();
  console.log("Bank activity checks passed");
  await click("Upload");
  await chooseDocument();
  assert(await page.getByText("Approve import").isDisabled());
  await click("Transactions");
  await page.getByText("Awaiting bank credit").waitFor();
  await depositRow.click();
  await page.getByText(/No matching credit/).waitFor();
  await click("Close");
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
  await page.locator(".activity-row:not(.deposit-list *)").click();
  await click("Mark as duplicate");
  await click("Confirm decision");
  await page.getByText(/Second row marked/).waitFor();
  await click("Activity");
  await page.locator(".activity-row").filter({ hasText: "Duplicate" }).click();
  await click("Reopen decision");
  await click("Confirm decision");
  await page.getByText(/Decision reopened/).waitFor();
  await click("Pending review");
  await page.getByRole("heading", { name: "Pending review" }).waitFor();
  await page.setViewportSize({ width: 360, height: 800 });
  await page.locator(".activity-row:not(.deposit-list *)").click();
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
  assert.equal(await page.locator(".audit .activity-row").count(), 3);
  assert.deepEqual(
    await page.locator(".audit .activity-head span").allTextContents(),
    ["Date", "Description", "Account", "Amount", "Decision"],
  );
  assert.equal(await page.getByText("Undo decision").count(), 0);
  await page.getByText("Confirmed separate", { exact: true }).click();
  await page.getByText("Reviewed by").waitFor();
  await fits();
  await click("Undo decision");
  await click("Cancel");
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText("Decision reopened. Check Pending review.").waitFor();
  await page.getByText("Confirmed separate", { exact: true }).click();
  await page.getByText("Superseded").waitFor();
  assert.equal(await page.getByText("Undo decision").count(), 0);
  await click("Close");
  await click("Pending review");
  await page.locator(".bank .activity-row:not(.deposit-list *)").waitFor();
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
  const balances = page
    .locator(".balance-summary")
    .filter({ hasText: "Active balances" });
  await balances.getByText("$171.25", { exact: true }).waitFor();
  assert.equal(await balances.locator("small").count(), 0);
  assert.equal(await balances.locator("p").count(), 3);
  await fits();
  console.log("Loan synchronization checks passed");
  await click("Upload");
  const stamp = new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "America/Chicago",
  })
    .format(new Date())
    .replace("Sept", "Sep");
  const daily = execFileSync("../server/.venv/bin/python", [
    "-c",
    "import sys; sys.path.insert(0,'../server'); from test_synxis import pdf; sys.stdout.buffer.write(pdf(stamp=sys.argv[1],rooms=41))",
    stamp,
  ]);
  await page.setInputFiles("input[type=file]", {
    name: "sphStatistics.pdf",
    mimeType: "application/pdf",
    buffer: daily,
  });
  await click("Preview document");
  await page
    .locator(".synxis .net")
    .getByText("$107.00", { exact: true })
    .waitFor();
  assert(await page.getByText("Approve and post day").isDisabled());
  await fits();
  await page.screenshot({ path: folder + "/synxis.png" });
  await page.locator(".imports .check input").check();
  await click("Approve and post day");
  await entry("sphStatistics.pdf");
  await page.getByText("Posted", { exact: true }).waitFor();
  await click("Dashboard");
  const hotelRevenue = page
    .locator(".metrics section")
    .filter({ hasText: "Hotel revenue" });
  await hotelRevenue.getByText("$3,300.00").waitFor();
  assert.equal(await page.locator(".metrics section").count(), 4);
  assert.equal(await page.locator(".metrics p").count(), 0);
  await fits();
  await click("Statistics");
  const stat = page.locator(".hotel-stats .net");
  await stat.getByText("$3,300.00").waitFor();
  assert.deepEqual(await stat.locator("span").allTextContents(), [
    "Revenue excluding tax",
    "$3,300.00",
  ]);
  await stat.click();
  await page
    .locator(".hotel-stats dialog dd")
    .getByText("$107.00")
    .first()
    .waitFor();
  await fits();
  await click("Close");
  await page.locator(".hotel-stats .net").getByText("$3,300.00").waitFor();
  await fits();
  await click("Previous year");
  await page.getByText("No SynXis reports for this period").waitFor();
  await click("Next year");
  await page.locator(".hotel-stats .stat-row").first().waitFor();
  await click("Monthly");
  await page.locator(".hotel-stats .net").getByText("$690.00").waitFor();
  await click("Dashboard");
  await hotelRevenue.getByText("$690.00").waitFor();
  await fits();
  await click("Yearly");
  await hotelRevenue.getByText("$3,300.00").waitFor();
  await fits();
  const coverage = page.locator(".coverage-item");
  assert.equal(await coverage.count(), 3);
  for (const item of await coverage.all()) {
    assert.equal(await item.locator("span").count(), 2);
    assert.match(
      await item.locator("span").last().innerText(),
      /^(—|\d{4}-\d{2}-\d{2})$/,
    );
    await item.click();
    await page.locator(".coverage dialog[open] p").waitFor();
    await fits();
    await click("Close");
    await page.locator(".coverage dialog").waitFor({ state: "detached" });
  }
  await click("Accounts");
  await click("Add account");
  await page.selectOption("dialog select", "Credit card");
  await page.fill("dialog input[name=name]", "Hotel card");
  await page.getByPlaceholder("Enter amount").fill("100");
  await page
    .getByPlaceholder("Statement date or cash count reference")
    .fill("Synthetic card");
  await page.check("dialog input[type=checkbox]");
  await submit();
  await page.locator(".entry").getByText("$100.00").waitFor();
  await click("Add account");
  await page.fill("dialog input[name=name]", "Reserve");
  await page.getByPlaceholder("Enter amount").fill("50");
  await page.getByPlaceholder("Statement date or cash count reference").fill("Reserve statement");
  await page.check("dialog input[type=checkbox]");
  await submit();
  await page.locator(".entry").filter({hasText:"Reserve"}).waitFor();
  for (const [name, source, account, activity] of [
    ["reserve.csv","Bank","Reserve","2025-12-17,Deposit,70.00"],
    ["out.csv", "Bank", "Operating", "2026-01-02,Card payment,-25.00\n2025-12-20,Prior autopay,-35.00\n2025-12-16,County check,-5.00\n2025-12-18,Check 512,-40.00\n2025-12-18,Check 513,-30.00\n2026-01-03,Owner draw,-19.00\n2026-01-03,Check 215,-30.00"],
    [
      "in.csv",
      "Credit card",
      "Hotel card",
      "2026-01-03,Payment received,25.00\n2025-12-21,Prior payment,35.00\n2025-12-17,Laundry vendor,-12.00\n2026-01-03,Hotel groceries,-25.00" +
        Array.from({length: 26}, (_,i) => "\n2025-12-18,Laundry supplies " + i + ",-8.00").join(""),
    ],
  ]) {
    await click("Upload");
    await page.setInputFiles("input[type=file]", {
      name,
      mimeType: "text/csv",
      buffer: Buffer.from("Date,Description,Amount\n" + activity),
    });
    await page.selectOption("select[name=source]", source);
    await page.selectOption("select[name=account_id]", { label: account });
    await page.fill("input[name=source_date]", "2026-01-03");
    await click("Preview document");
    await click("Approve import");
    await entry(name);
    await click("Process transactions");
    await click("Preview transactions");
    await click("Save to activity");
    await page.locator(".bank .activity-row").first().waitFor();
  }
  await click("Pending review");
  await page
    .locator(".activity-row")
    .filter({ hasText: "Card payment" })
    .click();
  await page.locator("dialog .comparison .entry").click();
  await fits();
  await click("Confirm match");
  await page.getByText(/Both sides are saved/).waitFor();
  await click("Review history");
  await page
    .locator(".audit .activity-row")
    .filter({ hasText: "Credit card payment" })
    .first()
    .click();
  await click("Undo match");
  await click("Confirm undo");
  await page.getByText(/Both postings reversed/).waitFor();
  await click("Pending review");
  await page
    .locator(".activity-row")
    .filter({ hasText: "Payment received" })
    .waitFor();
  await page.locator(".activity-row").filter({ hasText: "Prior autopay" }).click();
  await page.locator("dialog .comparison .entry").click();
  await page.getByText(/Opening balances and financial totals/).waitFor();
  await click("Confirm historical match");
  await page.getByText(/Both sides are saved/).waitFor();
  await click("Review history");
  await page.locator(".audit .activity-row").filter({ hasText: "Prior autopay" }).first().click();
  await click("Undo match");
  await click("Confirm undo");
  await page.getByText(/Historical match undone/).waitFor();
  console.log("Current and historical payment matching and undo passed");
  await click("Pending review");
  await page.locator(".activity-row").filter({ hasText: "Owner draw" }).click();
  await click("Review suggestion · Owner withdrawal");
  await click("Confirm equity posting");
  await page.locator("dialog form input[type=checkbox]").check();
  await fits();
  await click("Confirm equity posting");
  await page.getByText(/posted to equity/).waitFor();
  await click("Review history");
  await page.locator(".audit .activity-row").filter({ hasText: "Owner draw" }).first().click();
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText(/Owner decision undone/).waitFor();
  console.log("Owner suggestion, confirmation and undo passed");
  for (const [description,category] of [["Check 215","Payroll"],["Hotel groceries","Breakfast & food"]]) {
    await click("Pending review");
    await page.locator(".activity-row").filter({hasText:description}).click();
    await page.getByLabel("Transaction category").selectOption(category);
    await page.locator("dialog form input[type=checkbox]").check();
    await click("Approve and post");
    await page.locator("dialog").waitFor({state:"hidden"});
  }
  await click("Dashboard");
  await click("Yearly");
  await page.locator(".metrics").getByText("$55.00").waitFor();
  await page.locator(".metrics").getByText("$52.00").waitFor();
  await click("Expenses & Profit");
  await page.locator(".profit-net").getByText("$52.00").waitFor();
  await page.getByText("48.60%").waitFor();
  for (const [category,description,accountName,amount] of [["Breakfast & food","Hotel groceries","Hotel card","$25.00"],["Payroll","Check 215","Operating","$30.00"]]) {
    const group = page.locator(".expense-summary details").filter({hasText:category});
    await group.locator("summary").click();
    const line = group.locator("tbody tr").filter({hasText:description});
    await line.waitFor();
    assert.deepEqual(await line.locator("td").allTextContents(),["2026-01-03",description,accountName,amount]);
    await fits();
  }
  await click("Monthly");
  await page.getByRole("heading",{name:"Profit calculation"}).waitFor();
  await click("Yearly");
  await page.locator(".profit-net").getByText("$52.00").waitFor();
  await fits();
  await click("Transactions");
  await click("Activity");
  await page.getByRole("heading", {name:"Bank & card activity"}).waitFor();
  await page.locator(".bank .activity-row").first().waitFor();
  await page.getByLabel("Activity status").selectOption("expense-review");
  await page.getByLabel("Search activity").fill("Laundry");
  await page.getByLabel("Activity account").selectOption({label:"Hotel card"});
  await click("Next");
  await page.getByText("26–27 of 27 rows").waitFor();
  await page.locator(".activity-row").filter({hasText:"Laundry vendor"}).click();
  await page.getByLabel("Transaction category").selectOption("Linens & laundry");
  await page.locator("dialog form input[type=checkbox]").check();
  await click("Confirm historical expense");
  await page.getByText(/Historical expense saved/).waitFor();
  await page.getByText("26–26 of 26 rows").waitFor();
  assert.equal(await page.getByLabel("Activity status").inputValue(),"expense-review");
  assert.equal(await page.getByLabel("Search activity").inputValue(),"Laundry");
  assert.equal(await page.locator('[aria-label="Activity account"] option:checked').innerText(),"Hotel card");
  console.log("Page two and filters preserved after classification");
  await click("Review history");
  await page.locator(".audit .activity-row").filter({hasText:"Laundry vendor"}).first().click();
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText("Historical expense undone.").waitFor();
  await click("Activity");
  await page.getByRole("heading", {name:"Bank & card activity"}).waitFor();
  await page.getByLabel("Search activity").fill("County check");
  await page.locator(".activity-row").filter({hasText:"County check"}).click();
  await page.getByLabel("Transaction category").selectOption("FF&E · Telephone Equipment");
  await page.getByText("Confirm historical equipment").waitFor();
  await page.getByLabel("Transaction category").selectOption("FF&E · Guest Room Appliances");
  await page.getByLabel("Transaction category").selectOption("State Sales Tax");
  await page.getByLabel("Transaction category").selectOption("City Sales Tax");
  await page.locator("dialog form input[type=checkbox]").check();
  await click("Confirm historical tax");
  await page.getByText(/City Sales Tax saved/).waitFor();
  await click("Review history");
  await page.locator(".audit .activity-row").filter({hasText:"City Sales Tax"}).first().click();
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText("Sales tax label undone.").waitFor();
  console.log("Sales tax label and undo passed");
  await click("Activity");
  await page.getByRole("heading", {name:"Bank & card activity"}).waitFor();
  await page.getByLabel("Search activity").fill("Check 512");
  await page.locator(".activity-row").filter({hasText:"Check 512"}).click();
  await page.getByLabel("Transaction category").selectOption("Internal Transfer");
  await page.getByText(/Combine with Check 513/).click();
  assert.equal(await page.getByText("Confirm historical expense").count(),0);
  await click("Confirm transfer");
  await page.getByText(/Internal transfer matched/).waitFor();
  await click("Review history");
  await page.locator(".audit .activity-row").filter({hasText:"Check 512 + Check 513"}).first().click();
  await click("Undo match");
  await click("Confirm undo");
  await page.getByText(/Historical match undone/).waitFor();
  const bankDay = new Intl.DateTimeFormat("sv-SE", {timeZone:"America/Chicago"}).format(new Date());
  await click("Upload");
  await page.setInputFiles("input[type=file]", {
    name: "settlement.csv", mimeType: "text/csv",
    buffer: Buffer.from("Date,Description,Amount\n"+bankDay+",Merchant Service MERCH DEP,195.00"),
  });
  await page.selectOption("select[name=source]", "Bank");
  await page.selectOption("select[name=account_id]", { label: "Operating" });
  await page.fill("input[name=source_date]", bankDay);
  await click("Preview document");
  await click("Approve import");
  await entry("settlement.csv");
  await click("Process transactions");
  await click("Preview transactions");
  await click("Save to activity");
  await page.getByLabel("Activity status").selectOption("settlement-review");
  await page.locator(".activity-row").filter({hasText:"MERCH DEP"}).click();
  await page.getByLabel("Business date").selectOption({index:1});
  await page.getByLabel(/sphStatistics.pdf.*available/).fill("200");
  await page.getByLabel("Fees withheld").fill("5");
  await page.getByLabel("Processor payout reference").fill("Synthetic payout");
  assert(await page.getByText("Confirm settlement").isDisabled());
  await page.getByLabel(/I verified these amounts/).check();
  await fits();
  await click("Confirm settlement");
  await page.getByText(/Settlement linked/).waitFor();
  await click("Review history");
  await page.locator(".audit .activity-row").filter({hasText:"MERCH DEP"}).first().click();
  await page.getByText("Synthetic payout").waitFor();
  await click("Undo decision");
  await click("Confirm undo");
  await page.getByText(/Settlement undone. Financial totals unchanged/).waitFor();
  console.log("Merchant reconciliation and undo passed");
  await click("Total Cash Flow");
  await page.getByRole("table",{name:"Checking accounts"}).waitFor();
  await page.getByRole("table",{name:"Monthly breakdown"}).waitFor();
  assert.equal(await page.locator(".cash-flow .metrics strong").count(),4);
  await fits();
  await click("Monthly");
  await page.getByRole("table",{name:"Checking accounts"}).waitFor();
  assert.equal(await page.getByRole("table",{name:"Monthly breakdown"}).count(),0);
  await fits();
  console.log("Checking cash flow views passed");
  await click("Hotel Desk");
  await page.getByRole("heading",{name:"Daily checklist"}).waitFor();
  await fits();
  await click("Settle deposits");
  await page.getByLabel("Payout statement").setInputFiles({
    name:"processor.csv",mimeType:"text/csv",buffer:Buffer.from(
      "reference,processor,deposit_date,business_date,gross,fee\nTEST,Merchant Service,"+bankDay+","+bankDay+",200,5")
  });
  await click("Preview matches");
  await page.getByText(/1 ready/).waitFor();
  await fits();
  await click("Confirm 1 matches");
  await page.getByText(/1 payouts linked/).waitFor();
  await click("Month end");
  await page.getByText("Export posted results").waitFor();
  await fits();
  await click("Check balances");
  await page.getByLabel("Closing balance or count").fill("123.45");
  await page.getByLabel("Reference or description").fill("Synthetic check");
  await click("Save check");
  await page.getByText(/Balance check saved/).waitFor();
  await click("History");
  await page.getByText(/Statement check/).first().waitFor();
  await fits();
  console.log("Hotel desk, bulk payout review and balance check passed");
  console.log("Internal Transfer category and combined checks passed");
  console.log("Checking and card expenses and preliminary profit passed");
  console.log("Monthly and yearly dashboard checks passed");
  console.log("SynXis daily report checks passed");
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
