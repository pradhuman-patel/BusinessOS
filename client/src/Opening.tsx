import { useState } from "react";
import type { Profile } from "./main";
import { Input } from "./components/ui/input";

export type Opening = {
  amount: string;
  as_of: string;
  currency: string;
  source: string;
  notes: string;
};
export const localDay = (hotel: Profile) =>
  new Intl.DateTimeFormat("sv-SE", {
    timeZone: hotel.timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format();

export function money(currency: string) {
  const formatter = new Intl.NumberFormat("en-US", {
    currency,
    style: "currency",
  });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  const scale = 10n ** BigInt(digits);
  return (value: bigint) => {
    const abs = value < 0n ? -value : value;
    const fraction = (abs % scale).toString().padStart(digits, "0");
    return (
      (value < 0n ? "−" : "") +
      formatter
        .formatToParts(abs / scale)
        .map((p) => (p.type === "fraction" ? fraction : p.value))
        .join("")
    );
  };
}

export function OpeningFields({
  hotel,
  initial,
  kind,
  onChange,
}: {
  hotel: Profile;
  initial?: Opening | null;
  kind: string;
  onChange: (o: Opening | undefined) => void;
}) {
  const [draft, setDraft] = useState<Opening>(
    initial ?? {
      amount: "",
      as_of: hotel.start_date,
      currency: hotel.currency,
      source: "",
      notes: "",
    },
  );
  const changed =
    !!initial &&
    Object.keys(initial).some(
      (key) => initial[key as keyof Opening] !== draft[key as keyof Opening],
    );
  const needsCheck = changed || (!initial && !!draft.amount);
  const [checked, verify] = useState(false);
  function update(key: keyof Opening, value: string) {
    const next = { ...draft, [key]: value };
    setDraft(next);
    verify(false);
    onChange(next.amount ? next : undefined);
  }
  const label =
    kind === "Loan"
      ? "Principal owed"
      : kind === "Credit card"
        ? "Amount owed"
        : "Opening balance";
  return (
    <div className="opening">
      <div className="pair">
        <label>
          {label} ({hotel.currency})
          <Input
            inputMode="decimal"
            placeholder="Enter amount"
            required={!!initial}
            value={draft.amount}
            onChange={(e) => update("amount", e.target.value)}
            maxLength={25}
          />
        </label>
        <label>
          Balance as of
          <Input
            type="date"
            min={draft.amount ? hotel.start_date : undefined}
            max={draft.amount ? localDay(hotel) : undefined}
            required={!!draft.amount}
            value={draft.as_of}
            onChange={(e) => update("as_of", e.target.value)}
          />
        </label>
      </div>
      {draft.amount || initial ? (
        <>
          <label>
            Balance source
            <Input
              required
              pattern=".*\S.*"
              maxLength={160}
              value={draft.source}
              onChange={(e) => update("source", e.target.value)}
              placeholder="Statement date or cash count reference"
            />
          </label>
          <label>
            Notes (optional)
            <Input
              maxLength={500}
              value={draft.notes}
              onChange={(e) => update("notes", e.target.value)}
            />
          </label>
          {needsCheck ? (
            <>
              <p>
                {changed
                  ? "Saving will reverse and replace the previous opening. "
                  : ""}
                Use the starting amount before recording any later activity.
              </p>
              <label className="verify">
                <input
                  type="checkbox"
                  name="verified"
                  required
                  checked={checked}
                  onChange={(e) => verify(e.target.checked)}
                />
                I verified the amount and date against this source.
              </label>
            </>
          ) : (
            <p>Verified opening · Edit only to correct the starting balance.</p>
          )}
        </>
      ) : (
        <p>Leave blank to add later. Enter 0 for a confirmed zero balance.</p>
      )}
    </div>
  );
}
