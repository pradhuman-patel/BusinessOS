import { useState, useEffect, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Building2,
  ArrowRight,
  ShieldCheck,
  MapPin,
  Globe2,
  BedDouble,
  CalendarDays,
  Coins,
} from "lucide-react";
import { Input } from "./components/ui/input";
import { Hotel } from "./Hotel";
import "@fontsource-variable/inter/index.css";
import "./style.css";

const fields = {
  name: ["Hotel name", Building2, "e.g. Harbor House Hotel"],
  location: ["Location", MapPin, "City, state or region"],
  timezone: ["Time zone", Globe2, "Select time zone"],
  currency: ["Currency", Coins, "Select currency"],
  start_date: ["Financial start date", CalendarDays, ""],
  rooms: ["Number of rooms", BedDouble, "e.g. 48"],
} as const;
type Key = keyof typeof fields;
export type Profile = Record<Exclude<Key, "rooms">, string> & {
  rooms: number;
  id: string;
};
type Setup = {
  environment: "Testing" | "Production";
  official_start: string | null;
  profile: Profile | null;
  zones: string[];
  currencies: Record<string, string>;
};
const keys = Object.keys(fields) as Key[];
function App() {
  const [data, setData] = useState<Setup>();
  const [editing, edit] = useState(false);
  const [busy, saving] = useState(false);
  const [error, report] = useState("");
  const [errors, mark] = useState<Partial<Record<Key, string>>>({});
  async function load() {
    report("");
    try {
      const res = await fetch("/api/setup");
      if (!res.ok) throw Error();
      const setup: Setup = await res.json();
      document.title = setup.environment + " · BusinessOS";
      setData(setup);
    } catch {
      report(
        "Couldn’t open your profile. Check the local server and try again.",
      );
    }
  }
  useEffect(() => {
    void load();
  }, []);
  if (!data)
    return (
      <main className="p-10" role="status">
        {error || "Opening BusinessOS…"}
        {error && <button onClick={load}>Retry</button>}
      </main>
    );
  const { profile: p, zones, currencies } = data;
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const environment = (
    <span className="environment" data-mode={data.environment}>
      {data.environment}
      {data.official_start && " · Starts Jan 1, 2027"}
    </span>
  );
  if (p && !editing)
    return (
      <Dashboard environment={environment} hotel={p} edit={() => edit(true)} />
    );
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !data) return;
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form)) as Record<
      Key,
      string
    >;
    const issues: Partial<Record<Key, string>> = {};
    for (const key of keys)
      if (!values[key].trim()) issues[key] = "This field is required.";
    if (
      !/^[0-9]+$/.test(values.rooms) ||
      !Number.isSafeInteger(+values.rooms) ||
      +values.rooms < 1
    )
      issues.rooms = "Enter a positive whole number.";
    function invalid() {
      mark(issues);
      document.getElementById(keys.find((k) => issues[k])!)?.focus();
    }
    report("");
    if (Object.keys(issues).length) return invalid();
    mark({});
    saving(true);
    try {
      const res = await fetch("/api/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...values, rooms: Number(values.rooms) }),
      });
      if (res.status === 422) {
        for (const problem of (await res.json()).detail)
          issues[problem.loc[1] as Key] = "Check this value and try again.";
        saving(false);
        return invalid();
      }
      if (res.status === 409) {
        report((await res.json()).detail);
        return;
      }
      if (!res.ok) throw Error();
      setData({ ...data, profile: await res.json() });
      edit(false);
      window.scrollTo(0, 0);
    } catch {
      report(
        "Couldn’t confirm the save. Your entries are still here. Check local storage and try again.",
      );
    } finally {
      saving(false);
    }
  }
  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <span>
            <Building2 size={24} />
          </span>
          BusinessOS
        </div>
        <div className="intro">
          <h2>
            Hotel finances,
            <br />
            <em>in one place.</em>
          </h2>
          <p>
            From daily activity to month-end close, keep your property’s books
            in order.
          </p>
        </div>
        <Hotel />
      </aside>
      <main>
        <div className="content">
          {environment}
          <div className="eyebrow">
            {p ? "Settings" : "Welcome to BusinessOS"}
          </div>
          <h1>{p ? "Edit hotel profile" : "Set up your hotel"}</h1>
          <p>
            {p
              ? "Update your property details."
              : "Enter your property details to create your local workspace."}
          </p>
          <form noValidate onSubmit={submit}>
            <fieldset
              disabled={busy}
              className="min-w-0 grid grid-cols-1 sm:grid-cols-2 gap-x-5 gap-y-5"
            >
              {keys.map((k) => {
                const [label, Icon, placeholder] = fields[k];
                const props = {
                  id: k,
                  name: k,
                  required: true,
                  defaultValue:
                    (k === "start_date" ? data.official_start : null) ??
                    p?.[k] ??
                    (k === "timezone" && zones.includes(zone) ? zone : ""),
                  "aria-invalid": !!errors[k],
                  "aria-describedby": errors[k] ? k + "-error" : undefined,
                  onChange: () => mark((old) => ({ ...old, [k]: undefined })),
                };
                return (
                  <div
                    key={k}
                    className={
                      k === "name" || k === "location" ? "sm:col-span-2" : ""
                    }
                  >
                    <label htmlFor={k}>{label}</label>
                    <div className="relative">
                      <Icon
                        size={18}
                        aria-hidden
                        className="absolute left-3 top-4 pointer-events-none text-muted"
                      />
                      {k === "timezone" || k === "currency" ? (
                        <select {...props}>
                          <option value="">{placeholder}</option>
                          {(k === "timezone"
                            ? zones
                            : Object.keys(currencies)
                          ).map((s) => (
                            <option key={s} value={s}>
                              {k === "timezone"
                                ? s.replaceAll("_", " ")
                                : s + " · " + currencies[s]}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <Input
                          {...props}
                          readOnly={k === "start_date" && !!data.official_start}
                          type={k === "start_date" ? "date" : "text"}
                          inputMode={k === "rooms" ? "numeric" : undefined}
                          placeholder={placeholder}
                          maxLength={
                            k === "name"
                              ? 120
                              : k === "location"
                                ? 200
                                : undefined
                          }
                        />
                      )}
                    </div>
                    {errors[k] && <small id={k + "-error"}>{errors[k]}</small>}
                  </div>
                );
              })}
            </fieldset>
            {error && <p role="alert">{error}</p>}
            <div className="flex gap-3 mt-8">
              {p && (
                <button
                  className="secondary"
                  disabled={busy}
                  type="button"
                  onClick={() => {
                    edit(false);
                    mark({});
                    report("");
                  }}
                >
                  Cancel
                </button>
              )}
              <button disabled={busy} className="grow">
                {busy ? "Saving…" : p ? "Save changes" : "Create workspace"}
                <ArrowRight size={18} />
              </button>
            </div>
          </form>

          <footer>
            <ShieldCheck size={16} />
            Your data stays on this device.
          </footer>
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

import { Dashboard } from "./Dashboard";
import "./dashboard.css";
