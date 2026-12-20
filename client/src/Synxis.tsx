import { useState, useRef } from "react";
import { money } from "./Opening";

type Values = Record<string, string>;
export type Statistics = {
  issue?: string;
  day: string;
  property: string;
  code: string;
  currency: string;
  daily: Values;
  mtd: Values;
  ytd: Values;
  historical: boolean;
};
export type PeriodSummary = {
  ytd: Values | null;
  mtd: Values | null;
  daily: Values;
  days: number;
  latest: string;
  net: string;
  room: string;
  tax: string;
  occupied: string;
  available: string;
  sold: string;
};

const labels = {
  room: "Room revenue",
  food: "Food & beverage",
  other: "Other revenue",
  net: "Revenue excluding tax",
  tax: "Tax liability",
  gross: "Total including tax",
  cash: "Cash payments",
  card: "Card payments",
  payments: "Total payments",
  direct: "Direct bill transfers",
  transfer: "Bank transfer payments",
  rooms: "Total rooms",
  available: "Available rooms",
  occupied: "Rooms occupied",
  sold: "Revenue rooms",
  adr: "ADR without comps",
  revpar: "Room RevPAR",
};
export function occupancy(occupied: string, available: string) {
  return BigInt(available)
    ? ((Number(occupied) * 100) / Number(available)).toFixed(2) + "%"
    : "—";
}

export function DailyReport({ report: r }: { report: Statistics }) {
  if (!r.day) return <p role="alert">{r.issue}</p>;
  const format = money(r.currency);
  return (
    <div className="synxis">
      <h3>
        {r.property} · {r.code}
      </h3>
      <p>
        Business date {r.day} · {r.currency} · Occupancy{" "}
        {occupancy(r.daily.occupied, r.daily.available)}
      </p>
      {r.issue && <p role="alert">{r.issue}</p>}
      {r.historical && (
        <p>
          Before the accounting start date. This report is for reference only
          and is excluded from the ledger and dashboard.
        </p>
      )}
      <div
        className="scroll"
        tabIndex={0}
        role="region"
        aria-label="SynXis statistics"
      >
        <table>
          <thead>
            <tr>
              <th>Current year</th>
              <th>Today</th>
              <th>MTD · reference</th>
              <th>YTD · reference</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(labels).map(([key, label]) => (
              <tr key={key} className={key === "net" ? "net" : undefined}>
                <th scope="row">{label}</th>
                {[r.daily, r.mtd, r.ytd].map((col, i) => (
                  <td key={i}>
                    {["rooms", "available", "occupied", "sold"].includes(key)
                      ? col[key]
                      : format(BigInt(col[key]))}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Payments and transfers retain the report’s signs. They are reference
        figures only. Match deposits separately.
      </p>
    </div>
  );
}

function average(room: string, count: string, format: (n: bigint) => string) {
  const units = BigInt(room),
    n = BigInt(count);
  if (!n) return "—";
  return format((units + (units < 0n ? -1n : 1n) * (n / 2n)) / n);
}

export function HotelStatistics({
  summary,
  reported,
  yearly,
  currency,
  error,
}: {
  summary?: PeriodSummary | null;
  reported?: Values | null;
  yearly: boolean;
  currency: string;
  error: boolean;
}) {
  const [selected, select] = useState<keyof typeof names>("occupancy");
  const dialog = useRef<HTMLDialogElement>(null);
  if (error) return <p role="alert">Unable to load SynXis statistics.</p>;
  if (summary === undefined) return <p role="status">Loading statistics…</p>;
  if (!summary || !reported)
    return (
      <section className="empty">
        <h2>No SynXis reports for this period</h2>
        <a href="#upload">Upload a daily report</a>
      </section>
    );
  const format = money(currency);
  const names = { occupancy: "Occupancy", ...labels };
  const keys = [
    "occupancy",
    "adr",
    "revpar",
    "rooms",
    "available",
    "occupied",
    "sold",
    "room",
    "food",
    "other",
    "net",
    "tax",
    "gross",
    "cash",
    "card",
    "payments",
    "direct",
    "transfer",
  ] as const;
  const value = (key: keyof typeof names, col: Values) => {
    if (key === "occupancy") return occupancy(col.occupied, col.available);
    return ["rooms", "available", "occupied", "sold"].includes(key)
      ? BigInt(col[key]).toLocaleString("en-US")
      : format(BigInt(col[key]));
  };
  const posted: Partial<Record<keyof typeof names, string>> = {
    net: format(BigInt(summary.net)),
    tax: format(BigInt(summary.tax)),
    room: format(BigInt(summary.room)),
    occupancy: occupancy(summary.occupied, summary.available),
    adr: average(summary.room, summary.sold, format),
    revpar: average(summary.room, summary.available, format),
    occupied: summary.occupied,
    available: summary.available,
    sold: summary.sold,
  };
  return (
    <section className="hotel-stats">
      {keys.map((key) => (
        <button
          key={key}
          className={key === "net" ? "stat-row net" : "stat-row"}
          onClick={() => {
            select(key);
            dialog.current?.showModal();
          }}
        >
          <span>{names[key]}</span>
          <span>{value(key, reported)}</span>
        </button>
      ))}
      <dialog ref={dialog} aria-labelledby="stat-title">
        <h2 id="stat-title">{names[selected]}</h2>
        <p>SynXis Statistics Report · {currency}</p>
        <dl>
          <div>
            <dt>Latest day · {summary.latest}</dt>
            <dd>{value(selected, summary.daily)}</dd>
          </div>
          <div>
            <dt>{yearly ? "Year" : "Month"} to date</dt>
            <dd>{value(selected, reported)}</dd>
          </div>
          {posted[selected] && (
            <div>
              <dt>
                BusinessOS · {summary.days} posted{" "}
                {summary.days === 1 ? "day" : "days"}
              </dt>
              <dd>{posted[selected]}</dd>
            </div>
          )}
        </dl>
        {selected === "net" && (
          <p>Hotel revenue on the dashboard excludes tax.</p>
        )}
        {["cash", "card", "payments", "direct", "transfer"].includes(
          selected,
        ) && (
          <p>
            Payments and transfers retain their report signs and are shown for
            reference only.
          </p>
        )}
        <p>
          Only approved daily figures enter the ledger. Cumulative SynXis totals
          may include earlier dates.
        </p>
        <div className="actions">
          <a href="#transactions">Import history</a>
          <button onClick={() => dialog.current?.close()}>Close</button>
        </div>
      </dialog>
    </section>
  );
}
