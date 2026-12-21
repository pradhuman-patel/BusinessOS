# BusinessOS

**Local-first bookkeeping for hotel owners and managers.**

BusinessOS runs locally for a single hotel. Owners can manage accounts, review imported transactions and compare bank and lender balances with the ledger.

## Project status · December 20, 2026

**Working pilot.** January 1, 2027 is the configured production start date. The app supports account setup and transaction review. Complete hotel bookkeeping and month-end close still require work.

| Area | Available today | Remaining work |
| --- | --- | --- |
| Accounts and ledger | Hotel profile, configurable accounts, verified opening balances, balanced postings and reversals | Manual transactions, exact category splits and receipt links |
| Bank and card imports | CSV/XLSX mapping, duplicate review, expense posting, deposit clearing, internal transfers, card payment matching and decision history | Handle credits and finance charges |
| Loans | CSV payment breakdown, annual totals, principal snapshots and bank matching | Post verified payment splits and resolve uncertain matches |
| Hotel revenue and deposits | SynXis daily revenue, separate tax liability, occupancy, ADR, room RevPAR and review of existing pending deposits | Reconcile payment records and processor settlements |
| Dashboard and reporting | Period selection, cash, debt, preliminary posted expenses and CSV differences | Cash counts, statement reconciliation, profit and loss, tax summaries, exports and period close |
| Data protection | Separate testing and production databases, verified manual backups and safety copies before restore | Arrange protected off-device backups and rehearse recovery |

**Reading balances.** A CSV balance is the institution’s reported amount on the displayed date. It can differ from the ledger while transactions await review. A loan match links evidence without posting principal or interest. A merchant deposit goes to clearing. Record hotel revenue separately to avoid counting a sale twice.

## Hotel expenses and preliminary profit

In **Transactions**, select **Expense review** under **All statuses**. Review the actual payee and purpose of a check or card purchase, choose a category and confirm. A card purchase counts once. Matching its payment moves funds between accounts. Keep owner activity, transfers, loan principal, payroll liabilities and capital purchases out of operating costs.

Open **Dashboard → Expense breakdown and profit calculation** for the selected month or year. Preliminary profit subtracts approved expenses from posted daily SynXis revenue excluding tax. The Hotel revenue tile retains its cumulative report figure. Missing daily reports and unreviewed expenses make profit incomplete. A dash means there is insufficient evidence.

In Testing, labeling a pre-opening purchase only affects the separate estimate. When cumulative revenue is available, the estimate includes confirmed historical and posted costs through the latest report date. Use **Review History** to undo a label or reverse a posting.

## Sales tax remittances

For a bank withdrawal, select **City Sales Tax** or **State Sales Tax** under **Transaction category**. Both reduce cash and the shared SynXis tax payable without changing operating expenses or profit. The classification records which authority received the payment. Historical Testing labels leave balances and estimates unchanged. Review or undo them under **Review history → Sales tax**.

## Owner withdrawals and contributions

In **Transactions**, open a checking or savings transaction and choose the owner classification. Outflows offer **Owner withdrawal** and inflows offer **Owner contribution**. Pending review flags explicit owner wording and recurring descriptions previously confirmed for the same account and direction. Suggestions never post automatically.

Confirm only when the transaction belongs in owner equity for your business. Check possible transfers, card payments, loans, reimbursements and merchant deposits first. Current confirmations affect the bank ledger and equity once. The dashboard separates posted owner activity from operating results. In Testing, pre-opening labels have no financial effect.

Use **Review history → Owner → Undo decision** to remove a label or reverse a posting on its original date. The original decision remains visible.

## Transfers and credit card payments

Process both exports and verify each opening balance. In **Transactions → Pending review**, open either row and select the other side under **Possible matches**. Verify the descriptions, accounts, dates and amount before choosing **Confirm match**.

BusinessOS checks for opposite amounts in the same currency on different accounts within seven calendar days. Automatic transfer suggestions look for transfer wording on either side.

For checks or other bank withdrawals, choose **Transaction category → Internal Transfer** to find deposits even when the description lacks transfer wording. Select the destination deposit and verify both accounts before choosing **Confirm transfer**. Two numbered checks from the same account posted on the same day can match a single deposit for their combined amount. If no deposit matches, the withdrawal remains unclassified. Confirmed transfers stay out of revenue and operating expenses.

Card payments need payment wording on the card credit. Resolve duplicate and loan questions first. Missing or ambiguous matches require review.

In **Testing** only, Pending review shows **Historical review** when both sides predate their respective opening balances. **Confirm historical match** links the records without posting. Undo the link in Review history. Neither action changes balances or financial totals. Pairs that cross the opening boundary are excluded.

For current activity, the two ledger postings use their original dates and a transfers-in-transit account. Neither creates income or expense. A card payment reduces the outstanding card balance. To correct a match, open **Review history → Transfer**, choose the decision and confirm **Undo match**. Both original postings and their reversals remain auditable.

## SynXis daily statistics

Choose **Upload → SynXis daily report** and select a searchable, single-page Statistics Report PDF. BusinessOS reads the business date from the report title. Check the hotel name, property code, currency, room counts and current-year Today column before approving. The first approved report establishes the property code for subsequent imports.

Approval posts daily room, food and beverage, and other revenue against PMS receivables. Tax posts separately as a liability. Cash, card, bank transfer and direct bill figures remain reference data alongside MTD, YTD and prior-year comparisons. Use separate settlement evidence to match bank deposits.

The dashboard defaults to Yearly. Switch to Monthly or use the arrows to change periods. Posted totals cover approved days in the selected calendar period. Hotel revenue shows the latest SynXis YTD or MTD total excluding tax. Open Statistics to compare the latest day, cumulative figures and posted activity. Balances are snapshots at the cutoff date. Occupancy uses occupied rooms divided by available rooms. ADR uses room revenue divided by revenue rooms. Room RevPAR uses room revenue divided by available rooms.

For a correction, review the existing day in **Import history**, withdraw it with a reason, then preview and approve the corrected PDF. Withdrawal reverses posted charges and preserves the source. Testing stores pre-start reports as historical evidence only. Production rejects reports before January 1, 2027.

**Verification** — 112 backend tests passed, the client built successfully, and browser checks passed with temporary data. Run `npm test`, `npm run build` and `npm run test:browser` to repeat these checks.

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
