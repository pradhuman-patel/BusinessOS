import { money } from "./Opening";

const columns = {
  amount: "Paid",
  principal: "Principal",
  interest: "Interest",
  escrow: "Escrow",
  "late charge": "Late charges paid",
  assessed: "Fees assessed",
};

export type Report = {
  matched?: number;
  currency: string;
  start: string;
  end: string;
  starting: string;
  balance: string;
  periods: Record<string, string>[];
};

export function LoanReport({
  report,
  active,
}: {
  report: Report;
  active: boolean;
}) {
  const format = money(report.currency);
  const amount = (value: string) => format(BigInt(value));
  const total = report.periods[0];
  return (
    <section className="loan-report">
      <h3>Loan balance as of {report.end}</h3>
      <strong>{amount(report.balance)}</strong>
      <p>
        Estimated principal before the first payment on {report.start} was{" "}
        {amount(report.starting)}. The {total.payments} payments reduced
        principal by {amount(total.principal)}. All subsequent balances match
        the lender’s figures.
      </p>
      <div
        className="scroll"
        tabIndex={0}
        role="region"
        aria-label="Loan payment breakdown"
      >
        <table>
          <thead>
            <tr>
              <th>Year</th>
              <th>Payments</th>
              {Object.values(columns).map((label) => (
                <th key={label}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {report.periods.map((row) => (
              <tr key={row.period}>
                <th scope="row">{row.period}</th>
                <td>{row.payments}</td>
                {Object.keys(columns).map((key) => (
                  <td key={key}>{amount(row[key])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {BigInt(total.assessed) > 0n && (
        <p>
          {amount(total.assessed)} in separate fee assessments left principal
          unchanged. Payment of these fees is unconfirmed.
        </p>
      )}
      <p>
        {active
          ? "The latest approved CSV supplies the loan balance. Review current bank matches in Hotel Desk before posting."
          : "This report is excluded from balance synchronization and bank matching."}
        {active && report.matched != null && (
          <>
            {" "}
            {report.matched} of {total.payments} payments matched.{" "}
            <a href="#activity">View bank activity</a> and filter by Loan
            matched.
          </>
        )}
      </p>
    </section>
  );
}
