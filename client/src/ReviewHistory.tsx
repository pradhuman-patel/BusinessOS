import { useEffect, useState, useRef } from "react";
import { Input } from "./components/ui/input";
import { money } from "./Opening";
import { RotateCcw } from "lucide-react";

type EventRecord = {
  batch: string;
  position?: number;
  filename: string;
  title: string;
  state: string;
  kind: string;
  actor: string;
  at: string;
  account: string | null;
  description: string;
  posted: string;
  occurred?: string;
  currency: string;
  amount?: string;
  revision?: number;
  original_batch?: string;
  original_position?: number;
  original_file?: string;
  original_description?: string;
  original_occurred?: string;
  linked?: boolean;
  entry?: string;
  historical?: boolean;
  reason?: string;
  counts?: Record<string, number>;
  pair?: string;
  owner_id?: string;
  expense_id?: string;
  settlement_id?: string;
  payout?: string;
  settlement_fee?: string;
  allocations?: { day: string; filename: string; gross: string }[];
  refund_id?: string;
  undo?:
    | "settlement"
    | "refund"
    | "expense"
    | "owner"
    | "unmatch"
    | "reopen"
    | "reverse"
    | "withdraw";
};
function label(e: EventRecord) {
  return e.undo === "unmatch"
    ? "Undo match"
    : e.undo === "reverse"
      ? "Reverse posting"
      : e.undo === "withdraw"
        ? "Withdraw import"
        : "Undo decision";
}
function Undo({
  event: e,
  close,
  done,
}: {
  event: EventRecord;
  close: () => void;
  done: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, report] = useState("");
  const [reason, change] = useState("");
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  async function submit() {
    if (busy) return;
    setBusy(true);
    const row = "/api/banking/" + e.batch + "/row/" + e.position;
    const [url, body] =
      e.undo === "settlement"
        ? ["/api/banking/settlements/" + e.settlement_id + "/undo", {}]
        : e.undo === "refund"
          ? ["/api/banking/refunds/" + e.refund_id + "/undo", {}]
          : e.undo === "expense"
            ? ["/api/banking/historical-expenses/" + e.expense_id + "/undo", {}]
            : e.undo === "owner"
              ? ["/api/banking/owners/" + e.owner_id + "/undo", {}]
              : e.undo === "unmatch"
                ? ["/api/banking/transfers/" + e.pair + "/undo", {}]
                : e.undo === "withdraw"
                  ? ["/api/imports/" + e.batch + "/withdraw", { reason }]
                  : e.undo === "reverse"
                    ? [row, { decision: "Reverse" }]
                    : [
                        row + "/duplicate",
                        {
                          choice: "reopen",
                          revision: e.revision,
                          original_position: e.original_position,
                          original_batch: e.original_batch,
                        },
                      ];
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const { detail } = await res.json();
        report(
          typeof detail === "string"
            ? detail
            : "Unable to apply this change. Refresh and try again.",
        );
        return;
      }
      done();
    } catch {
      report("Couldn’t confirm the change. Check history before retrying.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={ref}
      aria-label={label(e)}
      onCancel={(ev) => {
        ev.preventDefault();
        if (!busy) close();
      }}
    >
      <form
        onSubmit={(ev) => {
          ev.preventDefault();
          void submit();
        }}
      >
        <h2>{label(e)}?</h2>
        <p>
          <strong>
            {e.description} {e.amount && money(e.currency)(BigInt(e.amount))}
          </strong>{" "}
          · {e.filename}
          {e.position && " · Row " + e.position}
        </p>
        <p>
          {e.undo === "settlement"
            ? "Release the deposit and SynXis payment allocations. Financial totals stay unchanged."
            : e.undo === "refund"
              ? e.title === "Cashback"
                ? "Remove the cashback label. Balances stay unchanged."
                : e.historical
                  ? "Restore the expense in the Testing estimate. Balances stay unchanged."
                  : "Reverse the refund and restore the expense and card debt."
              : e.undo === "expense"
                ? e.kind === "FF&E"
                  ? "Remove this equipment label. Balances and profit stay unchanged."
                  : e.kind === "Sales tax"
                    ? "Remove this historical sales tax label. Balances and profit stay unchanged."
                    : "Remove this cost from the Testing estimate. Balances stay unchanged."
                : e.undo === "owner"
                  ? e.historical
                    ? "Remove this label without changing balances."
                    : "Reverse this equity posting on its original date and return it to review."
                  : e.undo === "unmatch"
                    ? e.historical
                      ? "Remove the historical link. Balances and financial totals will stay unchanged."
                      : "Reverse both sides on their original posting dates and return the transactions to review."
                    : e.undo === "reopen"
                      ? "Return this pair to Pending review. Balances stay unchanged."
                      : e.undo === "reverse"
                        ? "Create an offsetting entry dated " +
                          e.posted +
                          ". Ledger totals will change. " +
                          (e.linked
                            ? "The merchant deposit will return to pending."
                            : "")
                        : "Remove this batch from active imports. Its rows and CSV balance will no longer be used. Reverse any active postings first."}
        </p>
        <p>The original record and this change will both stay in history.</p>
        {e.undo === "withdraw" && (
          <label>
            Reason for withdrawal
            <Input
              required
              maxLength={250}
              value={reason}
              onChange={(ev) => change(ev.target.value)}
            />
          </label>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={close}
          >
            Cancel
          </button>
          <button disabled={busy || (e.undo === "withdraw" && !reason.trim())}>
            {busy
              ? "Saving…"
              : "Confirm " +
                (e.undo === "reverse"
                  ? "reversal"
                  : e.undo === "withdraw"
                    ? "withdrawal"
                    : "undo")}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function DecisionDetails({
  event: e,
  dates,
  close,
  undo,
}: {
  event: EventRecord;
  dates: Intl.DateTimeFormat;
  close: () => void;
  undo: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label="Decision details" onCancel={close}>
      <div className="line">
        <h2>{e.title}</h2>
        <span className="badge">{e.state}</span>
      </div>
      <strong>
        {e.description}
        {e.amount && " · " + money(e.currency)(BigInt(e.amount))}
      </strong>
      <dl>
        {Object.entries({
          Account: e.account,
          "Decision type": e.kind,
          "Reviewed at": dates.format(new Date(e.at.replace(" ", "T") + "Z")),
          "Reviewed by": e.actor === "local-owner" ? "Local owner" : e.actor,
          Source: e.filename + (e.position ? " · Row " + e.position : ""),
          Revision: e.revision,
          [e.position ? "Posting date" : "Document date"]: e.posted,
          "Transaction date": e.occurred,
          "Compared with":
            e.original_file &&
            e.original_description +
              " · " +
              e.original_file +
              " · Row " +
              e.original_position,
          [e.pair ? "Other posting date" : "Other transaction date"]:
            e.original_occurred,
          "Merchant match": e.linked ? "Linked to this posting" : undefined,
          "Import checks":
            e.counts &&
            Object.entries(e.counts)
              .map(([k, v]) => v + " " + k)
              .join(" · "),
          "Payout reference": e.payout,
          "SynXis payments": e.allocations
            ?.map(
              (a) =>
                a.day +
                " · " +
                a.filename +
                " · " +
                money(e.currency)(BigInt(a.gross)),
            )
            .join(", "),
          "Withheld fees":
            e.settlement_fee && money(e.currency)(BigInt(e.settlement_fee)),
          Reason: e.reason,
          "Batch ID": e.batch,
          "Ledger entry": e.entry,
        }).map(([key, value]) =>
          value ? (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ) : null,
        )}
      </dl>

      <div className="actions">
        <button className="secondary" onClick={close}>
          Close
        </button>
        {e.undo && (
          <button onClick={undo}>
            <RotateCcw size={16} />
            {label(e)}
          </button>
        )}
      </div>
    </dialog>
  );
}

export function ReviewHistory({
  reload,
  timezone,
}: {
  reload: () => Promise<void>;
  timezone: string;
}) {
  const [events, set] = useState<EventRecord[]>([]);
  const [error, report] = useState("");
  const [busy, wait] = useState(true);
  const [query, search] = useState("");
  const [filter, pick] = useState("");
  const [details, inspect] = useState<EventRecord>();
  const [selected, select] = useState<EventRecord>();
  const [message, tell] = useState("");
  const [limit, more] = useState(25);
  async function load() {
    wait(true);
    report("");
    try {
      const res = await fetch("/api/banking/history", { cache: "no-store" });
      if (!res.ok) throw Error();
      set(await res.json());
    } catch {
      report("Review history is unavailable. Try refreshing.");
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  const matches = events.filter(
    (e) =>
      (!filter || e.kind === filter) &&
      [
        e.description,
        e.filename,
        e.title,
        e.account,
        e.posted,
        e.state,
        e.reason,
        e.amount && money(e.currency)(BigInt(e.amount)),
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const dates = new Intl.DateTimeFormat("en-US", {
    timeZone: timezone,
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
    timeZoneName: "short",
  });
  return (
    <section className="audit">
      <div className="line">
        <h2>Decision log</h2>
        <button
          disabled={busy}
          className="secondary"
          onClick={() => void load()}
        >
          Refresh
        </button>
      </div>
      <div className="bank-filters">
        <Input
          type="search"
          aria-label="Search decisions"
          placeholder="Search merchant, account or file"
          value={query}
          onChange={(ev) => {
            search(ev.target.value);
            more(25);
          }}
        />
        <select
          aria-label="Decision type"
          value={filter}
          onChange={(ev) => {
            pick(ev.target.value);
            more(25);
          }}
        >
          <option value="">All decisions</option>
          <option>Duplicate review</option>
          <option>Posting</option>
          <option>Transfer</option>
          <option>Owner</option>
          <option>Card credit</option>
          {events.some((e) => e.settlement_id) && (
            <option>Merchant settlement</option>
          )}
          <option>Historical expense</option>
          <option>Sales tax</option>
          <option>FF&amp;E</option>
          <option>Import</option>
        </select>
      </div>
      {message && <p role="status">{message}</p>}
      {error ? (
        <p role="alert">{error}</p>
      ) : busy ? (
        <p>Loading history…</p>
      ) : !matches.length ? (
        <p>
          {events.length
            ? "No matching decisions."
            : "No decisions recorded yet."}
        </p>
      ) : (
        <>
          <div className="activity-head transaction-grid">
            <span>Date</span>
            <span>Description</span>
            <span>Account</span>
            <span className="signed">Amount</span>
            <span>Decision</span>
          </div>
          {matches.slice(0, limit).map((e) => (
            <button
              className="activity-row transaction-grid"
              key={[
                e.batch,
                e.position,
                e.revision,
                e.title,
                e.pair,
                e.owner_id,
                e.settlement_id,
                e.refund_id,
                e.expense_id,
              ].join(":")}
              onClick={() => inspect(e)}
            >
              <span>{e.posted}</span>
              <span className="activity-description">
                {e.kind === "Import" ? e.filename : e.description}
              </span>
              <span>{e.account || "—"}</span>
              <span className="signed">
                {e.amount ? money(e.currency)(BigInt(e.amount)) : "—"}
              </span>
              <span>{e.title}</span>
            </button>
          ))}
        </>
      )}
      {details && !selected && (
        <DecisionDetails
          event={details}
          dates={dates}
          close={() => inspect(undefined)}
          undo={() => select(details)}
        />
      )}
      {matches.length > limit && (
        <button onClick={() => more(limit + 25)}>Show more</button>
      )}
      {selected && (
        <Undo
          event={selected}
          close={() => select(undefined)}
          done={() => {
            tell(
              selected.undo === "settlement"
                ? "Settlement undone. Financial totals unchanged."
                : selected.undo === "refund"
                  ? "Card credit undone."
                  : selected.undo === "expense"
                    ? selected.kind === "FF&E"
                      ? "Equipment label undone."
                      : selected.kind === "Sales tax"
                        ? "Sales tax label undone."
                        : "Historical expense undone."
                    : selected.undo === "owner"
                      ? "Owner decision undone."
                      : selected.undo === "unmatch"
                        ? selected.historical
                          ? "Historical match undone. Balances unchanged."
                          : "Match undone. Both postings reversed."
                        : selected.undo === "reopen"
                          ? "Decision reopened. Check Pending review."
                          : selected.undo === "reverse"
                            ? "Reversal recorded."
                            : "Import withdrawn.",
            );
            select(undefined);
            inspect(undefined);
            void load();
            void reload();
          }}
        />
      )}
    </section>
  );
}
