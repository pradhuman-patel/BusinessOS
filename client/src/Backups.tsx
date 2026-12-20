import { useState } from "react";
import { DatabaseBackup } from "lucide-react";

type Snapshot = {
  id: string;
  created: string;
  size: number;
  kind: "manual" | "safety";
};
type History = { folder: string; items: Snapshot[] };
const when = (item: Snapshot) => new Date(item.created).toLocaleString();

async function request(path = "", body?: object) {
  const response = await fetch("/api/backups" + path, {
    cache: "no-store",
    ...(body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  });
  const result = await response.json();
  if (!response.ok)
    throw Error(
      typeof result.detail === "string"
        ? result.detail
        : "Backup operation failed.",
    );
  return result;
}

export function Backups({ environment }: { environment: string }) {
  const [history, list] = useState<History>();
  const [selected, select] = useState<Snapshot>();
  const [confirm, type] = useState("");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [notice, tell] = useState("");
  async function run(action: "list" | "create" | "restore") {
    wait(true);
    fail("");
    tell("");
    try {
      if (action === "restore" && selected) {
        await request("/restore", { id: selected.id, confirm });
        sessionStorage.setItem("restored", environment);
        location.reload();
        return;
      }
      if (action === "create") {
        await request("", { environment });
        tell(environment + " backup created and verified.");
      }
      list(await request());
    } catch (e) {
      fail(e instanceof Error ? e.message : "Unable to reach local storage.");
    } finally {
      wait(false);
    }
  }
  return (
    <details
      className="backups"
      onToggle={(e) => {
        if (e.currentTarget.open) void run("list");
        else {
          select(undefined);
          type("");
        }
      }}
    >
      <summary>
        <DatabaseBackup size={18} /> Backup and restore
      </summary>
      <p>
        Only {environment} data is included. Backups contain financial records
        and original uploads. Keep this folder private.
      </p>
      {history && <p className="folder">{history.folder}</p>}
      {error && <p role="alert">{error}</p>}
      <p role="status">{busy ? "Working…" : notice}</p>
      {selected ? (
        <div className="restore-confirm">
          <h3>Restore {environment}?</h3>
          <p>
            This replaces all {environment} data with the backup from{" "}
            {when(selected)}. A safety backup will be saved first. Close other
            BusinessOS tabs and save any unfinished work.
          </p>
          <label>
            Type {environment} to confirm
            <input
              autoComplete="off"
              value={confirm}
              onChange={(e) => type(e.target.value)}
              disabled={busy}
            />
          </label>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => {
                select(undefined);
                type("");
                fail("");
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="restore"
              disabled={busy || confirm !== environment}
              onClick={() => void run("restore")}
            >
              Restore {environment}
            </button>
          </div>
        </div>
      ) : (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() => void run("create")}
          >
            Back up {environment}
          </button>
          {history?.items.length === 0 && <p>No backups yet.</p>}
          <ul>
            {history?.items.map((item) => (
              <li key={item.id}>
                <div>
                  <b>{when(item)}</b>
                  <p>
                    {item.kind === "safety" ? "Before restore" : "Manual"} ·{" "}
                    {Math.ceil(item.size / 1024).toLocaleString()} KB
                  </p>
                </div>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    select(item);
                    tell("");
                    fail("");
                  }}
                >
                  Restore
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
