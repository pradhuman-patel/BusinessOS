export type CashAccount = {
  id: string;
  name: string;
  kind: string;
  archived: boolean;
};
export type BankActivity = {
  account_id: string;
  source: string;
  posted: string;
  currency: string;
  amount: string;
  decision: string | null;
  status: string;
};

function totals() {
  return {
    incoming: 0n,
    outgoing: 0n,
    owner: 0n,
    saved: 0n,
    count: 0,
    latest: "",
  };
}
export type Flow = ReturnType<typeof totals>;

export function cashFlow(
  accounts: CashAccount[],
  rows: BankActivity[],
  cutoff: string,
  yearly: boolean,
  currency: string,
) {
  const start = yearly
    ? cutoff.slice(0, 4) + "-01-01"
    : cutoff.slice(0, 7) + "-01";
  const checking = new Map(
    accounts
      .filter((a) => a.kind === "Checking")
      .map((a) => [a.id, { ...a, ...totals() }]),
  );
  const months = new Map<string, Flow>();
  const total = totals();
  let duplicates = 0;
  let transfers = 0;
  for (const row of rows) {
    const account = checking.get(row.account_id);
    if (
      !account ||
      row.source !== "Bank" ||
      row.posted < start ||
      row.posted > cutoff
    )
      continue;
    if (["Invalid", "Duplicate", "Reversed"].includes(row.status)) continue;
    if (row.status === "Possible duplicate") {
      duplicates++;
      continue;
    }
    if (row.currency !== currency) throw new Error("Currency mismatch");
    const month = row.posted.slice(0, 7);
    const monthly = months.get(month) ?? totals();
    months.set(month, monthly);
    const internal = row.decision?.toLowerCase() === "internal transfer";
    if (internal) transfers++;
    const amount = BigInt(row.amount);
    for (const flow of [account, monthly, total]) {
      if (row.posted > flow.latest) flow.latest = row.posted;
      if (internal) continue;
      flow.count++;
      flow.saved += amount;
      if (amount > 0n) flow.incoming += amount;
      else {
        flow.outgoing -= amount;
        // Owner withdrawals are already included in money out.
        if (row.decision === "Owner withdrawal") flow.owner -= amount;
      }
    }
  }
  return {
    total,
    accounts: [...checking.values()].filter((a) => !a.archived || a.latest),
    months: [...months].sort(([a], [b]) => b.localeCompare(a)),
    duplicates,
    transfers,
  };
}
