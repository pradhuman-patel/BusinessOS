import assert from "node:assert/strict";
import test from "node:test";
import { cashFlow } from "./src/checkingTotals.ts";

const accounts = ["Checking", "Checking", "Savings", "Credit card"].map(
  (kind, id) => ({
    kind,
    id: String(id),
    name: "Account " + id,
    archived: id === 1,
  }),
);
function row(amount, opts = {}) {
  return {
    amount: String(amount),
    account_id: "0",
    posted: "2026-02-10",
    currency: "USD",
    status: "Before opening",
    source: "Bank",
    decision: null,
    ...opts,
  };
}
const report = (rows, yearly = true) =>
  cashFlow(accounts, rows, "2026-02-20", yearly, "USD");

test("checking activity includes bank payments and owner withdrawals once", () => {
  const result = report([
    row(10000),
    row(3000, { account_id: "1" }),
    row(5000, { account_id: "2" }),
    row(-2100, { decision: "Owner withdrawal" }),
    row(-900, { decision: "Credit card payment" }),
    row(900, { source: "Credit card", account_id: "3" }),
    row(-300, { status: "Loan matched" }),
    row(-2100, { status: "Duplicate" }),
    row(-300, { status: "Possible duplicate" }),
    row(-900, { status: "Reversed" }),
    row(2000, { posted: "2026-02-21" }),
  ]);
  assert.deepEqual(result.total, {
    incoming: 13000n,
    outgoing: 3300n,
    owner: 2100n,
    saved: 9700n,
    count: 5,
    latest: "2026-02-10",
  });
  assert.equal(result.duplicates, 1);
  assert.equal(result.accounts.length, 2);
});
test("both sides of a split transfer are excluded even across months", () => {
  const internal = {
    decision: "Internal transfer",
    status: "Historical match",
  };
  const rows = [
    row(-1000, { ...internal, posted: "2026-01-31" }),
    row(600, { ...internal, account_id: "1" }),
    row(400, { ...internal, account_id: "1" }),
    row(-1200),
    row(3300, { posted: "2026-01-05" }),
  ];
  assert.equal(report(rows).transfers, 3);
  assert.equal(report(rows).total.saved, 2100n);
  assert.equal(report(rows, false).total.saved, -1200n);
  assert.equal(report(rows, false).total.incoming, 0n);
  assert.equal(
    report(rows.map((r) => ({ ...r, decision: null }))).transfers,
    0,
  );
});
test("empty, wrong currency and exact cents", () => {
  assert.equal(report([row(1, { posted: "2025-12-30" })]).total.latest, "");
  assert.throws(() => report([row(2, { currency: "EUR" })]));
  assert.equal(
    report([row("9007199254740993"), row("-9007199254740992")]).total.saved,
    1n,
  );
});
