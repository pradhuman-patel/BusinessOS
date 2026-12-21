import { DepositList, pendingTransactions } from "./Banking";
import { HotelStatistics, type PeriodSummary } from "./Synxis";
import { Imports, pendingImports } from "./Imports";
function currentPage() {
  if (location.hash === "#statistics") return "Statistics";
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
  ChartNoAxesCombined,
  ArrowLeftRight,
  Archive,
  Building2,
  Coins,
  CreditCard,
  Landmark,
  LayoutDashboard,
  Plus,
  Settings,
  ShieldCheck,
  Wallet,
  ChevronRight,
  ChevronLeft,
  CalendarDays,
  ArrowRight,
  X,
  Upload,
  Clock3,
  Bell,
} from "lucide-react";
import type { Profile } from "./main";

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
  withdrawals_minor?: string | null;
  contributions_minor?: string | null;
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
  ["Statistics", ChartNoAxesCombined],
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
  const [initialRow, setInitialRow] = useState<string>();
  const [initialFile, setInitialFile] = useState<string>();
  const [initialDeposit, setInitialDeposit] = useState<string>();
  const [route, setRoute] = useState(location.hash);
  const [notice, tell] = useState("");
  const focusAttention = useRef(false);
  useEffect(() => {
    if (page === "Dashboard" && focusAttention.current) {
      document.getElementById("attention")?.focus();
      focusAttention.current = false;
    }
  }, [page]);
  const [yearly, setYearly] = useState(true);
  const [offset, shift] = useState(0);
  const [year, month] = new Intl.DateTimeFormat("sv-SE", {
    timeZone: hotel.timezone,
    year: "numeric",
    month: "2-digit",
  })
    .format()
    .split("-")
    .map(Number);
  const period = yearly
    ? String(year + offset)
    : new Date(year, month - 1 + offset, 1).toLocaleString("en-US", {
        month: "long",
        year: "numeric",
      });
  const overview = page === "Dashboard";
  const statistics = page === "Statistics";
  const hasPeriod = overview || statistics;
  const cutoff =
    hasPeriod && offset
      ? yearly
        ? year + offset + "-12-31"
        : new Date(Date.UTC(year, month + offset, 0)).toISOString().slice(0, 10)
      : localDay(hotel);
  const query = "through=" + cutoff + "&yearly=" + (hasPeriod && yearly);
  const [daily, setDaily] = useState<PeriodSummary | null>();
  const [dailyError, setDailyError] = useState(false);
  useEffect(() => {
    if (!hasPeriod) return;
    let active = true;
    setDaily(undefined);
    setDailyError(false);
    fetch("/api/imports/daily-summary?" + query, { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw Error();
        return res.json();
      })
      .then((data) => {
        if (active) setDaily(data);
      })
      .catch(() => {
        if (active) setDailyError(true);
      });
    return () => {
      active = false;
    };
  }, [hasPeriod, query]);
  const reported = yearly ? daily?.ytd : daily?.mtd;
  const request = useRef(0);
  const [loaded, setLoaded] = useState("");
  async function load() {
    const current = ++request.current;
    setStatus("Loading accounts…");
    try {
      const res = await fetch("/api/accounts?" + query);
      if (!res.ok) throw Error();
      const list = await res.json();
      if (current !== request.current) return;
      setRows(list);
      setLoaded(query);
      setStatus("");
    } catch {
      if (current === request.current) setStatus("Accounts unavailable");
    }
  }
  useEffect(() => {
    void load();
  }, [query, page]);
  useEffect(() => {
    function navigate() {
      if (location.hash !== "#transactions") setInitialFile(undefined);
      if (location.hash !== "#pending") setInitialRow(undefined);
      if (location.hash !== "#pending") setInitialDeposit(undefined);
      setPage(currentPage());
      setRoute(location.hash);
      tell("");
      showArchive(false);
      filter("");
      setKind("");
      setAccount(undefined);
      setCoverage("");
      window.scrollTo(0, 0);
    }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const active =
    loaded === query && !status ? rows.filter((r) => !r.archived) : [];
  const format = money(hotel.currency);
  const bankThrough = active
    .map((a) => a.bank_through || "")
    .sort()
    .at(-1);
  const [coverageName, setCoverage] = useState("");
  const coverageDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (coverageName) coverageDialog.current?.showModal();
  }, [coverageName]);
  const coverage = [
    {
      name: "Revenue through",
      date: daily?.latest,
      details: dailyError
        ? "Daily reports unavailable."
        : daily === undefined
          ? "Loading daily reports…"
          : daily
            ? `Latest approved SynXis report for ${period} · ${daily.latest}. BusinessOS has ${daily.days} approved ${daily.days === 1 ? "day" : "days"} in this period. Earlier dates may be missing.`
            : `No posted daily reports for ${period}.`,
    },
    {
      name: "Bank activity through",
      date: bankThrough,
      details:
        status ||
        (bankThrough
          ? `Latest processed bank or card activity across active accounts · ${bankThrough}. Each account may have a different coverage date.`
          : `No processed bank or card activity through ${cutoff}.`),
    },
    {
      name: "Reconciled through",
      date: null,
      details:
        "No reconciled statements. Statement reconciliation is not yet available. Processing a transaction file does not reconcile an account.",
    },
  ];
  const currentCoverage = coverage.find((item) => item.name === coverageName);
  const ownerFields = ["withdrawals_minor", "contributions_minor"] as const;
  const ownerActivity =
    loaded === query &&
    !status &&
    rows.some((a) => ownerFields.some((k) => a[k]));
  type Operating = {
    items: { source: string; category: string; minor: string }[];
    profit: string | null;
    expenses: string | null;
    revenue: string | null;
  };
  type Report = Operating & {
    days: number;
    preview: (Operating & { through: string }) | null;
  };
  const [report, setReport] = useState<{
    query: string;
    data: Report | null;
  }>();
  useEffect(() => {
    if (!overview) return;
    let active = true;
    setReport(undefined);
    fetch("/api/imports/operating-result?" + query, { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw Error();
        return res.json();
      })
      .then((data) => {
        if (active) setReport({ query, data });
      })
      .catch(() => {
        if (active) setReport({ query, data: null });
      });
    return () => {
      active = false;
    };
  }, [overview, query]);
  const result = report?.query === query ? report.data : undefined;
  const financial = (value?: string | null) =>
    value == null ? null : format(BigInt(value));
  function breakdown(data: Operating) {
    return (
      <div>
        {data.items.map((item) => (
          <div className="cost-line" key={item.source + item.category}>
            <span>
              {item.category} · {item.source}
            </span>
            <span>{financial(item.minor)}</span>
          </div>
        ))}
        <div className="cost-line">
          <strong>Operating expenses</strong>
          <strong>{financial(data.expenses) ?? "—"}</strong>
        </div>
        <div className="cost-line">
          <span>Revenue excluding tax</span>
          <span>{financial(data.revenue) ?? "—"}</span>
        </div>
        <div className="cost-line">
          <strong>Preliminary profit</strong>
          <strong>{financial(data.profit) ?? "—"}</strong>
        </div>
      </div>
    );
  }
  const [reviews, setReviews] = useState<
    Awaited<ReturnType<typeof pendingTransactions>>
  >([]);
  const [files, setFiles] = useState<
    Awaited<ReturnType<typeof pendingImports>>
  >([]);
  const [checking, setChecking] = useState("Checking pending items…");
  useEffect(() => {
    if (!overview) return;
    let current = true;
    setChecking("Checking pending items…");
    Promise.all([pendingTransactions(), pendingImports()])
      .then(([items, batches]) => {
        if (!current) return;
        setReviews(items);
        setFiles(batches);
        setChecking("");
      })
      .catch(() => {
        if (current)
          setChecking("Pending items unavailable. Refresh to retry.");
      });
    return () => {
      current = false;
    };
  }, [overview]);
  const missing = active.filter((a) => !a.opening);
  const deposits = active.flatMap((a) =>
    (a.pending_deposits ?? []).map((d) => ({ ...d, account: a.name })),
  );
  function showDeposit(id: string) {
    setInitialDeposit(id);
    location.hash = "pending";
  }
  function displayed(r: Account) {
    return r.bank_snapshot && !r.bank_snapshot.issue
      ? r.bank_snapshot.minor
      : r.balance_minor;
  }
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
    if ((overview && yearly) || cutoff !== localDay(hotel)) void load();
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
            return (
              <button
                key={label}
                aria-current={page === label ? "page" : undefined}
                onClick={() =>
                  (location.hash =
                    label === "Transactions" ? "pending" : label.toLowerCase())
                }
              >
                <Icon size={19} />
                {label}
              </button>
            );
          })}
        </nav>
        <div className="tools">
          {environment}
          <button onClick={edit}>
            <Settings size={19} />
            Edit profile
          </button>
        </div>
      </div>
      <div className="body">
        <header>
          <div className="property">
            <div>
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
          </div>
        </header>
        <main>
          {page === "Transactions" ? (
            <Imports
              timezone={hotel.timezone}
              key={route}
              route={route}
              initialRow={initialRow}
              initialFile={initialFile}
              initialDeposit={initialDeposit}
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
                  <h1>{overview ? "Financial overview" : page}</h1>
                </div>
                {hasPeriod ? (
                  <div className="period-controls">
                    <div
                      className="period-switch"
                      role="group"
                      aria-label="Dashboard period"
                    >
                      {[false, true].map((annual) => (
                        <button
                          key={String(annual)}
                          aria-pressed={annual === yearly}
                          onClick={() => {
                            if (annual === yearly) return;
                            shift(
                              annual
                                ? Math.floor((month - 1 + offset) / 12)
                                : offset === 0
                                  ? 0
                                  : offset * 12 + 12 - month,
                            );
                            setYearly(annual);
                          }}
                        >
                          {annual ? "Yearly" : "Monthly"}
                        </button>
                      ))}
                    </div>
                    <div className="period">
                      <button
                        className="plain"
                        aria-label={yearly ? "Previous year" : "Previous month"}
                        onClick={() => shift(offset - 1)}
                      >
                        <ChevronLeft size={16} />
                      </button>
                      <CalendarDays size={16} />
                      {period}
                      <button
                        className="plain"
                        aria-label={yearly ? "Next year" : "Next month"}
                        disabled={!offset}
                        onClick={() => shift(offset + 1)}
                      >
                        <ChevronRight size={16} />
                      </button>
                    </div>
                  </div>
                ) : (
                  addButton
                )}
              </div>
              {statistics ? (
                <HotelStatistics
                  summary={daily}
                  reported={reported}
                  yearly={yearly}
                  currency={hotel.currency}
                  error={dailyError}
                />
              ) : (
                <>
                  {overview && (
                    <div className="metrics">
                      {[
                        [
                          "Cash & bank",
                          bank.value === null ? null : amount(bank),
                        ],
                        ["Operating expenses", financial(result?.expenses)],
                        [
                          "Hotel revenue",
                          reported ? format(BigInt(reported.net)) : null,
                        ],
                        ["Preliminary profit", financial(result?.profit)],
                      ].map(([label, value]) => (
                        <section key={label}>
                          <div>{label}</div>
                          {value === null ? (
                            <strong aria-label="Unavailable">—</strong>
                          ) : (
                            <strong className="money">{value}</strong>
                          )}
                        </section>
                      ))}
                    </div>
                  )}
                  {overview && result === null && (
                    <p role="alert">Expense report unavailable.</p>
                  )}
                  {overview && result && (
                    <details className="expense-summary" key={query}>
                      <summary>
                        Expense breakdown and profit calculation
                      </summary>
                      <p>
                        Posted daily revenue from {result.days} SynXis{" "}
                        {result.days === 1 ? "report" : "reports"} minus
                        approved expenses. The Hotel revenue tile uses a
                        cumulative figure. Missing reports and unreviewed costs
                        can change profit.
                      </p>
                      {breakdown(result)}
                      {result.preview && (
                        <>
                          <h3>
                            Testing estimate through {result.preview.through}
                          </h3>
                          <p>
                            Uses cumulative SynXis revenue and confirmed costs
                            including historical labels through the report date.
                            Excludes card payments. This estimate does not
                            change the ledger.
                          </p>
                          {breakdown(result.preview)}
                        </>
                      )}
                      {result.profit === null && (
                        <p>
                          Posted profit needs both approved daily revenue and
                          expenses.
                        </p>
                      )}
                    </details>
                  )}
                  {overview && ownerActivity && (
                    <section className="coverage balance-summary">
                      <h2>Owner equity</h2>
                      {ownerFields.map((field) => (
                        <div key={field}>
                          {field === "withdrawals_minor"
                            ? "Withdrawals"
                            : "Contributions"}
                          <p>
                            {rows.some((a) => a[field])
                              ? format(
                                  rows.reduce(
                                    (sum, a) => sum + BigInt(a[field] ?? "0"),
                                    0n,
                                  ),
                                )
                              : "—"}
                          </p>
                        </div>
                      ))}
                    </section>
                  )}
                  {overview && active.some((r) => displayed(r) != null) && (
                    <section className="coverage balance-summary">
                      <div>
                        <h2>Active balances</h2>
                      </div>
                      <div>
                        Credit cards owed<p>{amount(cards)}</p>
                      </div>
                      <div>
                        Loan principal owed<p>{amount(loans)}</p>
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
                  <DepositList
                    accounts={active}
                    currency={hotel.currency}
                    open={showDeposit}
                  />
                  <div role="status">{notice}</div>
                  <div className={overview ? "panels" : ""}>
                    <section className="directory">
                      <div className="line">
                        <h2>
                          {overview
                            ? "Financial accounts"
                            : "Account directory"}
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
                            {archive
                              ? active.length
                              : rows.length - active.length}
                            )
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
                                <small>{r.kind}</small>
                              </span>
                              <span className="amount">
                                {displayed(r) == null
                                  ? "—"
                                  : format(BigInt(displayed(r)!))}
                              </span>
                              <ChevronRight size={16} />
                            </button>
                          );
                        })
                      ) : (
                        <div className="empty">
                          {!active.length && !archive ? (
                            <>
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
                        {status || checking || loaded !== query ? (
                          <p>{status || checking || "Loading…"}</p>
                        ) : (
                          <div className="pending-tasks">
                            {!active.length && (
                              <button className="task" onClick={add}>
                                Set up a financial account
                                <ChevronRight size={16} />
                              </button>
                            )}
                            {missing.map((a) => (
                              <button
                                key={a.id}
                                className="task"
                                onClick={() => setAccount(a)}
                              >
                                Enter opening balance · {a.name}
                                <ChevronRight size={16} />
                              </button>
                            ))}
                            {files.map((f) => (
                              <button
                                className="task"
                                key={f.id}
                                onClick={() => {
                                  setInitialFile(f.id);
                                  location.hash = "transactions";
                                }}
                              >
                                Process {f.filename}
                                <ChevronRight size={16} />
                              </button>
                            ))}
                            {deposits.map((d) => (
                              <button
                                key={d.id}
                                className="task"
                                onClick={() => showDeposit(d.id)}
                              >
                                Merchant deposit · {d.account} ·{" "}
                                {format(BigInt(d.minor))}
                                <ChevronRight size={16} />
                              </button>
                            ))}
                            {reviews.map((r) => {
                              const id = r.batch + ":" + r.position;
                              return (
                                <button
                                  key={id}
                                  className="task"
                                  onClick={() => {
                                    setInitialRow(id);
                                    location.hash = "pending";
                                  }}
                                >
                                  <span className="activity-description">
                                    {r.status === "Possible duplicate"
                                      ? "Possible duplicate"
                                      : "Review"}{" "}
                                    · {r.description}
                                  </span>
                                  <span className="signed">
                                    {format(BigInt(r.amount))}
                                  </span>
                                  <ChevronRight size={16} />
                                </button>
                              );
                            })}
                            {!!active.length &&
                              !missing.length &&
                              !files.length &&
                              !reviews.length &&
                              !deposits.length && <p>No pending items.</p>}
                          </div>
                        )}
                      </section>
                    )}
                  </div>
                  {overview && (
                    <section className="coverage">
                      <h2>
                        <Clock3 size={18} />
                        Data coverage
                      </h2>
                      {coverage.map((item) => (
                        <button
                          key={item.name}
                          className="coverage-item"
                          onClick={() => setCoverage(item.name)}
                        >
                          <span>{item.name}</span>
                          <span>{item.date || "—"}</span>
                        </button>
                      ))}
                      {currentCoverage && (
                        <dialog
                          ref={coverageDialog}
                          aria-label={currentCoverage.name}
                          onClose={() => setCoverage("")}
                        >
                          <h2>{currentCoverage.name}</h2>
                          <p>{currentCoverage.details}</p>
                          {currentCoverage.name === "Bank activity through" &&
                            !status && (
                              <dl>
                                {active
                                  .filter(
                                    (a) =>
                                      a.bank_through ||
                                      [
                                        "Checking",
                                        "Savings",
                                        "Credit card",
                                      ].includes(a.kind),
                                  )
                                  .map((a) => (
                                    <div key={a.id}>
                                      <dt>{a.name}</dt>
                                      <dd>
                                        {a.bank_through ||
                                          "No processed activity"}
                                      </dd>
                                    </div>
                                  ))}
                              </dl>
                            )}
                          <div className="actions">
                            <button
                              onClick={() => coverageDialog.current?.close()}
                            >
                              Close
                            </button>
                          </div>
                        </dialog>
                      )}
                    </section>
                  )}
                </>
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
