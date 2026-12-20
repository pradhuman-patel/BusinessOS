# BusinessOS

**Local-first bookkeeping for hotel owners and managers.**

BusinessOS is designed to bring daily hotel reports, bank transactions, credit cards, loans and cash counts into one workspace. Owners will be able to see how the property is performing, find gaps in the books and trace a reported total back to the records behind it.

## Local workspaces

After installing client and server dependencies, run these commands from the project root in separate terminals.

| Workspace | Start command | Local address | SQLite file |
| --- | --- | --- | --- |
| Testing | `npm start` | [Testing](http://127.0.0.1:8000) | `~/.businessos/hotel.sqlite3` |
| Production | `npm run production` | [Production](http://127.0.0.1:8001) | `~/.businessos/production.sqlite3` |

Testing retains existing data. Production opens with an empty hotel setup and a fixed accounting start of January 1, 2027. Check the environment label before entering data. The development server uses testing.

Create the official hotel profile and accounts in production. On January 1 or later, enter verified December 31 closing amounts as January 1 opening balances. Use bank and card exports with posting dates from January 1 onward and loan exports containing only activity from that date. Mixed-period exports require a new export before processing. Keep backups of the two databases separate.

## Backup and restore

Open **Edit profile → Backup and restore** or use the same panel on the initial setup screen. Select **Back up Testing** or **Back up Production**. Each snapshot includes the entire local database, including original uploads. The two histories live under `~/.businessos/backups/testing/` and `~/.businessos/backups/production/`.

Close other tabs and any additional servers using the same database before restoring. Choose a timestamp, select **Restore**, and type the environment name. BusinessOS checks the file checksum, database integrity and environment, then saves the current state before replacing it. To undo, restore the **Before restore** snapshot from that operation.

Backups are local, unencrypted and retained until manually removed. Keep a copy on a separate encrypted drive to protect against device loss. Preserve the folder structure and filenames when copying backups back to this computer. Only restore trusted files.

## A typical day with BusinessOS

1. **Import the day's records.** Upload a SynXis daily report and a bank or card export. Confirm the business date and account, then preview new rows, duplicates and errors before approving the import.
2. **Review exceptions.** Open **Needs Attention** to investigate unmatched deposits, split a purchase across categories or explain a cash drawer shortage.
3. **Check performance.** Select a reporting period to compare revenue with expenses. See which days are missing and when each account was last reconciled.

## Planned features

| Workspace | What you’ll be able to do |
| --- | --- |
| **Dashboard** | Track revenue excluding collected tax, operating expenses, preliminary profit, cash and debt. Review occupancy, average daily rate and revenue per available room. |
| **Transactions** | Search by merchant, date, account or amount. Attach receipts, categorize purchases, link transfers and inspect the original import. |
| **Accounts** | Add checking, savings, credit cards, loans and cash drawers. Verify opening balances, review amounts owed and archive accounts while preserving history. |
| **Cash management** | Compare expected and counted cash at shift close. Record overages, shortages, transfers to the safe and bank deposits separately. |
| **Reconciliation** | Compare posted activity with statement balances. See the remaining difference and track import coverage separately from reconciliation. |
| **Reports & Taxes** | Review preliminary profit and loss, cash activity, expense detail and collected taxes. Check missing records and unresolved items before approving month-end close. |

## How BusinessOS will handle hotel revenue

A guest pays by card on Monday and the bank receives a combined deposit on Wednesday. The hotel’s property management system records the sale on Monday. Counting Wednesday’s deposit as another sale would overstate revenue.

BusinessOS will keep the sale, collected tax, guest payment, processor settlement and bank deposit separate. If the daily report cannot explain the deposit, the match will stay open for review until supporting evidence is available.

## Accounting and data controls

- **Local storage.** The pilot will use files you select on your device, with support for SynXis daily PDF reports and CSV or Excel bank and card exports. No bank login will be required.
- **Duplicate protection.** Import previews will flag overlapping records and keep month-to-date and year-to-date figures separate from daily revenue.
- **Accurate balances.** A double-entry ledger will keep internal transfers out of profit, prevent card payments from counting as a second expense and separate loan principal from interest and fees.
- **Traceable corrections.** Adjustments will preserve the original activity and its source. Reports will flag incomplete periods and link totals to supporting records or calculations.

## Future plans

Later releases may add approved employee hours from timekeeping systems, draft lodging tax worksheets and a local AI assistant for categorization and financial questions. Owners will review AI suggestions before posting. Payroll processing and automatic tax filing are outside the pilot.
