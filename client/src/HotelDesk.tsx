import { fileUrl } from "./receipt";
import { useState, useEffect, type FormEvent } from "react";
import {
  ArrowRight,
  Download,
  ClipboardCheck,
  Landmark,
  Wallet,
  CalendarDays,
  History,
  ReceiptText,
} from "lucide-react";
import { money, localDay } from "./Opening";
import type { Profile } from "./main";
import "./hotelDesk.css";

type Account = {
  id: string;
  name: string;
  kind: string;
  balance: string;
  actual: string | null;
  difference: string | null;
};
type DeskData = {
  collections: { batch: string; day: string; amount: string }[];
  unconfigured: number;
  payments: {
    batch: string;
    position: number;
    posted: string;
    bank: string;
    loan: Record<string, string>;
  }[];
  testing: boolean;
  days: number;
  missing: string[];
  pending: number;
  deposits: number;
  accounts: Account[];
  categories: string[];
  tax: string;
  paid: string;
  payable: string;
  end: boolean;
  actions: {
    revision: number;
    locked: number;
    recorded_at: string;
    reason: string;
  }[];
  events: {
    id: string;
    day: string;
    kind: string;
    name: string;
    note: string;
    amount: string;
    expected: string;
    mime: string | null;
    reason: string | null;
  }[];
};
type Payout = {
  reference: string;
  processor: string;
  posted: string;
  days: string[];
  account?: string;
  net: string;
  fee: string;
  gross: string;
  issue?: string;
};
type Batch = {
  token: string;
  items: Payout[];
  filename: string;
  content: string;
};
type Run = (fn: () => Promise<string | void>) => void;
async function request<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch("/api/desk" + path, {
    cache: "no-store",
    ...(body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
  if (res.status === 404)
    throw Error(
      "Hotel Desk needs the latest server. Restart BusinessOS and refresh.",
    );
  const value = await res.json();
  if (!res.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Check the fields and try again.",
    );
  return value;
}
function download(name: string, rows: string[][]) {
  const csv = rows
    .map((line) =>
      line
        .map((value) => {
          const safe =
            /^[\s]*[=+@-]/.test(value) && !/^[-+]?\d+(\.\d+)?$/.test(value)
              ? "'" + value
              : value;
          return '"' + safe.replaceAll('"', '""') + '"';
        })
        .join(","),
    )
    .join("\r\n");
  const url = URL.createObjectURL(
    new Blob([csv + "\r\n"], { type: "text/csv;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const tabs = [
  ["Overview", ClipboardCheck],
  ["Settle deposits", Landmark],
  ["Cash & receipts", Wallet],
  ["Check balances", ReceiptText],
  ["Month end", CalendarDays],
  ["History", History],
] as const;
type Tab = (typeof tabs)[number][0];
const template = [
  "reference",
  "processor",
  "deposit_date",
  "business_date",
  "gross",
  "fee",
];
function Payouts({
  run,
  fmt,
  testing,
}: {
  run: Run;
  fmt: (v: string) => string;
  testing: boolean;
}) {
  const [batch, set] = useState<Batch>();
  const ready = batch?.items.filter((x) => !x.issue) ?? [];
  return (
    <>
      <h2>Match processor payouts</h2>
      <p>
        First import the bank credits and SynXis daily reports. Use a processor
        statement to confirm the payout dates, amounts and fees.
      </p>
      <a href="#activity">
        Open bank activity <ArrowRight size={16} />
      </a>
      {!testing ? (
        <p>Statement matching is currently available in Testing only.</p>
      ) : (
        <>
          <details>
            <summary>How to prepare a payout CSV</summary>
            <p>
              Use one line per payout and business date. Repeat the same
              reference for a combined payout. Enter Merchant Service or
              American Express, dates as YYYY-MM-DD, and amounts in hotel
              currency. Split withheld fees across the lines only once. Keep
              separately billed fees out of this file.
            </p>
            <p>
              CLC requires invoice and remittance evidence. Review it
              separately.
            </p>
            <button
              type="button"
              className="secondary"
              onClick={() => download("payouts.csv", [template])}
            >
              <Download size={16} /> Download template
            </button>
          </details>
          {!batch ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const file = new FormData(e.currentTarget).get("file") as File;
                run(async () => {
                  if (file.size > 1000000)
                    throw Error("Choose a CSV up to 1 MB.");
                  const input = {
                    content: await file.text(),
                    filename: file.name,
                  };
                  set({
                    ...input,
                    ...(await request<Batch>("/payouts", input)),
                  });
                });
              }}
            >
              <label>
                Payout statement
                <input type="file" name="file" accept=".csv" required />
              </label>
              <button>Preview matches</button>
            </form>
          ) : (
            <>
              <h3>
                {batch.filename} · {ready.length} ready ·{" "}
                {batch.items.length - ready.length} to review
              </h3>
              <p>
                Only ready matches will be linked. This never posts revenue or
                fees.
              </p>
              <div className="desk-list">
                {batch.items.map((i) => (
                  <details key={i.reference}>
                    <summary>
                      {i.posted} · {i.reference} · {fmt(i.net)} ·{" "}
                      {i.issue ?? "Ready"}
                    </summary>
                    <p>
                      {i.processor} · {i.account} · Business dates{" "}
                      {i.days.join(", ")} · Gross {fmt(i.gross)} · Fees{" "}
                      {fmt(i.fee)}
                    </p>
                  </details>
                ))}
              </div>
              <div className="actions">
                <button className="secondary" onClick={() => set(undefined)}>
                  Change file
                </button>
                <button
                  disabled={!ready.length}
                  onClick={() =>
                    run(async () => {
                      const { saved } = await request<{ saved: number }>(
                        "/payouts",
                        {
                          filename: batch.filename,
                          content: batch.content,
                          token: batch.token,
                        },
                      );
                      set(undefined);
                      return (
                        saved + " payouts linked. Use Review history to undo."
                      );
                    })
                  }
                >
                  Confirm {ready.length} matches
                </button>
              </div>
            </>
          )}
          <a href="#reviews">
            Review history <ArrowRight size={16} />
          </a>
        </>
      )}
    </>
  );
}

export function HotelDesk({ hotel }: { hotel: Profile }) {
  const today = localDay(hotel);
  const [day, selectDay] = useState(today);
  const [tab, choose] = useState<Tab>("Overview");
  const [data, set] = useState<DeskData>();
  const [refresh, update] = useState(0);
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [message, tell] = useState("");
  const [account, pick] = useState("");
  const [kind, mode] = useState("Cash expense");
  const [parts, split] = useState(1);
  const format = money(hotel.currency);
  const fmt = (v: string) => format(BigInt(v));
  const digits =
    new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: hotel.currency,
    }).resolvedOptions().maximumFractionDigits ?? 2;
  const decimal = (v: string) => {
    const n = BigInt(v);
    const s = String(n < 0n ? -n : n).padStart(digits + 1, "0");
    return (
      (n < 0n ? "-" : "") +
      (digits ? s.slice(0, -digits) + "." + s.slice(-digits) : s)
    );
  };
  useEffect(() => {
    let live = true;
    set(undefined);
    fail("");
    request<DeskData>("?day=" + day)
      .then((v) => {
        if (live) set(v);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [day, refresh]);
  const run: Run = async (fn) => {
    if (busy) return;
    wait(true);
    fail("");
    tell("");
    try {
      const result = await fn();
      if (result) {
        tell(result);
        update((n) => n + 1);
        split(1);
      }
    } catch (e) {
      fail(e instanceof Error ? e.message : "Try again.");
    } finally {
      wait(false);
    }
  };
  function go(next: Tab) {
    choose(next);
    pick("");
    split(1);
    fail("");
    tell("");
  }
  const accounts =
    data?.accounts.filter(
      (a) =>
        tab !== "Cash & receipts" || ["Cash", "Petty cash"].includes(a.kind),
    ) ?? [];
  const selected = accounts.find((a) => a.id === account) ?? accounts[0];
  const locked = !!data?.actions[0]?.locked;
  const unresolved = accounts.filter((a) => a.difference !== "0").length;
  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (!selected) return;
    const payload = {
      account: selected.id,
      day,
      amount: form.get("amount"),
      note: form.get("note"),
      expected: selected.balance,
    };
    run(async () => {
      if (tab === "Check balances") {
        await request("/check", payload);
        return "Balance check saved. The ledger was not adjusted.";
      }
      const amounts = form.getAll("part");
      const file = form.get("receipt") as File;
      await request("/cash", {
        ...payload,
        kind,
        confirmed: form.has("confirm"),
        destination: form.get("destination"),
        receipt: file?.size ? await fileUrl(file) : null,
        splits: form.getAll("category").map((category, i) => ({
          category,
          amount: parts === 1 ? payload.amount : amounts[i],
        })),
      });
      return kind + " posted. See History for the receipt or undo.";
    });
  }
  async function exportMonth() {
    const response = await fetch(
      "/api/imports/operating-result?through=" + day + "&details=true",
      { cache: "no-store" },
    );
    if (!response.ok || !data) throw Error("Unable to export this period.");
    const report = await response.json();
    const rows = [
      ["Posted activity", day, hotel.currency, "Preliminary"],
      [
        "Revenue excluding tax",
        report.revenue == null ? "" : decimal(report.revenue),
      ],
      [
        "Operating expenses",
        report.expenses == null ? "" : decimal(report.expenses),
      ],
      [
        "Preliminary profit",
        report.profit == null ? "" : decimal(report.profit),
      ],
      ["Tax collected", decimal(data.tax)],
      ["Tax remitted", decimal(data.paid)],
      ["Missing days", data.missing.join(", ")],
      ["Date", "Category", "Account", "Description", "Amount"],
    ];
    for (const item of report.items)
      for (const row of item.transactions)
        rows.push([
          row.date,
          item.category,
          row.account,
          row.description,
          decimal(row.minor),
        ]);
    download("hotel-" + day + ".csv", rows);
  }
  return (
    <div className="hotel-desk">
      <div className="line heading">
        <h1>Hotel Desk</h1>
        <label>
          Business date{" "}
          <input
            type="date"
            required
            value={day}
            max={today}
            disabled={busy}
            onChange={(e) => {
              if (e.target.value && e.target.validity.valid) {
                selectDay(e.target.value);
                tell("");
              }
            }}
          />
        </label>
      </div>
      <div className="desk-tools">
        {tabs.map(([title, Icon]) => (
          <button
            disabled={busy}
            key={title}
            aria-pressed={tab === title}
            onClick={() => go(title)}
          >
            <Icon size={16} />
            {title}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert">
          {error}{" "}
          <button className="secondary" onClick={() => update((n) => n + 1)}>
            Refresh
          </button>
        </p>
      )}
      {message && <p role="status">{message}</p>}
      {!data && !error && <p role="status">Loading hotel records…</p>}
      {data && (
        <section key={tab + day}>
          <fieldset disabled={busy}>
            {tab === "Overview" && (
              <>
                <h2>Daily checklist</h2>
                <p>Month to date through {day}. Choose a task to continue.</p>
                <a href="#upload">
                  Upload daily reports and statements <ArrowRight size={16} />
                </a>
                <a href="#pending">
                  Review transactions · {data.pending} unresolved this month{" "}
                  <ArrowRight size={16} />
                </a>
                {data.unconfigured > 0 && (
                  <a href="#accounts">
                    {data.unconfigured} accounts need an opening balance
                  </a>
                )}
                {data.collections.length > 0 && (
                  <details>
                    <summary>
                      Review SynXis cash · {data.collections.length} days
                    </summary>
                    <p>
                      Record verified cash against the hotel receivable. Revenue
                      stays unchanged. Select the drawer that received the
                      money.
                    </p>
                    {data.collections.map((c) => (
                      <form
                        key={c.batch}
                        onSubmit={(e) => {
                          e.preventDefault();
                          const account = new FormData(e.currentTarget).get(
                            "drawer",
                          );
                          run(async () => {
                            await request("/collect", {
                              ...c,
                              account,
                              confirmed: true,
                            });
                            return "Cash recorded against the hotel receivable.";
                          });
                        }}
                      >
                        <label>
                          {c.day} · {fmt(c.amount)}
                          <select required name="drawer" defaultValue="">
                            <option value="">Choose a drawer</option>
                            {accounts
                              .filter((a) =>
                                ["Cash", "Petty cash"].includes(a.kind),
                              )
                              .map((a) => (
                                <option key={a.id} value={a.id}>
                                  {a.name}
                                </option>
                              ))}
                          </select>
                        </label>
                        <button>Confirm cash</button>
                      </form>
                    ))}
                  </details>
                )}
                {data.payments.map((p) => (
                  <details key={p.batch + p.position}>
                    <summary>
                      Review loan · {p.posted} · {p.bank} · {fmt(p.loan.amount)}
                    </summary>
                    <p>
                      {p.loan.name} · {p.loan.date} · {p.loan.filename}
                    </p>
                    <p>
                      Principal {fmt(p.loan.principal)} · Interest{" "}
                      {fmt(p.loan.interest)} · Escrow {fmt(p.loan.escrow)} ·
                      Late charge {fmt(p.loan["late charge"])}
                    </p>
                    <p>
                      Remaining principal {fmt(p.loan.balance)}. Only interest
                      and late fees affect expenses.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        run(async () => {
                          await request("/loan", {
                            batch: p.batch,
                            position: p.position,
                            loan: p.loan,
                            confirmed: true,
                          });
                          return "Loan payment posted. See Hotel Desk history to undo.";
                        });
                      }}
                    >
                      <label className="check">
                        <input type="checkbox" required />I checked this payment
                        against the lender statement.
                      </label>
                      <button>Post loan payment</button>
                    </form>
                  </details>
                ))}
                <button className="plain" onClick={() => go("Settle deposits")}>
                  Settle deposits · {data.deposits} pending this month{" "}
                  <ArrowRight size={16} />
                </button>
                <button className="plain" onClick={() => go("Cash & receipts")}>
                  Record cash expenses or transfers <ArrowRight size={16} />
                </button>
                <button className="plain" onClick={() => go("Check balances")}>
                  Check balances · {unresolved} outstanding for this date{" "}
                  <ArrowRight size={16} />
                </button>
                <button className="plain" onClick={() => go("Month end")}>
                  Review month and export <ArrowRight size={16} />
                </button>
                <p>
                  {data.days} daily reports · {data.missing.length} missing ·
                  Journal {locked ? "locked" : "open"}
                </p>
                {!accounts.length && (
                  <a href="#accounts">Set up accounts and opening balances</a>
                )}
              </>
            )}
            {tab === "Settle deposits" && (
              <Payouts run={run} fmt={fmt} testing={data.testing} />
            )}
            {(tab === "Check balances" || tab === "Cash & receipts") && (
              <>
                <h2>{tab}</h2>
                {accounts.length === 0 ? (
                  <a href="#accounts">
                    Add{" "}
                    {tab === "Cash & receipts"
                      ? "a cash or petty cash account"
                      : "an account"}{" "}
                    with a verified opening balance
                  </a>
                ) : (
                  <>
                    {tab === "Check balances" && (
                      <>
                        <p>
                          Compare the day’s closing statement or physical count
                          with the ledger. Differences stay visible until
                          reviewed.
                        </p>
                        {accounts.map((a) => (
                          <div className="cost-line" key={a.id}>
                            <span>
                              {a.name} · {fmt(a.balance)}
                            </span>
                            <span>
                              {a.actual === null
                                ? "Unchecked"
                                : a.difference === "0"
                                  ? "Balanced"
                                  : "Difference " + fmt(a.difference!)}
                            </span>
                          </div>
                        ))}
                      </>
                    )}
                    {locked ? (
                      <p>Reopen the journal to change this month.</p>
                    ) : (
                      <form onSubmit={save} key={selected.id + kind}>
                        <label>
                          Account
                          <select
                            value={selected.id}
                            onChange={(e) => pick(e.target.value)}
                          >
                            {accounts.map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.name} · {fmt(a.balance)}
                              </option>
                            ))}
                          </select>
                        </label>
                        {tab === "Cash & receipts" && (
                          <label>
                            Activity
                            <select
                              value={kind}
                              onChange={(e) => {
                                mode(e.target.value);
                                split(1);
                              }}
                            >
                              <option>Cash expense</option>
                              <option>Cash transfer</option>
                            </select>
                          </label>
                        )}
                        <label>
                          {tab === "Check balances"
                            ? "Closing balance or count"
                            : "Amount"}
                          <input
                            required
                            name="amount"
                            inputMode="decimal"
                            placeholder="0.00"
                          />
                        </label>
                        <label>
                          Reference or description
                          <input
                            required
                            name="note"
                            maxLength={180}
                            placeholder="Statement or receipt reference"
                          />
                        </label>
                        {tab === "Cash & receipts" && (
                          <>
                            {kind === "Cash transfer" ? (
                              <label>
                                Destination
                                <select required name="destination">
                                  <option value="">Select cash account</option>
                                  {accounts
                                    .filter((a) => a.id !== selected.id)
                                    .map((a) => (
                                      <option key={a.id} value={a.id}>
                                        {a.name}
                                      </option>
                                    ))}
                                </select>
                              </label>
                            ) : (
                              <>
                                {Array.from({ length: parts }, (_, i) => (
                                  <div className="desk-split" key={i}>
                                    <label>
                                      Category
                                      <select name="category" required>
                                        <option value="">
                                          Choose a category
                                        </option>
                                        {data.categories.map((c) => (
                                          <option key={c}>{c}</option>
                                        ))}
                                      </select>
                                    </label>
                                    {parts > 1 && (
                                      <label>
                                        Split amount
                                        <input
                                          name="part"
                                          inputMode="decimal"
                                          required
                                        />
                                      </label>
                                    )}
                                  </div>
                                ))}
                                <div className="actions">
                                  <button
                                    type="button"
                                    className="secondary"
                                    disabled={parts === 20}
                                    onClick={() => split(parts + 1)}
                                  >
                                    Split expense
                                  </button>
                                  {parts > 1 && (
                                    <button
                                      type="button"
                                      className="secondary"
                                      onClick={() => split(parts - 1)}
                                    >
                                      Remove last split
                                    </button>
                                  )}
                                </div>
                              </>
                            )}
                            <label>
                              Receipt (optional)
                              <input
                                name="receipt"
                                type="file"
                                accept="image/jpeg,image/png,application/pdf"
                              />
                            </label>
                            <label className="check">
                              <input name="confirm" type="checkbox" required />I
                              verified this cash activity and it has not been
                              posted already.
                            </label>
                          </>
                        )}
                        <button>
                          {tab === "Check balances"
                            ? "Save check"
                            : "Post cash activity"}
                        </button>
                      </form>
                    )}
                  </>
                )}
              </>
            )}
            {tab === "Month end" && (
              <>
                <h2>Month through {day}</h2>
                <p>
                  {data.days} posted SynXis days · {data.pending} unresolved
                  bank or card rows
                </p>
                {data.missing.length > 0 && (
                  <details>
                    <summary>
                      {data.missing.length} missing business dates
                    </summary>
                    <p>{data.missing.join(", ")}</p>
                  </details>
                )}
                {[
                  ["Tax collected", data.tax],
                  ["Tax remitted", data.paid],
                  ["Tax payable through date", data.payable],
                ].map(([title, value]) => (
                  <div className="cost-line" key={title}>
                    <span>{title}</span>
                    <strong>{fmt(value)}</strong>
                  </div>
                ))}
                <button className="secondary" onClick={() => run(exportMonth)}>
                  <Download size={16} /> Export posted results
                </button>
                <h3>Journal {locked ? "locked" : "open"}</h3>
                <p>
                  Locking prevents new postings and reversals in this month. It
                  does not certify tax filings or complete reconciliation.
                </p>
                {!locked &&
                (!data.end ||
                  day >= today ||
                  unresolved > 0 ||
                  data.unconfigured > 0 ||
                  data.collections.length > 0 ||
                  !accounts.length ||
                  data.missing.length > 0 ||
                  data.pending > 0) ? (
                  <p>
                    Choose the last day of a completed month. Finish missing
                    reports, transaction reviews and balance checks before
                    locking.
                  </p>
                ) : (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const reason = new FormData(e.currentTarget).get(
                        "reason",
                      );
                      run(async () => {
                        await request("/lock", {
                          month: day.slice(0, 7),
                          reason,
                          locked: !locked,
                          revision: data.actions.length,
                        });
                        return locked ? "Journal reopened." : "Journal locked.";
                      });
                    }}
                  >
                    <label>
                      Reason
                      <input name="reason" required maxLength={200} />
                    </label>
                    <label className="check">
                      <input type="checkbox" required />I verified the records
                      and authorize this change.
                    </label>
                    <button>
                      {locked ? "Reopen journal" : "Lock journal"}
                    </button>
                  </form>
                )}
                {data.actions.map((a) => (
                  <p key={a.revision}>
                    {a.recorded_at} UTC · {a.locked ? "Locked" : "Reopened"} ·{" "}
                    {a.reason}
                  </p>
                ))}
              </>
            )}
            {tab === "History" && (
              <>
                <h2>Cash and balance checks</h2>
                <a href="#reviews">
                  Import and settlement history <ArrowRight size={16} />
                </a>
                {!data.events.length && (
                  <p>No desk records for this month through {day}.</p>
                )}
                {data.events.map((e) => (
                  <details key={e.id}>
                    <summary>
                      {e.day} · {e.kind} · {e.name} · {fmt(e.amount)}{" "}
                      {e.reason ? "· Undone" : ""}
                    </summary>
                    <p>
                      {e.note} · Ledger at entry {fmt(e.expected)}
                    </p>
                    {e.mime && (
                      <a href={"/api/desk/receipt/" + e.id}>Download receipt</a>
                    )}
                    {e.reason ? (
                      <p>Undone · {e.reason}</p>
                    ) : (
                      !locked && (
                        <form
                          onSubmit={(ev) => {
                            ev.preventDefault();
                            const reason = new FormData(ev.currentTarget).get(
                              "reason",
                            );
                            run(async () => {
                              await request("/undo/" + e.id, { reason });
                              return "Decision undone.";
                            });
                          }}
                        >
                          <label>
                            Reason for undo
                            <input required name="reason" maxLength={200} />
                          </label>
                          <button>Confirm undo</button>
                        </form>
                      )
                    )}
                  </details>
                ))}
              </>
            )}
          </fieldset>
        </section>
      )}
    </div>
  );
}
