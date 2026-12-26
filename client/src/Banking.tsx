import { fileUrl } from "./receipt";
import { useEffect, useRef, useState } from "react";
import { Input } from "./components/ui/input";
import { money } from "./Opening";
import "./banking.css";

type Credit = {
  mode: string;
  category: string;
  historical: boolean;
  posted?: string;
  description?: string;
  remaining?: string;
  sale_row?: number;
};
type Row = {
  split?: Record<string, string>;
  receipt?: boolean;
  processor?: string;
  settlement_id?: string;
  settlement_revision?: number;
  payout?: string;
  settlement_fee?: string;
  allocations?: { day: string; filename: string; gross: string }[];
  refund_id?: string;
  refund_for?: string;
  refunded?: string;
  original_batch?: string;
  original_position?: number;
  revision?: number;
  resolution?: "duplicate" | "separate";
  reviewed_at?: string;
  position: number;
  batch: string;
  account_name: string;
  account_id: string;
  source: string;
  filename: string;
  currency: string;
  posted: string;
  occurred: string;
  description: string;
  amount: string;
  balance: string;
  status: string;
  issue: string;
  kind: string;
  reference: string;
  identifier?: string;
  loan?: Record<string, string>;
  loan_review?: boolean;
  suggestion: string;
  category: string;
  decision: string;
  expense_id?: string;
  expense_label?: boolean;
  expense_blocked?: boolean;
  expense_revision?: number;
  owner_id?: string;
  owner_option?: string;
  owner_revision?: number;
  owner_historical?: boolean;
  owner_suggested?: boolean;
  partner?: string;
  match_kind?: string;
  second?: Row;
  historical?: boolean;
};
type Result = {
  historical: number;
  rows: Row[];
  currency: string;
  running: { checked: number; differences: number[] } | null;
};
const titles = {
  posted: "Posting date",
  description: "Description",
  amount: "Signed amount",
  occurred: "Transaction date",
  balance: "Running balance",
  kind: "Type",
  category: "Category",
  reference: "Check / reference",
  identifier: "Unique transaction ID",
};
type Mapping = Record<keyof typeof titles, string> & {
  invert: boolean;
  day_first: boolean;
};
export type BankAccount = {
  bank_through?: string | null;
  id: string;
  name: string;
  kind: string;
  opening?: { as_of: string } | null;
  pending_deposits?: { id: string; minor: string; since: string }[];
};

