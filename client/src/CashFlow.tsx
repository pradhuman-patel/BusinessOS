import { useEffect, useState } from "react";
import {
  cashFlow,
  type CashAccount,
  type BankActivity,
  type Flow,
} from "./checkingTotals";
import { money } from "./Opening";
import "./cashFlow.css";

const columns = [
  ["incoming", "Money in"],
  ["outgoing", "Money out"],
  ["owner", "Owner withdrawals"],
  ["saved", "Actual cash saved"],
] as const;

type Props = {
  accounts: CashAccount[];
  status: string;
  cutoff: string;
  yearly: boolean;
  currency: string;
};

export function CashFlow({
  accounts,
  status,
  cutoff,
  yearly,
  currency,
}: Props) {
  const [activity, setActivity] = useState<BankActivity[] | null>();
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/banking", { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw Error();
        return response.json();
      })
      .then((rows) => {
        if (!controller.signal.aborted) setActivity(rows);
      })
      .catch(() => {
        if (!controller.signal.aborted) setActivity(null);
      });
    return () => controller.abort();
  }, []);
  if (activity === null || status === "Accounts unavailable")
    return (
      <p role="alert">Checking activity unavailable. Reload to try again.</p>
    );
  if (!activity || status)
    return <p role="status">Loading checking activity…</p>;
  let data;
  try {
    data = cashFlow(accounts, activity, cutoff, yearly, currency);
  } catch {
    return (
      <p role="alert">
        Check the currency and amounts in your bank imports before totaling cash
        flow.
      </p>
    );
  }
  return <CashReport data={data} currency={currency} yearly={yearly} />;
}

export function CashReport({
  data,
  currency,
  yearly,
}: {
  data: ReturnType<typeof cashFlow>;
  currency: string;
  yearly: boolean;
}) {
  const format = money(currency);
  const { total, accounts, months, duplicates, transfers } = data;
  function table(
    title: string,
    heading: string,
    rows: { key: string; label: string; sub?: string; flow: Flow }[],
  ) {
    return (
      <section className="flow-panel">
        <h2>{title}</h2>
        <table aria-label={title}>
          <thead>
            <tr>
              <th scope="col">{heading}</th>
              {columns.map(([k, label]) => (
                <th key={k} scope="col">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ key, label, sub, flow }) => (
              <tr key={key}>
                <th scope="row">
                  {label}
                  {sub && <span>{sub}</span>}
                </th>
                {columns.map(([k, name]) => (
                  <td key={k} data-label={name}>
                    {flow.latest ? format(flow[k]) : "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    );
  }
  return (
    <div className="cash-flow">
      {duplicates > 0 && (
        <p role="alert">
          {duplicates} possible duplicate{" "}
          {duplicates === 1 ? "transaction is" : "transactions are"} excluded
          pending review.
        </p>
      )}
      {!total.latest ? (
        <p>
          {accounts.length
            ? "No imported checking activity for this period."
            : "No checking accounts available."}
        </p>
      ) : (
        <>
          <div className="metrics">
            {columns.map(([k, name]) => (
              <section key={k}>
                {name}
                <strong className="money">{format(total[k])}</strong>
              </section>
            ))}
          </div>
          <p>
            Money in minus money out equals cash saved. Money out includes owner
            withdrawals. Matched internal transfers are excluded.
          </p>
          {table(
            "Checking accounts",
            "Account",
            accounts.map((a) => ({
              key: a.id,
              label: a.name + (a.archived ? " (archived)" : ""),
              sub: a.latest
                ? "Latest transaction · " + a.latest
                : "No activity",
              flow: a,
            })),
          )}
          {yearly &&
            table(
              "Monthly breakdown",
              "Month",
              months.map(([key, flow]) => ({
                key,
                label: new Date(key + "-01T00:00:00Z").toLocaleDateString(
                  "en-US",
                  { month: "long", timeZone: "UTC" },
                ),
                flow,
              })),
            )}
          <p>
            {total.count.toLocaleString("en-US")} transactions included ·{" "}
            {transfers} internal transfer entries excluded
          </p>
        </>
      )}
    </div>
  );
}
