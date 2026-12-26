import { Component, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { money } from "./Opening";

import { compatibleRows, type ExpenseRow } from "./expenseDetails";
type Operating = {
  items: {
    source: string;
    category: string;
    minor: string;
    transactions?: ExpenseRow[];
  }[];
  profit: string | null;
  expenses: string | null;
  revenue: string | null;
};
export type OperatingReport = Operating & {
  days: number;
  preview: (Operating & { through: string }) | null;
};

export async function loadReport(
  query: string,
  includeDetails: boolean,
  cutoff: string,
  yearly: boolean,
): Promise<OperatingReport> {
  const response = await fetch("/api/imports/operating-result?" + query, {
    cache: "no-store",
  });
  if (!response.ok) throw Error();
  const report: OperatingReport = await response.json();
  const bases = report.preview ? [report, report.preview] : [report];
  if (
    includeDetails &&
    bases.some((b) => b.items.some((i) => !Array.isArray(i.transactions)))
  ) {
    const start = yearly
      ? cutoff.slice(0, 4) + "-01-01"
      : cutoff.slice(0, 7) + "-01";
    try {
      const bank = await fetch("/api/banking", { cache: "no-store" });
      if (!bank.ok) return report;
      const activity = await bank.json();
      for (const basis of bases) {
        const estimate = basis === report.preview;
        for (const item of basis.items) {
          if (!Array.isArray(item.transactions))
            item.transactions = compatibleRows(
              item,
              activity,
              start,
              estimate ? report.preview!.through : cutoff,
              estimate,
            );
        }
      }
    } catch {
      // Keep verified report totals available if activity cannot be retrieved.
    }
  }
  return report;
}

function margin({ profit, revenue }: Operating) {
  if (profit == null || revenue == null || BigInt(revenue) <= 0n) return "—";
  const income = BigInt(revenue);
  const net = BigInt(profit);
  const points = ((net < 0n ? -net : net) * 10000n + income / 2n) / income;
  return (
    (net < 0n && points ? "−" : "") +
    String(points / 100n) +
    "." +
    String(points % 100n).padStart(2, "0") +
    "%"
  );
}

class ReportBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section className="expense-summary">
        <h2>Expenses &amp; Profit</h2>
        <p role="alert">
          This report could not be displayed. Reload BusinessOS to get the
          latest version.
        </p>
        <button className="mb-3" onClick={() => window.location.reload()}>
          Reload report
        </button>
      </section>
    );
  }
}

type ProfitProps = { report?: OperatingReport | null; currency: string };
export function Profit(props: ProfitProps) {
  return (
    <ReportBoundary key={props.report === undefined ? "loading" : "ready"}>
      <ReportContent {...props} />
    </ReportBoundary>
  );
}

function ReportContent({ report, currency }: ProfitProps) {
  const [posted, setPosted] = useState(false);
  if (report === undefined)
    return <p role="status">Loading expenses and profit…</p>;
  if (report === null)
    return <p role="alert">Expense report unavailable. Reload to try again.</p>;
  const estimate = posted ? null : report.preview;
  const data = estimate ?? report;
  const format = money(currency);
  const amount = (n: string | null) => (n == null ? "—" : format(BigInt(n)));
  const groups = new Map<
    string,
    { total: bigint; items: Operating["items"] }
  >();
  for (const item of data.items) {
    const group = groups.get(item.category) ?? { total: 0n, items: [] };
    group.total += BigInt(item.minor);
    group.items.push(item);
    groups.set(item.category, group);
  }
  const categories = Array.from(groups).sort(([a, x], [b, y]) =>
    x.total === y.total ? a.localeCompare(b) : x.total > y.total ? -1 : 1,
  );
  return (
    <>
      {report.preview && (
        <div
          className="period-switch profit-mode"
          role="group"
          aria-label="Report basis"
        >
          <button aria-pressed={!!estimate} onClick={() => setPosted(false)}>
            Testing estimate
          </button>
          <button aria-pressed={!estimate} onClick={() => setPosted(true)}>
            Posted results
          </button>
        </div>
      )}
      <div className="profit-layout">
        <section className="expense-summary">
          <h2>Profit calculation</h2>
          <p>
            {estimate
              ? "Through " +
                estimate.through +
                " · Cumulative SynXis revenue and confirmed costs, including historical classifications."
              : "Based on " +
                report.days +
                " posted SynXis " +
                (report.days === 1 ? "report" : "reports") +
                " and posted expenses."}
          </p>
          <div className="cost-line">
            <span>Revenue excluding tax</span>
            <span>{amount(data.revenue)}</span>
          </div>
          <div className="cost-line">
            <span>Less operating expenses</span>
            <span>{amount(data.expenses)}</span>
          </div>
          <div className="cost-line profit-net">
            <strong>Preliminary profit</strong>
            <strong>{amount(data.profit)}</strong>
          </div>
          <div className="cost-line">
            <span>Profit margin</span>
            <span>{margin(data)}</span>
          </div>
          <p>
            {data.profit === null
              ? "Profit requires both revenue and expense data."
              : "Missing reports and unreviewed costs can change profit."}{" "}
            Card payments and internal transfers are excluded.
          </p>
        </section>
        <section
          className="expense-summary"
          key={estimate ? "estimate" : "posted"}
        >
          <h2>Operating expenses</h2>
          {categories.length === 0 && (
            <p>
              {data.expenses === null
                ? "No confirmed expenses for this period."
                : "Expenses net to zero."}
            </p>
          )}
          {categories.map(([name, group]) => (
            <ExpenseCategory
              key={name}
              name={name}
              total={group.total}
              items={group.items}
              format={format}
            />
          ))}
          <div className="cost-line">
            <strong>Total expenses</strong>
            <strong>{amount(data.expenses)}</strong>
          </div>
        </section>
      </div>
    </>
  );
}

function ExpenseCategory({
  name,
  total,
  items,
  format,
}: {
  name: string;
  total: bigint;
  items: Operating["items"];
  format: ReturnType<typeof money>;
}) {
  const [open, setOpen] = useState(false);
  const available = items.every((item) => Array.isArray(item.transactions));
  const rows =
    open && available
      ? items
          .flatMap((item) => item.transactions ?? [])
          .sort((a, b) => b.date.localeCompare(a.date))
      : [];
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cost-line">
        <span>
          <ChevronRight size={16} aria-hidden="true" />
          {name}
        </span>
        <span>{format(total)}</span>
      </summary>
      {open && !available && (
        <p role="alert">
          Transaction details unavailable. Restart the local BusinessOS server
          and refresh this page.
        </p>
      )}
      {open && available && (
        <table className="expense-rows" aria-label={name + " transactions"}>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Description</th>
              <th scope="col">Account</th>
              <th scope="col">Amount</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                <td>{row.date}</td>
                <td>{row.description}</td>
                <td>{row.account}</td>
                <td>{format(BigInt(row.minor))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}
