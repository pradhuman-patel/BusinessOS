import { Imports } from "./Imports";
function currentPage() {
  if (location.hash === "#accounts") return "Accounts";
  if (
    ["#transactions", "#upload", "#pending", "#activity", "#reviews"].includes(
      location.hash,
    )
  )
    return "Transactions";
  return "Dashboard";
}
import { OpeningFields, money, localDay, type Opening } from "./Opening";
import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  ArrowLeftRight,
  Archive,
  Building2,
  ChartNoAxesCombined,
  Check,
  Circle,
  Coins,
  CreditCard,
  FileChartColumn,
  Landmark,
  LayoutDashboard,
  Plus,
  Settings,
  ShieldCheck,
  Users,
  Wallet,
  ChevronRight,
  ChevronLeft,
  CalendarDays,
  ArrowRight,
  X,
  Upload,
  Clock3,
  Sparkles,
  Bell,
  RotateCcw,
  Hotel as HotelIcon,
} from "lucide-react";
import type { Profile } from "./main";
import { Hotel } from "./Hotel";
import { Input } from "./components/ui/input";

const types = {
  Checking: Landmark,
  Savings: Coins,
  "Credit card": CreditCard,
  Loan: Building2,
  Cash: Wallet,
  "Petty cash": Wallet,
  Other: Landmark,
};
type Kind = keyof typeof types;
type Account = {
  opening?: Opening | null;
  expense_minor?: string | null;
  bank_snapshot?: {
    date: string;
    minor?: string;
    issue?: string;
    batch?: string;
    position?: number;
  } | null;
  pending_deposits?: { id: string; minor: string; since: string }[];
  bank_through?: string | null;
  balance_minor?: string | null;
  id: string;
  name: string;
  kind: Kind;
  institution: string;
  last4: string;
  archived: boolean;
  version: number;
};
const navigation = [
  ["Dashboard", LayoutDashboard],
  ["Transactions", ArrowLeftRight],
  ["Accounts", Landmark],
  ["Employees", Users],
  ["Reports & Taxes", FileChartColumn],
] as const;
const metrics = [
  ["Hotel revenue", ArrowUpRight, "Awaiting PMS reports"],
  ["Operating expenses", ArrowDownRight, "Awaiting transactions"],
  ["Preliminary profit", ChartNoAxesCombined, "Awaiting activity"],
  ["Cash & bank", Wallet, "Awaiting balances"],
] as const;
const owed = (kind: Kind) => kind === "Loan" || kind === "Credit card";

