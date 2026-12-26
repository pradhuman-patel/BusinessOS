export type ExpenseRow = {
  date: string;
  description: string;
  account: string;
  minor: string;
};

type Activity = {
  source: string;
  posted: string;
  description: string;
  account_name: string;
  amount: string;
  status: string;
  decision: string | null;
};

type ExpenseItem = {
  source: string;
  category: string;
  minor: string;
  transactions?: ExpenseRow[];
};

// Older local servers return only category totals, even when details are requested.
export function compatibleRows(
  item: ExpenseItem,
  activity: Activity[],
  start: string,
  end: string,
  historical: boolean,
) {
  const rows = activity
    .filter((row) => {
      if (
        row.source !== item.source ||
        row.decision !== item.category ||
        row.posted < start ||
        row.posted > end
      )
        return false;
      if (
        row.status === "Posted" ||
        (historical && row.status === "Historical expense")
      )
        return true;
      return ["Full refund", "Partial refund", "Category refund"].includes(
        row.status,
      );
    })
    .map((row) => ({
      date: row.posted,
      description: row.description,
      account: row.account_name,
      minor: String(-BigInt(row.amount)),
    }));
  // Do not display a partial or stale list as a complete breakdown.
  return rows.length &&
    rows.reduce((sum, row) => sum + BigInt(row.minor), 0n) ===
      BigInt(item.minor)
    ? rows
    : undefined;
}
