import { LoanReport, type Report } from "./LoanReport";
import { ReviewHistory } from "./ReviewHistory";
import { Activity, Process, type BankAccount } from "./Banking";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, ChevronRight, FileText, Upload, Files } from "lucide-react";
import { Input } from "./components/ui/input";
import "./imports.css";

const labels = {
  new: "New",
  duplicate: "Already imported",
  ambiguous: "Possible matches",
  invalid: "Invalid",
};
type Status = keyof typeof labels;
type Summary = {
  processed: boolean;
  id: string;
  filename: string;
  source: string;
  source_date: string;
  account_name: string | null;
  checksum: string;
  counts: Record<Status, number>;
  approved_at: string;
  withdrawn_at: string | null;
  reason: string | null;
  parser: string;
};
type Preview = Summary & {
  loan?: Report | null;
  token?: string;
  duplicate_id?: string;
  headers: string[];
  items: { position: number; status: Status; cells: string[] }[];
};
const url = "/api/imports";
async function request(path: string, init?: RequestInit) {
  const res = await fetch(url + path, { cache: "no-store", ...init });
  const value = await res.json();
  if (!res.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Check the document and source details.",
    );
  return value;
}

function Items({ data }: { data: Preview }) {
  const [page, turn] = useState(0);
  const [filter, choose] = useState(data.counts.invalid ? "invalid" : "");
  const rows = data.items.filter((i) => !filter || filter === i.status);
  const pdf = data.filename.toLowerCase().endsWith(".pdf");
  return (
    <>
      <div className="counts">
        {(Object.keys(labels) as Status[]).map((k) => (
          <div key={k}>
            <b>{data.counts[k]}</b> {labels[k]}
          </div>
        ))}
      </div>
      <div className="line">
        <h3>{pdf ? "Extracted page text" : "Source rows"}</h3>
        <select
          aria-label="Filter results"
          value={filter}
          onChange={(e) => {
            choose(e.target.value);
            turn(0);
          }}
        >
          <option value="">All results</option>
          {Object.entries(labels).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      <div
        className="scroll"
        tabIndex={0}
        role="region"
        aria-label="Extracted content"
      >
        <table>
          <thead>
            <tr>
              <th>{pdf ? "Page" : "Row"}</th>
              <th>Status</th>
              {data.headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(page * 20, page * 20 + 20).map((i) => (
              <tr key={i.position}>
                <td>{i.position}</td>
                <td>
                  {i.status === "invalid"
                    ? pdf
                      ? "No readable text"
                      : `Expected ${data.headers.length} columns, found ${i.cells.length}`
                    : i.status === "ambiguous"
                      ? "Review"
                      : labels[i.status]}
                </td>
                {i.cells.map((c, j) => (
                  <td key={j}>{c}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="line">
        <p>
          {rows.length ? page * 20 + 1 : 0}–
          {Math.min(rows.length, page * 20 + 20)} of {rows.length}
        </p>
        {rows.length > 20 && (
          <div className="actions">
            <button
              className="secondary"
              disabled={!page}
              onClick={() => turn(page - 1)}
            >
              Previous
            </button>
            <button
              className="secondary"
              disabled={(page + 1) * 20 >= rows.length}
              onClick={() => turn(page + 1)}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </>
  );
}

export function Imports({
  timezone,
  route,
  currency,
  reload,
  accountStatus,
  receipt,
  accounts,
  upload,
}: {
  receipt: { current: string };
  accounts: BankAccount[];
  timezone: string;
  route: string;
  currency: string;
  reload: () => Promise<void>;
  accountStatus: string;
  upload: boolean;
}) {
  const reviews = route === "#reviews";
  const pending = route === "#pending";
  const activity = pending || route === "#activity";
  const [history, list] = useState<Summary[]>([]);
  const [detail, show] = useState<Preview>();
  const [source, pick] = useState("");
  const [file, select] = useState<File>();
  const [error, report] = useState("");
  const [notice, tell] = useState("");
  const [busy, wait] = useState(false);
  const [reviewed, check] = useState(false);
  const [reason, explain] = useState("");
  const [withdraw, confirm] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const accountRequired = ["Bank", "Credit card", "Loan"].includes(source);
  const options = accounts.filter((a) =>
    source === "Bank"
      ? ["Checking", "Savings"].includes(a.kind)
      : a.kind === source,
  );
  const preview = !!detail?.token;
  const blocked =
    detail &&
    (detail.counts.invalid > 0 ||
      detail.counts.duplicate > 0 ||
      (detail.counts.ambiguous > 0 && !reviewed));
  async function run(fn: () => Promise<void>) {
    if (busy) return;
    wait(true);
    report("");
    tell("");
    try {
      await fn();
    } catch (e) {
      report(e instanceof Error ? e.message : "Unable to reach local storage.");
    } finally {
      wait(false);
    }
  }
  function refresh() {
    return run(async () => {
      const batches: Summary[] = await request("");
      list(batches);
      const saved = batches.find((b) => b.id === receipt.current);
      receipt.current = "";
      if (saved && !saved.withdrawn_at)
        tell(
          saved.filename +
            " saved locally. Review the batch below. No financial entries were posted.",
        );
    });
  }
  useEffect(() => {
    if (!upload && !activity && !reviews) void refresh();
  }, []);
  function view(data?: Preview) {
    show(data);
    check(false);
    confirm(false);
    explain("");
    report("");
    window.scrollTo(0, 0);
  }
  function open(id: string) {
    void run(async () => view(await request("/" + id)));
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    processDocument(preview);
  }
  function processDocument(approve: boolean) {
    void run(async () => {
      const body = new FormData(form.current!);
      if (approve) {
        body.set("token", detail!.token!);
        body.set("reviewed", String(reviewed));
      }
      const result = await request(approve ? "/approve" : "/preview", {
        method: "POST",
        body,
      });
      if (approve) {
        if (result.source === "Loan") await reload();
        receipt.current = result.id;
        if (location.hash === "#upload") location.hash = "transactions";
        return;
      }
      view(result);
      if (preview)
        tell(
          result.counts.invalid
            ? "Preview refreshed. Check the highlighted items."
            : "Preview refreshed.",
        );
    });
  }
  return (
    <div className="imports">
      <div className="line heading">
        <div>
          <h1>
            {reviews
              ? "Review history"
              : detail
                ? preview
                  ? "Review document"
                  : "Import details"
                : upload
                  ? "Upload document"
                  : activity
                    ? pending
                      ? "Pending review"
                      : "Transactions"
                    : "Import history"}
          </h1>
          <p>
            {reviews
              ? "Check decisions and undo eligible changes. Times use your hotel’s time zone."
              : pending
                ? "Check expected deposits and review imported activity before posting."
                : activity
                  ? "All processed bank and card transactions, including historical records."
                  : "Documents stay on this device. Saving a file won’t post transactions or change balances."}
          </p>
        </div>
        {upload ? (
          <a href="#transactions">
            <Files size={17} />
            Import history
          </a>
        ) : detail ? (
          <button
            className="secondary"
            onClick={() => {
              view();
              void refresh();
            }}
          >
            <ArrowLeft size={16} />
            Back to history
          </button>
        ) : (
          <a href="#upload">
            Upload document <Upload size={17} />
          </a>
        )}
      </div>
      {!upload && !detail && (
        <div className="import-tabs">
          {[
            "Pending review",
            "Activity",
            "Review history",
            "Import history",
          ].map((label, index) => {
            const target = [
              "#pending",
              "#activity",
              "#reviews",
              "#transactions",
            ][index];
            return (
              <button
                key={target}
                className={route === target ? "" : "secondary"}
                aria-pressed={route === target}
                onClick={() => (location.hash = target)}
              >
                {label}
              </button>
            );
          })}
        </div>
      )}
      {reviews && <ReviewHistory reload={reload} timezone={timezone} />}
      {activity && (
        <Activity
          accounts={accounts}
          pending={pending}
          currency={currency}
          reload={reload}
          accountStatus={accountStatus}
        />
      )}
      {!detail && notice && <p role="status">{notice}</p>}
      {upload && (
        <form ref={form} id="upload-form" hidden={!!detail} onSubmit={submit}>
          <section>
            <h2>Choose a document</h2>
            <p>UTF-8 CSV, single-sheet XLSX or text PDF · Maximum 5 MB</p>
            <label className="picker">
              <Upload />
              Select file
              <Input
                type="file"
                name="file"
                accept=".csv,.xlsx,.pdf"
                required
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  select(f);
                  const name = f?.name.toLowerCase() ?? "";
                  pick(
                    name.endsWith(".pdf") && name.includes("synxis")
                      ? "SynXis"
                      : /credit[ _-]?card/.test(name)
                        ? "Credit card"
                        : /bank|checking|savings/.test(name)
                          ? "Bank"
                          : "",
                  );
                  report(
                    f && f.size > 5242880 ? "Choose a file up to 5 MB." : "",
                  );
                }}
              />
            </label>
            <div className="fields">
              <label>
                Document source
                <select
                  name="source"
                  value={source}
                  required
                  onChange={(e) => pick(e.target.value)}
                >
                  <option value="">Confirm source</option>
                  <option value="Bank">Bank statement or export</option>
                  <option value="Loan">Loan payment export</option>
                  <option value="Credit card">
                    Credit card statement or export
                  </option>
                  {(!file || file.name.toLowerCase().endsWith(".pdf")) && (
                    <option value="SynXis">SynXis daily report</option>
                  )}
                  <option value="Other">Other supporting document</option>
                </select>
              </label>
              <label>
                Document date
                <Input type="date" name="source_date" required />
              </label>
            </div>
            {accountRequired && (
              <label>
                Financial account
                <select required name="account_id" key={source}>
                  <option value="">Choose an active account</option>
                  {options.map((a) => (
                    <option value={a.id} key={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
                {!options.length && (
                  <a href="#accounts">Add a matching account first</a>
                )}
              </label>
            )}
            <p>
              Confirm the suggested source before previewing. Tables need unique
              column headers. Export values only. Scanned PDFs need text
              recognition before upload.
            </p>
            <div className="end">
              <button disabled={busy || !!(file && file.size > 5242880)}>
                {busy ? "Reading…" : "Preview document"}
                <ChevronRight size={18} />
              </button>
            </div>
          </section>
        </form>
      )}
      {detail && (
        <section>
          <div className="line">
            <h2>{detail.filename}</h2>
            {preview ? (
              <button
                className="secondary"
                disabled={busy}
                onClick={() => view()}
              >
                Change file or source
              </button>
            ) : (
              <strong>
                {detail.withdrawn_at
                  ? "Withdrawn"
                  : detail.processed
                    ? "Processed"
                    : "Saved · Not posted"}
              </strong>
            )}
          </div>
          <p>
            {[detail.source, detail.account_name, detail.source_date]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {!preview && (
            <details>
              <summary>Source and audit details</summary>Batch ID · {detail.id}
              <br />
              Saved · {detail.approved_at} UTC · Local owner
              <br />
              Parser · {detail.parser}
              <br />
              SHA-256 · {detail.checksum}
            </details>
          )}
          {preview && detail.counts.invalid > 0 && (
            <div role="alert">
              {detail.filename.toLowerCase().endsWith(".pdf")
                ? "The listed pages contain content but no readable text. Use a searchable PDF or run text recognition (OCR) on a copy."
                : "The listed rows do not match the header. Check missing fields and extra separators. In CSV files, put values containing commas in double quotes."}
              <p>Use Change file or source to select a corrected copy.</p>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => processDocument(false)}
              >
                Preview again
              </button>
            </div>
          )}
          {!preview &&
            !detail.withdrawn_at &&
            ["Bank", "Credit card"].includes(detail.source) &&
            /\.(csv|xlsx)$/i.test(detail.filename) &&
            (detail.processed ? (
              <button
                className="mt-4"
                onClick={() => {
                  view();
                  location.hash = "activity";
                }}
              >
                View activity
              </button>
            ) : (
              <Process
                batch={detail.id}
                headers={detail.headers}
                done={() => {
                  void reload();
                  view();
                  location.hash = "activity";
                }}
              />
            ))}
          {detail.loan && (
            <LoanReport
              report={detail.loan}
              active={!detail.withdrawn_at && /\.csv$/i.test(detail.filename)}
            />
          )}
          <Items key={detail.token || detail.id} data={detail} />
          {detail.withdrawn_at && (
            <p>
              Withdrawn {detail.withdrawn_at} UTC · {detail.reason}
            </p>
          )}
          {preview && (
            <>
              {detail.duplicate_id && (
                <p role="alert">
                  This exact file is already saved. Open Import history to
                  review it.
                </p>
              )}
              {detail.counts.ambiguous > 0 && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={reviewed}
                    onChange={(e) => check(e.target.checked)}
                  />
                  I reviewed the matching rows. Keep them as evidence for later
                  review.
                </label>
              )}
              {!detail.loan && (
                <p>
                  Check the source and extracted text. This preview checks
                  structure and exact matches only. Amounts and dates have not
                  been reconciled.
                </p>
              )}
              <div className="end">
                <button form="upload-form" disabled={busy || !!blocked}>
                  {busy ? "Saving…" : "Approve import"}
                </button>
              </div>
            </>
          )}
          {!preview &&
            !detail.withdrawn_at &&
            (withdraw ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void run(async () => {
                    const result = await request(
                      "/" + detail.id + "/withdraw",
                      {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ reason }),
                      },
                    );
                    await reload();
                    view({ ...detail, ...result });
                    tell(
                      "Import withdrawn. The original file and history are preserved.",
                    );
                  });
                }}
              >
                <label>
                  Reason for withdrawal
                  <Input
                    required
                    maxLength={250}
                    value={reason}
                    onChange={(e) => explain(e.target.value)}
                  />
                </label>
                <div className="end">
                  <button
                    className="secondary"
                    type="button"
                    onClick={() => confirm(false)}
                  >
                    Cancel
                  </button>
                  <button disabled={busy || !reason.trim()}>
                    Confirm withdrawal
                  </button>
                </div>
              </form>
            ) : (
              <button className="secondary mt-6" onClick={() => confirm(true)}>
                Withdraw import
              </button>
            ))}
        </section>
      )}
      {!upload && !detail && !activity && !reviews && (
        <section>
          <div className="line">
            <h2>Document batches</h2>
            <button className="secondary" disabled={busy} onClick={refresh}>
              Refresh
            </button>
          </div>
          {busy ? (
            <p>Loading…</p>
          ) : !history.length && !error ? (
            <div className="empty">
              <FileText size={36} />
              <h3>No documents yet</h3>
              <a href="#upload">Upload your first document</a>
            </div>
          ) : (
            history.map((h) => (
              <button className="entry" key={h.id} onClick={() => open(h.id)}>
                <FileText size={19} />
                <span className="grow">
                  {h.filename}
                  <small>
                    {[h.source, h.account_name, h.source_date]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  <small>Saved {h.approved_at} UTC</small>
                </span>
                <span>
                  {h.withdrawn_at ? "Withdrawn" : "Saved"}
                  <small>
                    {h.processed
                      ? "Processed"
                      : ["Bank", "Credit card"].includes(h.source) &&
                          /\.(csv|xlsx)$/i.test(h.filename)
                        ? "Ready to process"
                        : "Not posted"}
                  </small>
                </span>
                <ChevronRight size={16} />
              </button>
            ))
          )}
        </section>
      )}
      {error && <p role="alert">{error}</p>}
      {detail && notice && <p role="status">{notice}</p>}
    </div>
  );
}