function AccountDialog({
  hotel,
  account,
  close,
  save,
}: {
  hotel: Profile;
  account: Account;
  close: () => void;
  save: (a: Account) => void;
}) {
  const [opening, setOpening] = useState<Opening>();
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, report] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, ask] = useState(false);
  const [kind, choose] = useState(account.kind);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const cash = kind === "Cash" || kind === "Petty cash";
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const fields = new FormData(e.currentTarget);
    const { name, institution, last4, version, archived, id } = account;
    const verified = fields.has("verified");
    fields.delete("verified");
    const payload = confirm
      ? {
          name,
          institution,
          last4,
          kind: account.kind,
          archived: true,
          version,
        }
      : archived
        ? { name, institution, last4, kind, archived: false, version }
        : {
            ...Object.fromEntries(fields),
            version,
            opening: opening && verified ? { ...opening, verified } : undefined,
          };
    setBusy(true);
    report("");
    try {
      const res = await fetch("/api/accounts/" + id, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await res.json();
      if (!res.ok) {
        report(
          typeof result.detail === "string"
            ? result.detail
            : "Check the amount, date, source and account details. Enter numbers without currency symbols or commas.",
        );
        return;
      }
      save(result);
    } catch {
      report("Couldn’t confirm this change. Please try again.");
    } finally {
      setBusy(false);
    }
  }
  const title = confirm
    ? "Archive account"
    : account.archived
      ? "Restore account"
      : account.version
        ? "Edit account"
        : "Add account";
  return (
    <dialog
      ref={dialog}
      aria-labelledby="dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <form onSubmit={send}>
        <div className="line">
          <h2 id="dialog-title">{title}</h2>
          <button
            disabled={busy}
            type="button"
            aria-label="Close"
            className="plain"
            onClick={close}
          >
            <X />
          </button>
        </div>
        {confirm || account.archived ? (
          <p>
            {confirm ? "Move" : "Return"} <strong>{account.name}</strong> to{" "}
            {confirm ? "the archive" : "active accounts"}? Its history will be
            preserved.
          </p>
        ) : (
          <>
            <p>For tracking only. No bank login required.</p>
            <div className="pair">
              <label>
                Account type
                <select
                  name="kind"
                  value={kind}
                  onChange={(e) => {
                    choose(e.target.value as Kind);
                  }}
                >
                  {(account.opening ? [account.kind] : Object.keys(types)).map(
                    (t) => (
                      <option key={t}>{t}</option>
                    ),
                  )}
                </select>
              </label>
              <label>
                Account name
                <Input
                  name="name"
                  autoFocus
                  required
                  pattern=".*\S.*"
                  maxLength={100}
                  defaultValue={account.name}
                  placeholder={cash ? "Front desk drawer" : "Operating account"}
                />
              </label>
            </div>
            <OpeningFields
              hotel={hotel}
              kind={kind}
              initial={account.opening}
              onChange={setOpening}
            />
            {!cash && (
              <div className="pair">
                <label>
                  Institution (optional)
                  <Input
                    name="institution"
                    defaultValue={account.institution}
                    maxLength={100}
                  />
                </label>
                <label>
                  Last four digits (optional)
                  <Input
                    name="last4"
                    defaultValue={account.last4}
                    inputMode="numeric"
                    pattern="[0-9]{4}"
                    title="Enter exactly four digits"
                    maxLength={4}
                  />
                </label>
              </div>
            )}
            {account.version > 0 && (
              <button
                type="button"
                disabled={busy}
                className="plain danger"
                onClick={() => {
                  ask(true);
                  report("");
                }}
              >
                <Archive size={16} />
                Archive account
              </button>
            )}
          </>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button
            type="button"
            disabled={busy}
            className="secondary"
            onClick={close}
          >
            Cancel
          </button>
          <button disabled={busy}>
            {busy
              ? "Saving…"
              : title === "Edit account"
                ? "Save changes"
                : title}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function Dashboard({
  environment,
  hotel,
  edit,
}: {
  environment: React.ReactNode;
  hotel: Profile;
  edit: () => void;
}) {
  const [rows, setRows] = useState<Account[]>([]);
  const [status, setStatus] = useState("Loading accounts…");
  const [account, setAccount] = useState<Account>();
  const [page, setPage] = useState(currentPage());
  const [archive, showArchive] = useState(false);
  const [search, filter] = useState("");
  const [kind, setKind] = useState("");
  const receipt = useRef("");
  const [route, setRoute] = useState(location.hash);
  const [notice, tell] = useState("");
  const focusAttention = useRef(false);
  useEffect(() => {
    if (page === "Dashboard" && focusAttention.current) {
      document.getElementById("attention")?.focus();
      focusAttention.current = false;
    }
  }, [page]);
  const [offset, shift] = useState(0);
  const [year, month] = new Intl.DateTimeFormat("sv-SE", {
    timeZone: hotel.timezone,
    year: "numeric",
    month: "2-digit",
  })
    .format()
    .split("-")
    .map(Number);
  const period = new Date(year, month - 1 + offset, 1).toLocaleString("en-US", {
    month: "long",
    year: "numeric",
  });
  const overview = page === "Dashboard";
  const cutoff =
    overview && offset
      ? new Date(Date.UTC(year, month + offset, 0)).toISOString().slice(0, 10)
      : localDay(hotel);
  const request = useRef(0);
  const [loaded, setLoaded] = useState("");
  async function load() {
    const current = ++request.current;
    setStatus("Loading accounts…");
    try {
      const res = await fetch("/api/accounts?through=" + cutoff);
      if (!res.ok) throw Error();
      const list = await res.json();
      if (current !== request.current) return;
      setRows(list);
      setLoaded(cutoff);
      setStatus("");
    } catch {
      if (current === request.current) setStatus("Accounts unavailable");
    }
  }
  useEffect(() => {
    void load();
  }, [cutoff, page]);
  useEffect(() => {
    function navigate() {
      setPage(currentPage());
      setRoute(location.hash);
      tell("");
      showArchive(false);
      filter("");
      setKind("");
      setAccount(undefined);
      window.scrollTo(0, 0);
    }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const active =
    loaded === cutoff && !status ? rows.filter((r) => !r.archived) : [];
  const format = money(hotel.currency);
  const bankThrough = active
    .map((a) => a.bank_through || "")
    .sort()
    .at(-1);
  const expenses =
    loaded === cutoff && !status
      ? rows.filter((a) => a.expense_minor != null)
      : [];
  const verified = active.filter((r) => r.balance_minor != null);
  function displayed(r: Account) {
    return r.bank_snapshot && !r.bank_snapshot.issue
      ? r.bank_snapshot.minor
      : r.balance_minor;
  }
  const pending = active.flatMap((a) =>
    (a.pending_deposits ?? []).map((p) => ({ ...p, account: a.name })),
  );
  const snapshots = active.filter(
    (a) =>
      a.kind !== "Loan" &&
      a.bank_snapshot?.minor != null &&
      !a.bank_snapshot.issue,
  );
  function total(group: Account[]) {
    const known = group.filter((r) => displayed(r) != null);
    return {
      count: group.length,
      partial: known.length < group.length,
      value: known.length
        ? known.reduce((sum, r) => sum + BigInt(displayed(r)!), 0n)
        : null,
    };
  }
  const bank = total(active.filter((r) => !owed(r.kind) && r.kind !== "Other"));
  const cards = total(active.filter((r) => r.kind === "Credit card"));
  const loans = total(active.filter((r) => r.kind === "Loan"));
  const partial = bank.partial || cards.partial || loans.partial;
  const net =
    partial || bank.value === null
      ? null
      : bank.value - (cards.value ?? 0n) - (loans.value ?? 0n);
  function amount(group: ReturnType<typeof total>) {
    return group.value === null
      ? "—"
      : format(group.value) + (group.partial ? " (partial)" : "");
  }

  const visible = overview
    ? active.slice(0, 5)
    : rows.filter(
        (r) =>
          r.archived === archive &&
          (!kind || kind === r.kind) &&
          [r.name, r.institution, r.last4]
            .join(" ")
            .toLowerCase()
            .includes(search.trim().toLowerCase()),
      );
  function add() {
    setAccount({
      id: crypto.randomUUID(),
      kind: "Checking",
      name: "",
      institution: "",
      last4: "",
      archived: false,
      version: 0,
    });
  }
  function save(a: Account) {
    if (cutoff !== localDay(hotel)) void load();
    else
      setRows((old) =>
        [...old.filter((r) => r.id !== a.id), a].sort((a, b) =>
          a.name.localeCompare(b.name),
        ),
      );
    showArchive(false);
    filter("");
    setKind("");
    setAccount(undefined);
    tell(
      a.name +
        (a.archived
          ? " archived. Restore it from Accounts → Archived."
          : " saved."),
    );
  }
  const addButton = (
    <button onClick={add} disabled={!!status}>
      <Plus size={18} />
      Add account
    </button>
  );
  return (
    <div className="workspace">
      <div className="rail">
        <div className="brand">
          <span>
            <Building2 size={22} />
          </span>
          BusinessOS
        </div>
        <nav aria-label="Main">
          {navigation.map(([label, Icon]) => {
            const ready = ["Dashboard", "Accounts", "Transactions"].includes(
              label,
            );
            return (
              <button
                key={label}
                disabled={!ready}
                title={ready ? label : "Coming soon"}
                aria-current={page === label ? "page" : undefined}
                onClick={() =>
                  (location.hash =
                    label === "Transactions" ? "pending" : label.toLowerCase())
                }
              >
                <Icon size={19} />
                {label}
                {!ready && <small>Soon</small>}
              </button>
            );
          })}
        </nav>
        <div className="tools">
          <button disabled>
            <Sparkles size={19} />
            Ask AI<small>Soon</small>
          </button>
          <button onClick={edit}>
            <Settings size={19} />
            Edit profile
          </button>
        </div>
        <Hotel />
      </div>
      <div className="body">
        <header>
          <div className="property">
            <HotelIcon size={21} />
            <div>
              <div>{environment}</div>
              <b>{hotel.name}</b>
              <p>{hotel.location}</p>
            </div>
          </div>
          <div className="actions">
            <button
              onClick={() => (location.hash = "upload")}
              aria-label="Upload"
              className="upload-link"
            >
              <Upload size={16} />
              Upload
            </button>
            <button
              disabled
              title="Transactions coming soon"
              className="secondary"
            >
              <Plus size={16} />
              Transaction
            </button>
            <button
              className="plain"
              aria-label="Needs attention"
              onClick={() => {
                if (overview) document.getElementById("attention")?.focus();
                else {
                  focusAttention.current = true;
                  location.hash = "dashboard";
                }
              }}
            >
              <Bell size={19} />
            </button>
            <button
              className="avatar"
              onClick={edit}
              aria-label="Hotel settings"
            >
              {hotel.name.slice(0, 2).toUpperCase()}
            </button>
          </div>
        </header>
        <main>
          {page === "Transactions" ? (
            <Imports
              timezone={hotel.timezone}
              key={route}
              route={route}
              currency={hotel.currency}
              reload={load}
              accountStatus={status}
              receipt={receipt}
              accounts={active}
              upload={route === "#upload"}
            />
          ) : (
            <>
              <div className="line heading">
                <div>
                  <h1>{overview ? "Financial overview" : "Accounts"}</h1>
                  <p>
                    {overview
                      ? "Your hotel’s financial activity at a glance."
                      : "Manage bank accounts, cards, loans and cash."}
                  </p>
                </div>
                {overview ? (
                  <div className="period">
                    <button
                      className="plain"
                      aria-label="Previous month"
                      onClick={() => shift(offset - 1)}
                    >
                      <ChevronLeft size={16} />
                    </button>
                    <CalendarDays size={16} />
                    {period}
                    <button
                      className="plain"
                      aria-label="Next month"
                      disabled={!offset}
                      onClick={() => shift(offset + 1)}
                    >
                      <ChevronRight size={16} />
                    </button>
                  </div>
                ) : (
                  addButton
                )}
              </div>
              {overview && (
                <div className="metrics">
                  {metrics.map(([label, Icon, hint]) => (
                    <section key={label}>
                      <div className="line">
                        {label}
                        <span className="tile">
                          <Icon size={19} />
                        </span>
                      </div>
                      {label === "Operating expenses" && expenses.length ? (
                        <>
                          <strong className="money">
                            {format(
                              expenses.reduce(
                                (sum, a) => sum + BigInt(a.expense_minor!),
                                0n,
                              ),
                            )}
                          </strong>
                          <p>Posted bank & card expenses · preliminary</p>
                        </>
                      ) : label === "Cash & bank" && bank.value !== null ? (
                        <>
                          <strong className="money">
                            {format(bank.value)}
                          </strong>
                          <p>
                            {bank.partial ? "Partial · " : ""}
                            {snapshots.length
                              ? "Latest CSV balances · see dates below"
                              : "Ledger · " + cutoff}
                          </p>
                        </>
                      ) : (
                        <>
                          <strong aria-label="Unavailable">—</strong>
                          <p>{hint}</p>
                        </>
                      )}
                    </section>
                  ))}
                </div>
              )}
              {overview && active.some((r) => displayed(r) != null) && (
                <section className="coverage balance-summary">
                  <div>
                    <h2>Active balances</h2>
                    <p>
                      {hotel.currency} · {cutoff}
                    </p>
                  </div>
                  <div>
                    Credit cards owed<p>{amount(cards)}</p>
                  </div>
                  <div>
                    Loan principal owed<p>{amount(loans)}</p>
                    {active
                      .filter(
                        (a) =>
                          a.kind === "Loan" &&
                          a.bank_snapshot &&
                          !a.bank_snapshot.issue,
                      )
                      .map((a) => (
                        <small key={a.id}>
                          {a.name} · CSV {a.bank_snapshot!.date}
                        </small>
                      ))}
                  </div>
                  <div>
                    Cash less cards and loans
                    <p>{net === null ? "—" : format(net)}</p>
                  </div>
                  <a href="#accounts">
                    Review accounts <ArrowRight size={15} />
                  </a>
                </section>
              )}
              {pending.map((p) => (
                <section key={p.id} className="coverage balance-summary">
                  <div>
                    <h2>Pending merchant deposit</h2>
                    <p>
                      {p.account} · Since {p.since}
                    </p>
                  </div>
                  <strong>{format(BigInt(p.minor))}</strong>
                  <p>Tracked separately. No revenue recorded.</p>
                  <a href="#pending">
                    Review deposit <ArrowRight size={15} />
                  </a>
                </section>
              ))}
              <div role="status">{notice}</div>
              <div className={overview ? "panels" : ""}>
                <section className="directory">
                  <div className="line">
                    <h2>
                      {overview ? "Financial accounts" : "Account directory"}
                    </h2>
                    {overview ? (
                      <a href="#accounts">
                        View all <ArrowRight size={15} />
                      </a>
                    ) : (
                      <button
                        className="secondary"
                        aria-pressed={archive}
                        onClick={() => {
                          showArchive(!archive);
                          filter("");
                          setKind("");
                        }}
                      >
                        {archive ? "Show active" : "Archived"} (
                        {archive ? active.length : rows.length - active.length})
                      </button>
                    )}
                  </div>
                  {!overview && (
                    <div className="filters">
                      <Input
                        type="search"
                        aria-label="Search accounts"
                        value={search}
                        placeholder="Search accounts"
                        onChange={(e) => filter(e.target.value)}
                      />
                      <select
                        aria-label="Filter by type"
                        value={kind}
                        onChange={(e) => setKind(e.target.value)}
                      >
                        <option value="">All types</option>
                        {Object.keys(types).map((t) => (
                          <option key={t}>{t}</option>
                        ))}
                      </select>
                    </div>
                  )}
                  {archive && !overview && <h3>Archived accounts</h3>}
                  {status ? (
                    <div className="empty">
                      {status}
                      {status === "Accounts unavailable" && (
                        <button onClick={load}>Retry</button>
                      )}
                    </div>
                  ) : visible.length ? (
                    visible.map((r) => {
                      const Icon = types[r.kind];
                      return (
                        <button
                          className="entry"
                          key={r.id}
                          onClick={() => setAccount(r)}
                        >
                          <span className="tile">
                            <Icon size={20} />
                          </span>
                          <span className="grow">
                            {r.name}
                            <small>
                              {[
                                r.kind,
                                r.institution,
                                r.last4 && "•••• " + r.last4,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </small>
                            <small>
                              {r.opening
                                ? (r.balance_minor == null
                                    ? "Opens "
                                    : "Verified opening · ") + r.opening.as_of
                                : "Opening balance needed"}
                            </small>
                            {r.bank_snapshot?.issue && (
                              <small className="bank-warning">
                                {r.bank_snapshot.issue} · Showing ledger
                              </small>
                            )}
                            {r.bank_snapshot?.minor != null &&
                              !r.bank_snapshot.issue && (
                                <small>
                                  CSV · {r.bank_snapshot.date} · row{" "}
                                  {r.bank_snapshot.position}
                                  {r.balance_minor != null &&
                                    r.balance_minor !==
                                      r.bank_snapshot.minor && (
                                      <span className="bank-warning">
                                        {" "}
                                        · Ledger{" "}
                                        {format(BigInt(r.balance_minor))} ·
                                        Difference{" "}
                                        {format(
                                          BigInt(r.bank_snapshot.minor) -
                                            BigInt(r.balance_minor),
                                        )}
                                      </span>
                                    )}
                                </small>
                              )}
                            {!overview && r.kind !== "Loan" && (
                              <small>
                                Latest processed: {r.bank_through || "None"} ·
                                Last reconciliation: None
                              </small>
                            )}
                          </span>
                          {r.archived ? (
                            <RotateCcw size={16} />
                          ) : (
                            <span className="amount">
                              {displayed(r) == null
                                ? "—"
                                : format(BigInt(displayed(r)!))}
                              <small>
                                {owed(r.kind)
                                  ? "Owed"
                                  : r.bank_snapshot?.minor != null &&
                                      !r.bank_snapshot.issue
                                    ? "Bank balance"
                                    : "Ledger balance"}
                              </small>
                            </span>
                          )}
                          <ChevronRight size={16} />
                        </button>
                      );
                    })
                  ) : (
                    <div className="empty">
                      {!active.length && !archive ? (
                        <>
                          <div className="cards">
                            <CreditCard />
                            <Landmark />
                          </div>
                          <h3>
                            {rows.length
                              ? "No active accounts"
                              : "Add your first account"}
                          </h3>
                          <p>
                            Track checking, savings, credit cards, loans and
                            cash in one place.
                          </p>
                          {overview && addButton}
                        </>
                      ) : (
                        <p>
                          {archive && !rows.some((r) => r.archived)
                            ? "No archived accounts."
                            : "No matching accounts."}
                        </p>
                      )}
                    </div>
                  )}
                  {overview && active.length > 0 && (
                    <div className="pt-4">{addButton}</div>
                  )}
                </section>
                {overview && (
                  <section id="attention" tabIndex={-1}>
                    <h2>Needs attention</h2>
                    <a href="#pending">
                      Review pending transactions <ArrowRight size={16} />
                    </a>
                    <span className="badge">Incomplete setup</span>
                    {[
                      "Hotel profile",
                      "Financial accounts",
                      "Opening balances",
                      "Upload documents",
                    ].map((label, i) => {
                      const complete =
                        i === 0 ||
                        (i === 2 &&
                          active.length > 0 &&
                          verified.length === active.length) ||
                        (i === 1 && active.length > 0);
                      return (
                        <div className="task" key={label}>
                          {complete ? (
                            <Check size={20} />
                          ) : (
                            <Circle size={18} />
                          )}
                          <div>
                            {label}
                            <p>
                              {i === 0 ? (
                                hotel.rooms + " rooms · " + hotel.currency
                              ) : i === 1 ? (
                                status ||
                                (complete
                                  ? active.length + " active"
                                  : "Add an account to continue")
                              ) : i === 2 ? (
                                verified.length +
                                " of " +
                                active.length +
                                " verified by " +
                                cutoff
                              ) : (
                                <a href="#transactions">Import history</a>
                              )}
                            </p>
                          </div>
                        </div>
                      );
                    })}
                  </section>
                )}
              </div>
              {overview && (
                <section className="coverage">
                  <h2>
                    <Clock3 size={18} />
                    Data coverage
                  </h2>
                  {[
                    "Revenue through",
                    "Bank activity through",
                    "Reconciled through",
                  ].map((label, i) => (
                    <div key={label}>
                      {label}
                      <p>
                        {i === 1 && bankThrough
                          ? bankThrough + " · latest processed"
                          : i === 2
                            ? "No statements"
                            : "No posted activity"}
                      </p>
                    </div>
                  ))}
                </section>
              )}
            </>
          )}
          <footer>
            <ShieldCheck size={16} />
            Stored locally on this device
          </footer>
        </main>
      </div>
      {account && (
        <AccountDialog
          hotel={hotel}
          account={account}
          close={() => setAccount(undefined)}
          save={save}
        />
      )}
    </div>
  );
}
