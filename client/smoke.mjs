import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { spawn } from "node:child_process";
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
  await page.fill("#rooms", "41");
  await page.keyboard.press("Enter");
  await page.getByText("Incomplete setup").waitFor();
  await page.reload();
  await page.getByText("41 rooms · USD").waitFor();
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
  console.log("Account browser checks passed");
  console.log("Profile browser checks passed");
} finally {
  await browser?.close();
  if (server.exitCode === null) {
    server.kill();
    await once(server, "exit");
  }
}