async function api<T>(route: string, body?: unknown): Promise<T> {
  const res = await fetch(
    "/api/banking" + route,
    body
      ? {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  const result = await res.json();
  if (!res.ok)
    throw Error(
      typeof result.detail === "string"
        ? result.detail
        : "Check your column mapping.",
    );
  return result;
}
function useTask() {
  const [error, report] = useState("");
  const [busy, wait] = useState(false);
  async function run(fn: () => Promise<void>) {
    if (busy) return;
    report("");
    wait(true);
    try {
      await fn();
    } catch (e) {
      report(e instanceof Error ? e.message : "Unable to reach local storage.");
    } finally {
      wait(false);
    }
  }
  return { run, error, busy };
}

export function Process({
  batch,
  headers,
  done,
}: {
  batch: string;
  headers: string[];
  done: () => void;
}) {
  const [mapping, set] = useState<Mapping>();
  const [saved, remember] = useState(false);
  const [result, preview] = useState<Result>();
  const { busy, error, run } = useTask();
  function load() {
    void run(async () => {
      const options = await api<{ mapping: Mapping; saved: boolean }>(
        "/" + batch,
      );
      set(options.mapping);
      remember(options.saved);
    });
  }
  return (
    <div className="bank">
      {!mapping ? (
        <button disabled={busy} onClick={load}>
          Process transactions
        </button>
      ) : (
        <>
          <h3>{saved ? "Saved column mapping" : "Confirm column mapping"}</h3>
          <p>
            Check the dates and signs before processing. Only map a transaction
            ID if the bank guarantees it is unique.
          </p>
          <fieldset disabled={busy} onChange={() => preview(undefined)}>
            <div className="mapping">
              {Object.entries(titles).map(([k, label]) => {
                const key = k as keyof typeof titles;
                return (
                  <label key={key}>
                    {label}
                    <select
                      value={mapping[key]}
                      onChange={(e) =>
                        set({ ...mapping, [key]: e.target.value })
                      }
                    >
                      <option value="">
                        {["posted", "description", "amount"].includes(key)
                          ? "Choose column"
                          : "Not mapped"}
                      </option>
                      {headers.map((h) => (
                        <option key={h}>{h}</option>
                      ))}
                    </select>
                  </label>
                );
              })}
            </div>
            <div className="mapping">
              <label>
                Date format
                <select
                  value={mapping.day_first ? "day" : "month"}
                  onChange={(e) =>
                    set({ ...mapping, day_first: e.target.value === "day" })
                  }
                >
                  <option value="month">
                    Month first (MM/DD/YYYY or MM-DD-YYYY) or ISO
                  </option>
                  <option value="day">
                    Day first (DD/MM/YYYY or DD-MM-YYYY) or ISO
                  </option>
                </select>
              </label>
              <label>
                Positive amounts
                <select
                  value={mapping.invert ? "out" : "in"}
                  onChange={(e) =>
                    set({ ...mapping, invert: e.target.value === "out" })
                  }
                >
                  <option value="in">Deposits or card credits</option>
                  <option value="out">Withdrawals or card charges</option>
                </select>
              </label>
            </div>
          </fieldset>
          {!result ? (
            <button
              disabled={busy}
              onClick={() =>
                run(async () =>
                  preview(await api<Result>("/" + batch + "/preview", mapping)),
                )
              }
            >
              Preview transactions
            </button>
          ) : (
            <>
              <p>
                {result.rows.length} source rows · {result.currency}.{" "}
                {result.running
                  ? result.running.differences.length
                    ? "Running balance differences at rows " +
                      result.running.differences.slice(0, 10).join(", ")
                    : result.running.checked + " adjacent balances agree."
                  : "Running balance check unavailable."}{" "}
                This check does not reconcile a statement.
              </p>
              {result.historical > 0 && (
                <p>
                  {result.historical} rows predate the opening balance. They
                  will be available for reference only.
                </p>
              )}
              <Rows rows={result.rows} currency={result.currency} />
              <p>
                Processing saves this mapping and queues transactions for
                review. No balance changes until individual approval.
              </p>
              <button
                disabled={
                  busy || result.rows.some((r) => r.status === "Invalid")
                }
                onClick={() =>
                  run(async () => {
                    await api("/" + batch + "/process", mapping);
                    done();
                  })
                }
              >
                Save to activity
              </button>
            </>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

function flowLabel(r: Row) {
  const incoming = BigInt(r.amount) > 0;
  return r.source === "Credit card"
    ? incoming
      ? "Credit"
      : "Charge"
    : incoming
      ? "Money in"
      : "Money out";
}

function Rows({
  rows,
  currency,
  select,
}: {
  rows: Row[];
  currency?: string;
  select?: (r: Row) => void;
}) {
  const [term, search] = useState("");
  const [status, filter] = useState(
    rows.some((r) => r.status === "Invalid") ? "Invalid" : "",
  );
  const [account, pick] = useState("");
  const [flow, direction] = useState("");
  const [page, turn] = useState(0);
  const reviewExpense = (r: Row) =>
    r.expense_label ||
    (r.status === "Pending" &&
      !r.expense_blocked &&
      !r.owner_suggested &&
      BigInt(r.amount) < 0n);
  const reviewCount = select ? rows.filter(reviewExpense).length : 0;
  const deposits = rows.filter((r) => r.processor && !r.settlement_id);
  const filtered = rows.filter(
    (r) =>
      (!account || r.account_id === account) &&
      (!status ||
        (status === "settlement-review"
          ? !!r.processor && !r.settlement_id
          : status === "expense-review"
            ? reviewExpense(r)
            : r.status === status)) &&
      (!flow || (r.amount && (BigInt(r.amount) > 0 ? "in" : "out") === flow)) &&
      [
        r.description,
        r.posted,
        r.owner_suggested ? r.owner_option : r.decision,
        r.suggestion,
        r.loan?.name,
        r.reference,
        r.filename,
        r.category,
      ]
        .join(" ")
        .toLowerCase()
        .includes(term.toLowerCase()),
  );
  const start = Math.min(
    page * 25,
    Math.max(0, Math.floor((filtered.length - 1) / 25) * 25),
  );
  const options = new Map(rows.map((r) => [r.account_id, r.account_name]));
  const fmt = money(currency || rows[0]?.currency || "USD");
  return (
    <>
      <div className="bank-filters" onChange={() => turn(0)}>
        <Input
          type="search"
          aria-label="Search activity"
          placeholder="Search activity"
          value={term}
          onChange={(e) => search(e.target.value)}
        />
        {select && (
          <select
            aria-label="Activity account"
            value={account}
            onChange={(e) => pick(e.target.value)}
          >
            <option value="">All accounts</option>
            {Array.from(options).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        )}
        <select
          aria-label="Flow"
          value={flow}
          onChange={(e) => direction(e.target.value)}
        >
          <option value="">All flows</option>
          <option value="in">Deposits / credits</option>
          <option value="out">Withdrawals / charges</option>
        </select>
        <select
          aria-label="Activity status"
          value={status}
          onChange={(e) => filter(e.target.value)}
        >
          <option value="">All statuses</option>
          {select && (
            <option value="expense-review">
              Expense review ({reviewCount})
            </option>
          )}
          {select &&
            (deposits.length > 0 || status === "settlement-review") && (
              <option value="settlement-review">
                Merchant deposits ({deposits.length})
              </option>
            )}
          {Array.from(new Set([...rows.map((r) => r.status), status]))
            .filter(
              (s) => s && s !== "expense-review" && s !== "settlement-review",
            )
            .map((s) => (
              <option key={s} value={s}>
                {s} ({rows.filter((r) => r.status === s).length})
              </option>
            ))}
        </select>
      </div>
      {status === "settlement-review" && (
        <p>
          Unmatched deposits ·{" "}
          {fmt(filtered.reduce((sum, r) => sum + BigInt(r.amount), 0n))}. Select
          a deposit to review settlement evidence.
        </p>
      )}
      {!filtered.length && <p>No transactions match those filters.</p>}
      <div className="line">
        <p>
          {filtered.length ? start + 1 : 0}–
          {Math.min(start + 25, filtered.length)} of {filtered.length} rows
        </p>
        {filtered.length > 25 && (
          <div className="actions">
            <button
              className="secondary"
              disabled={!start}
              onClick={() => turn(start / 25 - 1)}
            >
              Previous
            </button>
            <button
              className="secondary"
              disabled={start + 25 >= filtered.length}
              onClick={() => turn(start / 25 + 1)}
            >
              Next
            </button>
          </div>
        )}
      </div>
      {!!filtered.length && (
        <div
          className={
            select ? "activity-head transaction-grid" : "activity-head"
          }
        >
          <span>Date</span>
          <span>Description</span>
          {select && <span>Account</span>}
          <span className="signed">Amount</span>
          <span>Status</span>
        </div>
      )}
      {filtered.slice(start, start + 25).map((r) => {
        const body = r.issue ? (
          <span role="alert">
            Row {r.position} · {r.issue}
          </span>
        ) : (
          <>
            <span>
              {r.posted}
              {!select && <small>Row {r.position}</small>}
            </span>
            <span>
              <span className={select ? "activity-description" : undefined}>
                {r.description}
              </span>
              {!select && (
                <small>
                  {[r.suggestion, r.kind, r.reference]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              )}
            </span>
            {select && <span>{r.account_name}</span>}
            <span className="signed">
              {fmt(BigInt(r.amount))}
              {!select && <small>{flowLabel(r)}</small>}
            </span>
            <span>
              {r.owner_suggested
                ? r.owner_option + "?"
                : r.processor && !r.settlement_id
                  ? "Awaiting settlement"
                  : r.owner_id || r.expense_id
                    ? r.decision
                    : r.status}
            </span>
          </>
        );
        const key = r.batch + ":" + r.position;
        return select ? (
          <button
            key={key}
            className="activity-row transaction-grid"
            onClick={() => select(r)}
          >
            {body}
          </button>
        ) : (
          <div key={key} className="activity-row">
            {body}
          </div>
        );
      })}
    </>
  );
}

function expectedMatches(
  account: BankAccount,
  deposit: { minor: string; since: string },
  rows: Row[],
) {
  return rows.filter(
    (r) =>
      r.account_id === account.id &&
      r.source === "Bank" &&
      r.amount === deposit.minor &&
      r.posted >= deposit.since &&
      ["Pending", "Possible duplicate"].includes(r.status),
  );
}

type Deposit = NonNullable<BankAccount["pending_deposits"]>[number];

export function DepositList({
  accounts,
  rows,
  currency,
  open,
}: {
  accounts: BankAccount[];
  rows?: Row[];
  currency: string;
  open: (id: string) => void;
}) {
  const fmt = money(currency);
  const deposits = accounts.flatMap(
    (account) =>
      account.pending_deposits?.map((deposit) => ({ account, deposit })) ?? [],
  );
  if (!deposits.length) return null;
  return (
    <div className="deposit-list">
      <h3>Pending merchant deposits</h3>
      <div className="activity-head transaction-grid">
        <span>Date</span>
        <span>Description</span>
        <span>Account</span>
        <span className="signed">Amount</span>
        <span>Status</span>
      </div>
      {deposits.map(({ account, deposit }) => (
        <button
          className="activity-row transaction-grid"
          key={deposit.id}
          onClick={() => open(deposit.id)}
        >
          <span>{deposit.since}</span>
          <span>Merchant deposit</span>
          <span>{account.name}</span>
          <span className="signed">{fmt(BigInt(deposit.minor))}</span>
          <span>
            {!rows
              ? "Pending"
              : expectedMatches(account, deposit, rows).length
                ? "Possible match"
                : "Awaiting bank credit"}
          </span>
        </button>
      ))}
    </div>
  );
}

function DepositDetails({
  account,
  deposit,
  rows,
  currency,
  select,
  close,
}: {
  account: BankAccount;
  deposit: Deposit;
  rows: Row[];
  currency: string;
  select: (r: Row) => void;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  const matches = expectedMatches(account, deposit, rows);
  const fmt = money(currency);
  return (
    <dialog
      className="waiting"
      aria-label="Merchant deposit details"
      ref={ref}
      onCancel={close}
    >
      <div className="line">
        <div>
          <span className="badge">
            {matches.length ? "Possible match" : "Awaiting bank credit"}
          </span>
          <h3>Merchant deposit</h3>
        </div>
        <strong>{fmt(BigInt(deposit.minor))}</strong>
      </div>
      <dl>
        <div>
          <dt>Expected in</dt>
          <dd>{account.name}</dd>
        </div>
        <div>
          <dt>Pending since</dt>
          <dd>{deposit.since}</dd>
        </div>
        <div>
          <dt>Latest processed activity</dt>
          <dd>{account.bank_through || "No bank activity"}</dd>
        </div>
      </dl>
      {matches.length ? (
        <>
          <p>
            These credits have the same account and amount. Confirm the
            settlement details before linking a credit.
          </p>
          {matches.map((m) => (
            <button
              key={m.batch + ":" + m.position}
              className="entry"
              onClick={() => {
                close();
                select(m);
              }}
            >
              <span className="grow">
                {m.description}
                <small>
                  {m.posted} · {fmt(BigInt(m.amount))}
                </small>
              </span>
              Review match
            </button>
          ))}
        </>
      ) : (
        <p>
          No matching credit in the processed activity yet. BusinessOS will
          check again when you process new transactions.
        </p>
      )}
      <p>
        The pending item adds nothing to cash or revenue. A posted bank credit
        may already be included in the bank balance.
      </p>

      <div className="actions">
        <button className="secondary" onClick={close}>
          Close
        </button>
      </div>
    </dialog>
  );
}

function needsReview(r: Row) {
  return (
    !!r.owner_suggested ||
    ["Pending", "Possible duplicate", "Historical review"].includes(r.status)
  );
}
export async function pendingTransactions() {
  return (await api<Row[]>(""))
    .filter(needsReview)
    .sort((a, b) => b.posted.localeCompare(a.posted));
}
export function Activity({
  initialRow,
  initialDeposit,
  accounts,
  pending,
  currency,
  reload,
  accountStatus,
}: {
  accounts: BankAccount[];
  pending: boolean;
  currency: string;
  reload: () => Promise<void>;
  accountStatus: string;
  initialDeposit?: string;
  initialRow?: string;
}) {
  const [rows, set] = useState<Row[]>([]);
  const [row, select] = useState<Row>();
  const [depositId, openDeposit] = useState(initialDeposit);
  const owner = accounts.find((a) =>
    a.pending_deposits?.some((p) => p.id === depositId),
  );
  const deposit = owner?.pending_deposits?.find((p) => p.id === depositId);
  const [loaded, ready] = useState(false);
  const { busy, error, run } = useTask();
  async function load(target?: string) {
    const data = (await api<Row[]>("")).sort((a, b) =>
      b.posted.localeCompare(a.posted),
    );
    set(data);
    if (target) {
      const item = data.find(
        (r) => needsReview(r) && r.batch + ":" + r.position === target,
      );
      if (item) select(item);
      else tell("This item is no longer pending.");
    }
    ready(true);
  }
  function refresh() {
    void run(async () => {
      await Promise.all([load(), reload()]);
    });
  }
  useEffect(() => {
    void run(() => load(initialRow));
  }, []);
  const queue = rows.filter(needsReview);
  const visible = pending ? queue : rows;
  const [notice, tell] = useState("");
  const related = row?.original_batch
    ? rows.filter(
        (other) =>
          other.batch === row.original_batch &&
          other.position === row.original_position,
      )
    : [];
  return (
    <section className="bank">
      <div className="line">
        <h2>{pending ? "Review center" : "Bank & card activity"}</h2>
        <button className="secondary" disabled={busy} onClick={refresh}>
          Refresh
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {!error && (!loaded || busy || accountStatus) && (
        <p role="status">{accountStatus || "Loading activity…"}</p>
      )}
      {/* Keep Rows mounted across saves so its filters and page survive refresh. */}
      {loaded && (
        <div
          inert={busy || !!accountStatus || !!error}
          hidden={!!error || (!!accountStatus && !busy)}
        >
          {notice && <p role="status">{notice}</p>}
          {pending && (
            <>
              <DepositList
                accounts={accounts}
                rows={rows}
                currency={currency}
                open={openDeposit}
              />
              {owner && deposit && (
                <DepositDetails
                  account={owner}
                  deposit={deposit}
                  rows={rows}
                  currency={currency}
                  select={select}
                  close={() => openDeposit(undefined)}
                />
              )}
              <h3 className="mt-3">
                Imported items to review ({queue.length})
              </h3>
              <p>
                Unposted items and possible duplicates appear here. Historical
                activity stays in{" "}
                <a className="history-link" href="#activity">
                  Activity
                </a>
                .
              </p>
            </>
          )}
          {!visible.length ? (
            <p>
              {pending
                ? "No imported transactions need review."
                : "Open a bank or card file in Import history and choose Process transactions."}
            </p>
          ) : (
            <>
              {!pending && (
                <p>Select a row to review its source and accounting effect.</p>
              )}
              <Rows rows={visible} select={select} />
            </>
          )}
          {row && (
            <Review
              row={row}
              related={related}
              account={accounts.find((a) => a.id === row.account_id)}
              close={() => select(undefined)}
              done={(message) => {
                tell(message || "");
                select(undefined);
                refresh();
              }}
            />
          )}
        </div>
      )}
    </section>
  );
}
type ReportDay = {
  batch: string;
  day: string;
  filename: string;
  total: string;
  remaining: string;
};
function Settlement({
  row,
  path,
  done,
}: {
  row: Row;
  path: string;
  done: (message: string) => void;
}) {
  const [reports, setReports] = useState<ReportDay[]>();
  const [values, change] = useState<Record<string, string>>({});
  const [fee, setFee] = useState("0");
  const [reference, setReference] = useState("");
  const [confirmed, confirm] = useState(false);
  const { run, busy, error } = useTask();
  const fmt = money(row.currency);
  const route = path + "/settlement";
  useEffect(() => {
    if (row.processor !== "CLC" && !row.settlement_id)
      void run(async () => setReports(await api<ReportDay[]>(route)));
  }, [route]);
  if (row.settlement_id)
    return (
      <div className="comparison">
        <h3>Reconciled · {row.payout}</h3>
        {row.allocations?.map((a) => (
          <p key={a.day}>
            {a.day} · {a.filename} · {fmt(BigInt(a.gross))}
          </p>
        ))}
        <p>
          Withheld fees {fmt(BigInt(row.settlement_fee!))}. Undo in Review
          history.
        </p>
      </div>
    );
  if (row.processor === "CLC")
    return (
      <p>
        CLC direct billing requires remittance and invoice details. This deposit
        is excluded from card payment matching.
      </p>
    );
  if (!reports)
    return (
      <p role={error ? "alert" : "status"}>
        {error || "Checking SynXis payments…"}
      </p>
    );
  if (!reports.length)
    return (
      <p>
        No unallocated SynXis card payments on or before this deposit. Check
        daily report coverage and the processor statement.
      </p>
    );
  const digits =
    new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: row.currency,
    }).resolvedOptions().maximumFractionDigits ?? 2;
  function units(value: string) {
    const [whole, decimal = ""] = value.split(".");
    if (!/^\d{1,18}(\.\d+)?$/.test(value) || decimal.length > digits)
      return -1n;
    return BigInt(whole + decimal.padEnd(digits, "0"));
  }
  const chosen = reports.filter((d) => d.batch in values);
  const allocations = Object.fromEntries(
    chosen.map((d) => [d.batch, units(values[d.batch]).toString()]),
  );
  const net =
    chosen.reduce((sum, d) => sum + units(values[d.batch]), 0n) - units(fee);
  const valid =
    units(fee) >= 0n &&
    chosen.every(
      (d) =>
        units(values[d.batch]) > 0n &&
        units(values[d.batch]) <= BigInt(d.remaining),
    );
  const difference = BigInt(row.amount) - net;
  const eligible =
    valid && difference === 0n && confirmed && reference.trim() !== "";
  return (
    <form
      className="comparison"
      onSubmit={(e) => {
        e.preventDefault();
        if (eligible)
          void run(async () => {
            await api(route, {
              reference,
              confirmed,
              revision: row.settlement_revision ?? 0,
              fee: units(fee).toString(),
              allocations,
            });
            done("Settlement linked. Revenue and balances unchanged.");
          });
      }}
    >
      <h3>{row.processor} · SynXis card payments</h3>
      <p>
        Use the processor statement to select business dates and enter gross
        amounts. A daily total alone cannot verify a payout.
      </p>
      <label>
        Business date
        <select
          value=""
          onChange={(e) => change({ ...values, [e.target.value]: "0" })}
        >
          <option disabled value="">
            Add a report
          </option>
          {reports.map((d) => (
            <option key={d.batch} value={d.batch} disabled={d.batch in values}>
              {d.day} · {fmt(BigInt(d.remaining))} available
              {d.remaining === row.amount ? " · Exact amount" : ""}
            </option>
          ))}
        </select>
      </label>
      {chosen.map((d) => (
        <div key={d.batch}>
          <label>
            {d.day} · {d.filename} · {fmt(BigInt(d.remaining))} of{" "}
            {fmt(BigInt(d.total))} available
            <Input
              inputMode="decimal"
              required
              value={values[d.batch]}
              onChange={(e) => change({ ...values, [d.batch]: e.target.value })}
            />
          </label>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              const next = { ...values };
              delete next[d.batch];
              change(next);
            }}
          >
            Remove {d.day}
          </button>
        </div>
      ))}
      <label>
        Fees withheld from this payout
        <Input
          inputMode="decimal"
          required
          value={fee}
          onChange={(e) => setFee(e.target.value)}
        />
      </label>
      <p role="status">
        {valid
          ? "Difference after fees · " + fmt(difference)
          : "Check the amounts and available payments."}
      </p>
      <label>
        Processor payout reference
        <Input
          required
          maxLength={100}
          value={reference}
          onChange={(e) => setReference(e.target.value)}
        />
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => confirm(e.target.checked)}
        />{" "}
        I verified these amounts and dates against the processor statement.
      </label>
      <p>This link creates no revenue, expense or balance entry.</p>
      <button disabled={!eligible || busy}>
        {busy ? "Saving…" : "Confirm settlement"}
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

function Review({
  related,
  row: r,
  account,
  close,
  done,
}: {
  row: Row;
  related: Row[];
  account?: BankAccount;
  close: () => void;
  done: (message?: string) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  const fmt = money(r.currency);
  const [owner, setOwner] = useState(false);
  const [category, pick] = useState(
    r.suggestion === "CLC Commission & Fees" && !r.decision ? r.suggestion : "",
  );
  const [categories, setCategories] = useState<string[]>([]);
  const [taxes, setTaxes] = useState<string[]>([]);
  const tax = taxes.includes(category);
  const [equipment, setEquipment] = useState<string[]>([]);
  const asset = equipment.includes(category);
  useEffect(() => {
    if (BigInt(r.amount) < 0n && !r.expense_blocked)
      api<string[]>("/equipment-categories")
        .then(setEquipment)
        .catch(() => setCategoryError(true));
  }, [r.amount, r.expense_blocked]);
  const [categoryError, setCategoryError] = useState(false);
  useEffect(() => {
    if (BigInt(r.amount) < 0n && !r.expense_blocked)
      api<string[]>("/expense-categories")
        .then(setCategories)
        .catch(() => setCategoryError(true));
  }, [r.amount, r.expense_blocked]);
  useEffect(() => {
    if (r.source === "Bank" && BigInt(r.amount) < 0n && !r.expense_blocked)
      api<string[]>("/sales-tax-categories")
        .then(setTaxes)
        .catch(() => setCategoryError(true));
  }, [r.source, r.amount, r.expense_blocked]);
  const [match, link] = useState("");
  const candidates =
    account?.pending_deposits?.filter(
      (p) => p.minor === r.amount && p.since <= r.posted,
    ) ?? [];
  const [distinct, mark] = useState(false);
  const { busy, error, run } = useTask();
  const [choice, choose] = useState<"duplicate" | "separate" | "reopen">();
  const pair = related[0];
  const resolving = pair && !r.resolution && account;
  function resolve() {
    if (!choice || !pair) return;
    void run(async () => {
      await api("/" + r.batch + "/row/" + r.position + "/duplicate", {
        choice,
        revision: r.revision,
        original_batch: pair.batch,
        original_position: pair.position,
      });
      done(
        r.description +
          " · " +
          (choice === "duplicate"
            ? "Second row marked as duplicate."
            : choice === "separate"
              ? "Both transactions confirmed as separate."
              : "Decision reopened in Pending review.") +
          " No posting was made.",
      );
    });
  }
  const internal = category === "Internal Transfer";
  const [checkingMatches, checking] = useState(false);
  const [partners, setPartners] = useState<Row[]>([]);
  const [selected, setSelected] = useState<Row>();
  const [lookupFailed, setLookupFailed] = useState(false);
  const path = "/" + r.batch + "/row/" + r.position;
  const [credits, setCredits] = useState<Credit[]>([]);
  const [credit, setCredit] = useState<Credit>();
  const [creditError, setCreditError] = useState(false);
  useEffect(() => {
    let live = true;
    setCredits([]);
    setCredit(undefined);
    setCreditError(false);
    if (
      r.source === "Credit card" &&
      ["Pending", "Before opening"].includes(r.status) &&
      /^(return|refund|adjustment)$/i.test(r.kind) &&
      BigInt(r.amount) > 0n
    ) {
      api<Credit[]>(path + "/refunds")
        .then((data) => {
          if (live) setCredits(data);
        })
        .catch(() => {
          if (live) setCreditError(true);
        });
    }
    return () => {
      live = false;
    };
  }, [path, r.status, r.kind, r.source, r.amount]);
  useEffect(() => {
    if (
      (!internal && !["Pending", "Historical review"].includes(r.status)) ||
      !account?.opening ||
      r.loan_review
    )
      return;
    let active = true;
    checking(true);
    setLookupFailed(false);
    api<Row[]>(path + "/matches" + (internal ? "?internal=true" : ""))
      .then((rows) => {
        if (active) setPartners(rows);
      })
      .catch(() => {
        if (active) setLookupFailed(true);
      })
      .finally(() => {
        if (active) checking(false);
      });
    return () => {
      active = false;
    };
  }, [path, r.status, r.loan_review, account?.opening, internal]);
  const posted = r.status === "Posted";
  const deposit = BigInt(r.amount) > 0n;
  const canTransfer =
    r.source === "Bank" &&
    !deposit &&
    !!account?.opening &&
    !r.loan_review &&
    (r.status === "Pending" ||
      r.status === "Historical review" ||
      (r.status === "Before opening" && !!r.owner_historical));
  const decision = posted ? "Reverse" : deposit ? "Deposit clearing" : category;
  const blocked = r.refund_id
    ? "Undo this credit in Review history."
    : r.expense_id
      ? "Undo this historical classification in Review history."
      : r.expense_blocked
        ? "Review this payment, transfer, owner activity or loan before classifying expenses."
        : r.owner_id
          ? "Undo this owner decision in Review history."
          : r.partner
            ? "Matched with " +
              r.partner +
              ". Undo both sides from Review history."
            : r.loan
              ? r.status === "Loan posted"
                ? "Posted. Undo in Hotel Desk history."
                : "Matched only. Review current payments in Hotel Desk."
              : !account
                ? "Account is archived or unavailable."
                : posted
                  ? ""
                  : ["Duplicate", "Reversed"].includes(r.status)
                    ? "This row is excluded from posting."
                    : !account.opening
                      ? "Verify the account opening balance first."
                      : !r.expense_label && r.posted < account.opening.as_of
                        ? "Historical activity before your opening date. Excluded from posting."
                        : ["Payment or transfer", "Card credit"].includes(
                              r.suggestion,
                            )
                          ? partners.length
                            ? ""
                            : "No eligible payment or transfer match. Check both imports and opening dates. Unmatched items stay pending."
                          : "";
  return (
    <dialog
      ref={ref}
      aria-label="Review activity"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="line">
        <h2>Review activity</h2>
        <button disabled={busy} className="secondary" onClick={close}>
          Close
        </button>
      </div>
      <h3 className="mt-4">
        {fmt(BigInt(r.amount))} · {r.account_name}
      </h3>
      <p>{r.description}</p>
      {r.loan && (
        <div className="comparison">
          <h3>
            {r.loan.name} · {r.loan.date}
          </h3>
          <p>
            {r.loan.filename} · row {r.loan.position}
          </p>
          <p>
            Principal {fmt(BigInt(r.loan.principal))} · Interest{" "}
            {fmt(BigInt(r.loan.interest))}
          </p>
          <p>
            Escrow {fmt(BigInt(r.loan.escrow))} · Late charges{" "}
            {fmt(BigInt(r.loan["late charge"]))}
          </p>
          <p>Remaining principal {fmt(BigInt(r.loan.balance))}</p>
        </div>
      )}
      {r.loan_review && (
        <p>
          Possible loan payment. Check the lender statement before categorizing
          this withdrawal.
        </p>
      )}
      {pair && account && !r.partner && (
        <div className="comparison">
          <h3>
            {r.resolution === "duplicate"
              ? "Marked duplicate"
              : r.resolution === "separate"
                ? "Confirmed separate"
                : "Are these two separate charges?"}
          </h3>
          {[pair, r].map((item) => (
            <div key={item.batch + item.position}>
              <b>
                Row {item.position} · {item.description} ·{" "}
                {fmt(BigInt(item.amount))}
              </b>
              <p>
                {item.occurred && "Transaction " + item.occurred + " · "}Posted{" "}
                {item.posted}
              </p>
              <p>
                {[
                  item.kind,
                  item.category,
                  item.reference,
                  item.balance && "Balance " + fmt(BigInt(item.balance)),
                  item.filename,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
          ))}
          {r.resolution ? (
            <>
              <p>Reviewed {r.reviewed_at} UTC</p>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => choose("reopen")}
              >
                Reopen decision
              </button>
            </>
          ) : (
            <>
              <p>
                Both source rows stay in history. This decision does not post an
                expense or change any balance.
              </p>
              <div className="duplicate-options">
                <button
                  disabled={busy}
                  aria-pressed={choice === "duplicate"}
                  onClick={() => choose("duplicate")}
                >
                  Mark as duplicate
                </button>
                <button
                  disabled={busy}
                  aria-pressed={choice === "separate"}
                  onClick={() => choose("separate")}
                >
                  Two separate valid transactions
                </button>
              </div>
            </>
          )}
          {choice && (
            <>
              <p>
                {choice === "duplicate"
                  ? "Keep row " +
                    pair.position +
                    " and exclude row " +
                    r.position +
                    " from posting."
                  : choice === "separate"
                    ? "Keep both rows as valid transactions."
                    : "Send this pair back to Pending review."}
              </p>
              <button disabled={busy} onClick={resolve}>
                {busy ? "Saving…" : "Confirm decision"}
              </button>
            </>
          )}
          {error && <p role="alert">{error}</p>}
        </div>
      )}
      <dl>
        {Object.entries({
          "Posting date": r.posted,
          Flow: flowLabel(r),
          "Transaction ID": r.identifier,
          "Transaction date": r.occurred,
          Source: r.filename + " · row " + r.position,
          Type: r.kind,
          Reference: r.reference,
          "Source category": r.category,
          Suggestion: r.owner_suggested ? r.owner_option : r.suggestion,
          "Statement balance": r.balance && fmt(BigInt(r.balance)),
          Status: r.status,
          "Approved as": r.decision,
          "Original purchase": r.refund_for,
          Refunded: r.refunded && fmt(BigInt(r.refunded)),
        }).map(([k, v]) =>
          v ? (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ) : null,
        )}
      </dl>
      {r.receipt && (
        <a href={"/api/banking" + path + "/receipt"}>Download receipt</a>
      )}
      {r.split &&
        Object.entries(r.split).map(([label, value]) => (
          <p key={label}>
            {label} · {fmt(BigInt(value))}
          </p>
        ))}
      {r.processor && <Settlement row={r} path={path} done={done} />}
      {creditError && (
        <p role="alert">
          Unable to check card credits. Reopen this transaction to retry.
        </p>
      )}
      {credits.length > 0 && !resolving && (
        <form
          onSubmit={(ev) => {
            ev.preventDefault();
            if (credit)
              void run(async () => {
                await api(path + "/refunds", credit);
                done(credit.mode + " saved in Review history.");
              });
          }}
        >
          <label>
            Card credit
            <select
              required
              defaultValue=""
              onChange={(ev) =>
                setCredit(credits[Number(ev.target.value)] ?? undefined)
              }
            >
              <option value="" disabled>
                Choose a match
              </option>
              {credits.map((o, i) => (
                <option key={i} value={i}>
                  {o.mode === "Cashback"
                    ? "Cashback"
                    : o.mode +
                      " · " +
                      o.category +
                      (o.remaining
                        ? " · " +
                          o.posted +
                          " · " +
                          o.description +
                          " · " +
                          fmt(BigInt(o.remaining)) +
                          " available · row " +
                          o.sale_row
                        : " · No purchase link")}
                </option>
              ))}
            </select>
          </label>
          {credit && (
            <p>
              {credit.mode === "Cashback"
                ? "Record separately from expenses and hotel revenue."
                : credit.historical
                  ? "Reduce the Testing expense estimate only. Balances stay unchanged."
                  : "Reduce the expense and card debt by " +
                    fmt(BigInt(r.amount)) +
                    "."}
            </p>
          )}
          <button disabled={!credit || busy}>Confirm credit</button>
          {error && <p role="alert">{error}</p>}
        </form>
      )}
      {!credits.length &&
        !owner &&
        !posted &&
        !deposit &&
        !resolving &&
        (canTransfer || !blocked) && (
          <label>
            Transaction category
            <select
              disabled={busy}
              value={category}
              onChange={(e) => {
                setSelected(undefined);
                if (internal !== (e.target.value === "Internal Transfer"))
                  setPartners([]);
                pick(e.target.value);
              }}
            >
              <option value="">Choose category</option>
              {canTransfer && (
                <option value="Internal Transfer">Internal Transfer</option>
              )}
              {!blocked && equipment.length > 0 && (
                <optgroup label="FF&E — Furniture, Fixtures & Equipment">
                  {equipment.map((item) => (
                    <option key={item} value={item}>
                      {item.replace("FF&E · ", "")}
                    </option>
                  ))}
                </optgroup>
              )}
              {!blocked && taxes.length > 0 && (
                <optgroup label="Sales tax remittances">
                  {taxes.map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </optgroup>
              )}
              {!blocked && (
                <optgroup label="Operating expenses">
                  {categories.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
        )}
      {internal && checkingMatches && <p role="status">Checking deposits…</p>}
      {internal && !checkingMatches && !lookupFailed && !partners.length && (
        <p role="status">
          No matching deposit found in another account within seven days. Import
          the receiving account activity first. Nothing has been saved.
        </p>
      )}
      {lookupFailed && (
        <p role="alert">
          Could not check transfer matches. Reopen this transaction to retry.
        </p>
      )}
      {!owner && partners.length > 0 && (
        <div className="comparison">
          <h3>
            {internal ? "Select the matching deposit" : "Possible matches"}
          </h3>
          <p>
            {partners[0].historical
              ? "Testing only. Both transactions predate their opening balances. Matching only links the records."
              : "Choose the other side of this payment. Check the accounts and both posting dates."}
          </p>
          {partners.map((other) => (
            <button
              type="button"
              className="entry"
              key={[
                other.batch,
                other.position,
                other.second?.batch,
                other.second?.position,
              ].join(":")}
              disabled={busy}
              aria-pressed={other === selected}
              onClick={() =>
                setSelected(other === selected ? undefined : other)
              }
            >
              <span className="grow">
                {other.match_kind} · {other.account_name}
                {other.second && (
                  <small>
                    Combine with {other.second.description} ·{" "}
                    {fmt(BigInt(other.second.amount))} · {other.second.posted}
                  </small>
                )}
                <small>
                  {other.posted} · {other.description}
                </small>
                <small>
                  {other.filename} · Row {other.position}
                </small>
              </span>
              <span className="signed">{fmt(BigInt(other.amount))}</span>
            </button>
          ))}
          {selected && (
            <>
              <p>
                {BigInt(r.amount) < 0n ? r.account_name : selected.account_name}{" "}
                →{" "}
                {BigInt(r.amount) < 0n ? selected.account_name : r.account_name}
                {selected.historical
                  ? ". Opening balances and financial totals will stay unchanged."
                  : ". Both balances will update on their posting dates. No income or expense will be recorded."}
              </p>
              <div className="actions">
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => setSelected(undefined)}
                >
                  Cancel match
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      await api(path + "/match", {
                        batch: selected.batch,
                        position: selected.position,
                        historical: selected.historical,
                        internal,
                        second: selected.second
                          ? {
                              batch: selected.second.batch,
                              position: selected.second.position,
                            }
                          : undefined,
                      });
                      done(
                        selected.match_kind +
                          " matched. Both sides are saved in Review history.",
                      );
                    })
                  }
                >
                  {internal
                    ? "Confirm transfer"
                    : selected.historical
                      ? "Confirm historical match"
                      : "Confirm match"}
                </button>
              </div>
            </>
          )}
        </div>
      )}
      {!internal && r.owner_option && !selected && !resolving && !owner && (
        <button
          className="secondary"
          disabled={busy}
          onClick={() => setOwner(true)}
        >
          {r.owner_suggested ? "Review suggestion · " : "Classify as "}
          {r.owner_option}
        </button>
      )}
      {owner && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await api(path + "/owner", {
                decision: r.owner_option,
                historical: r.owner_historical,
                confirmed: true,
                revision: r.owner_revision ?? 0,
              });
              done(
                r.owner_option +
                  (r.owner_historical
                    ? " labeled. Balances unchanged."
                    : " posted to equity."),
              );
            });
          }}
        >
          <h3>
            {r.owner_option} · {fmt(BigInt(r.amount))}
          </h3>
          <p>
            {r.owner_historical
              ? "Testing only. This historical label leaves all balances and totals unchanged."
              : (deposit ? "Increase" : "Reduce") +
                " bank cash and owner equity. Operating profit stays unchanged."}
          </p>
          {(partners.length > 0 || candidates.length > 0) && (
            <p role="alert">
              Another possible match exists. Verify the other account or
              merchant deposit first.
            </p>
          )}
          <label className="check">
            <input type="checkbox" required />I verified this is an owner equity
            transaction for this business, separate from transfers, card
            payments, merchant deposits, loans and reimbursements.
          </label>
          {error && <p role="alert">{error}</p>}
          <div className="actions">
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => setOwner(false)}
            >
              Cancel
            </button>
            <button disabled={busy}>
              {r.owner_historical
                ? "Confirm historical label"
                : "Confirm equity posting"}
            </button>
          </div>
        </form>
      )}
      {r.settlement_id ||
      (r.processor && r.status === "Before opening") ||
      credits.length > 0 ||
      internal ||
      owner ||
      resolving ||
      selected ||
      (partners.length > 0 &&
        ["Payment or transfer", "Card credit"].includes(
          r.suggestion,
        )) ? null : blocked ? (
        <p>{blocked}</p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            void run(async () => {
              if (r.expense_label) {
                await api(path + "/historical-expense", {
                  category,
                  revision: r.expense_revision ?? 0,
                });
                done(
                  tax || asset
                    ? category + " saved. Balances and profit unchanged."
                    : "Historical expense saved to the Testing estimate. Balances unchanged.",
                );
                return;
              }
              const receipt = form.get("receipt") as File;
              if (!!form.get("extraCategory") !== !!form.get("extraAmount"))
                throw Error("Enter both the second category and its amount.");
              await api("/" + r.batch + "/row/" + r.position, {
                receipt: receipt?.size ? await fileUrl(receipt) : undefined,
                split: form.get("extraCategory")
                  ? {
                      category: form.get("extraCategory"),
                      amount: form.get("extraAmount"),
                    }
                  : undefined,
                decision,
                distinct,
                pending_id: match || undefined,
              });
              done();
            });
          }}
        >
          {posted ? (
            <p>
              Reverse this posting with an offsetting entry. The original stays
              in history.
            </p>
          ) : (
            <>
              {r.status === "Possible duplicate" && (
                <label className="check">
                  <input
                    type="checkbox"
                    required
                    checked={distinct}
                    onChange={(e) => mark(e.target.checked)}
                  />
                  I verified this is a separate transaction.
                </label>
              )}
              {deposit && candidates.length > 0 && (
                <label>
                  Possible merchant deposit
                  <select value={match} onChange={(e) => link(e.target.value)}>
                    <option value="">Leave pending deposit separate</option>
                    {candidates.map((p) => (
                      <option key={p.id} value={p.id}>
                        Confirm match · {fmt(BigInt(p.minor))} · {p.since}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {deposit ? (
                <p>
                  Increase bank cash and record an unallocated deposit. Revenue
                  stays unchanged.
                </p>
              ) : (
                <>
                  {categoryError && (
                    <p role="alert">
                      Categories unavailable. Reopen this transaction to retry.
                    </p>
                  )}
                  {category === "Payroll" && (
                    <p>
                      Only include wages once. Exclude payroll liability
                      payments and wages already recorded elsewhere.
                    </p>
                  )}
                  {asset ? (
                    <p>
                      {r.expense_label
                        ? "Testing only. This equipment label leaves balances and profit unchanged."
                        : "Record a fixed asset. This purchase will not count as an operating expense. Depreciation is not calculated."}
                    </p>
                  ) : tax ? (
                    <p>
                      {r.expense_label
                        ? "Testing only. This label leaves balances, operating expenses and profit unchanged."
                        : "Reduce bank cash and sales tax payable. Operating expenses and profit stay unchanged."}
                    </p>
                  ) : r.expense_label ? (
                    <p>
                      Testing only. Include this cost in the historical estimate
                      without changing balances or posted profit.
                    </p>
                  ) : (
                    <p>
                      Record an expense and{" "}
                      {r.source === "Bank"
                        ? "reduce bank cash"
                        : "increase the card amount owed"}
                      .
                    </p>
                  )}
                </>
              )}
              {!deposit &&
                !r.expense_label &&
                categories.includes(category) && (
                  <details key={category}>
                    <summary>Split expense or attach receipt</summary>
                    <p>The remaining amount goes to {category}.</p>
                    <label>
                      Second category
                      <select name="extraCategory">
                        <option value="">No split</option>
                        {categories
                          .filter((c) => c !== category)
                          .map((c) => (
                            <option key={c}>{c}</option>
                          ))}
                      </select>
                    </label>
                    <label>
                      Amount for second category
                      <Input name="extraAmount" inputMode="decimal" />
                    </label>
                    <label>
                      Receipt (optional)
                      <input
                        type="file"
                        name="receipt"
                        accept="image/jpeg,image/png,application/pdf"
                      />
                    </label>
                  </details>
                )}
              <label className="check">
                <input key={category} type="checkbox" required />I verified this{" "}
                {asset
                  ? "is a hotel equipment purchase."
                  : tax
                    ? "is a remittance of collected sales tax."
                    : r.expense_label
                      ? "is a hotel expense for the Testing estimate."
                      : (deposit ? "deposit" : "expense") +
                        " is separate from the opening balance."}{" "}
                This excludes transfers, owner activity, loan principal and card
                payments.
              </label>
            </>
          )}
          {error && <p role="alert">{error}</p>}
          <button disabled={busy || !decision}>
            {posted
              ? "Confirm reversal"
              : r.expense_label
                ? asset
                  ? "Confirm historical equipment"
                  : tax
                    ? "Confirm historical tax"
                    : "Confirm historical expense"
                : "Approve and post"}
          </button>
        </form>
      )}
    </dialog>
  );
}
