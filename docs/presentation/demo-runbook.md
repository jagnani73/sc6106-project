# InvoiceChain: live demonstration runbook

This runbook covers the live demonstration on Monday 14 December 2026. The demonstration runs on Sepolia with MetaMask and is planned at 4:40. It starts after slide 8 of the deck and ends before slide 9. The rest of the 5 minutes is a buffer for the switch between the slides and the browser.

- The spoken lines are in quotation blocks. Read them as written.
- Text in square brackets is a note for the presenters.
- Fallback A runs the same steps on a local test chain. Fallback B uses the backup screenshot slides.

> **Note:** The team presented with the recorded video instead (link in the README). Since that recording, `INV-2026-001` to `INV-2026-004` are all used on Sepolia. For a new live demonstration, use `INV-2026-005` in place of `INV-2026-002`, and make a new prepared invoice with `scripts/make_demo_invoice.py` in place of `INV-2026-003`.

## Roles and accounts

Use four MetaMask accounts. Each account must hold Sepolia ETH for gas.

| Role | Account | Needs before the class |
| --- | --- | --- |
| Admin and verifier | The deployer account | In `ADMIN_WALLETS` on the server. Holds `VERIFIER_ROLE`. |
| Supplier | A verified company | Sepolia ETH. |
| Buyer | A verified company | Sepolia ETH and tSGD for the face values it repays. |
| Financier | A verified company with the financier flag | Sepolia ETH and tSGD for the ask prices it pays. |

The admin account is not used in the live steps. It runs the checks and the event sync before the class.

## Demo data

| Item | Value |
| --- | --- |
| Live invoice | `INV-2026-002`, document `docs/demo/INV-2026-002.pdf` |
| Supplier and buyer on the document | Acme Components Pte Ltd (UEN 201912345A) to Global Retail Pte Ltd (UEN 198700001K) |
| Face value | `4250.00` tSGD |
| Issue date | `2026-12-06` |
| Due date | `2027-02-04` |
| Description | `Packaging materials (PO 7790)` |
| Duplicate attempt | Invoice number `INV 2026 002`, all other fields the same |
| Ask price | `4200.00` tSGD |
| Prepared invoice | `INV-2026-003`, with its document `docs/demo/INV-2026-003.pdf` and the same face value, dates and ask price as `INV-2026-002`. Register and confirm it before the class. |

With the 0.5% platform fee, the expected amounts are:

- The financier pays 4,200.00 tSGD.
- The supplier receives 4,179.00 tSGD, and the treasury receives a fee of 21.00 tSGD.
- The buyer repays 4,250.00 tSGD to the financier, which receives 50.00 tSGD more than it paid.

> **Warning:** Do not use `INV-2026-001` or `docs/demo/INV-2026-001.pdf`. The Sepolia walkthrough of 6 to 7 December repaid that invoice as token 1. A financed or repaid invoice keeps its invoice key and document key forever, so the registry refuses both.

> **Warning:** Each registration uses up its invoice number and its document for this supplier. Never rehearse on Sepolia with `INV-2026-002` or its PDF.

### Make a new document

The prepared invoice and any Sepolia rehearsal each need a document that no live invoice of this supplier uses.

- Use a PDF, PNG or JPEG file of 2 MB or less.
- Make a one-page invoice in a word processor, with the new invoice number, and export it as PDF.
- Do not copy `INV-2026-002.pdf` or `INV-2026-001.pdf`. The same bytes give the same document hash.

The sample PDFs name Acme Components and Global Retail. If the Sepolia companies have other names, say that the document is sample data.

## Choose the host

| Host | Address | Use |
| --- | --- | --- |
| Render | https://sc6106-invoicechain.onrender.com | Main host. |
| Local server against Sepolia | http://localhost:5000 | Backup host, or the main host if the app is not on Render. |
| Fallback A (local chain) | http://127.0.0.1:5055 | Only if Sepolia, the RPC node or MetaMask fails. |

- The app runs on Render at https://sc6106-invoicechain.onrender.com. A free Render service sleeps after 15 minutes without traffic, so open it a few minutes before you start.
- Open the local Sepolia server as `localhost` and Fallback A as `127.0.0.1`. Browsers share cookies across ports of one host name, and both servers use the same session cookie and the same `SECRET_KEY`. Two host names keep the two sessions apart.
- Each host has its own database. Prepare `INV-2026-003` on the host that you present from.

## Choose how to switch roles

The live steps switch roles four times. Choose one of these two methods before the rehearsal.

- **Method 1: one Chrome profile per role.** Each profile holds MetaMask with one account and stays signed in. A role switch is a window switch.
- **Method 2: one profile.** For each switch, click "Sign out", which also disconnects the account. Then click "Connect wallet", select the next account in the MetaMask picker and sign the message. A signature costs no gas.

Use Method 1 if you can. Method 2 adds an account picker and a signature to each of the four switches, in front of the audience. A wrong choice in the picker also stops the step, because sign-in accepts exactly one account. Method 1 costs more set-up: you import each account into the MetaMask of its own profile.

## Checklist before the demonstration

### The day before

1. Decide the main host (see "Choose the host").
2. If you use Render, check that the Render Postgres database is less than 30 days old. A free Render database expires 30 days after creation.
3. On the main host, sign in as the admin and open `/admin`.
4. Check that every deployment check shows "yes".
5. Click "Sync events now" until the message says that the index is up to date.
6. Check that the page shows no warning about failed events.
7. Check that the supplier, the buyer and the financier are verified companies, and that the financier has the financier flag.
8. Do steps 3 to 6 again on the backup host.
9. Check the Sepolia ETH balance of each account.
10. As the buyer and as the financier, click "Get tSGD". The faucet gives 100,000 tSGD per wallet per day.
11. Run `npx ganache@7.9.2 --version` once while you are online, so that Fallback A starts without a download.
12. Rehearse the full demonstration on the local chain (Fallback A), with a stopwatch.
13. Rehearse the funding step once on Sepolia, with a new invoice number and a new document. Note whether MetaMask asks for one confirmation or two.

### On the day, before the class

> **Warning:** Prepare `INV-2026-003` on the host that you present from. Its invoice number and document stay in that host's database.

1. As the supplier, register `INV-2026-003` with its new document.
2. As the buyer, confirm `INV-2026-003`.
3. With Method 1, sign in once in each profile. With Method 2, connect each account once, so that MetaMask knows the site. Sessions last 8 hours.

### At least 15 minutes before the slot

> **Warning:** A free Render service stops after 15 minutes without traffic. The first request after that takes about one minute.

1. If you use Render, open the Render URL and keep the tab open.
2. Reload a page at least every 10 minutes until the demonstration.
3. Start the local server against Sepolia: `.venv/Scripts/flask --app wsgi run`. It reads the Sepolia settings in `.env`.
4. Open http://localhost:5000 and check that the pages load.
5. Optional: start Fallback A now, while you are online, and open http://127.0.0.1:5055 once. Then it is ready as a quick switch.
6. Unlock MetaMask and select the Sepolia network.
7. Close other tabs and notifications.
8. Zoom the browser so that the back of the room can read the pages.
9. Keep `docs/demo/INV-2026-002.pdf` and the demo values ready to copy.
10. Open the supplier page as the supplier.

## Demonstration steps

| Step | Role | Clock | Duration |
| --- | --- | --- | --- |
| 1. Register the invoice and try a duplicate | Supplier | 0:00 to 1:15 | 1:15 |
| 2. Confirm the invoice | Buyer | 1:15 to 1:55 | 0:40 |
| 3. List the invoice | Supplier | 1:55 to 2:35 | 0:40 |
| 4. Fund the invoice | Financier | 2:35 to 3:25 | 0:50 |
| 5. Show the invoice page | Any role | 3:25 to 3:50 | 0:25 |
| 6. Repay the invoice | Buyer | 3:50 to 4:30 | 0:40 |
| Close | Any role | 4:30 to 4:40 | 0:10 |

### Step 1. The supplier registers an invoice (1:15)

1. On the supplier page, use the "New invoice" form at the top. If it is collapsed, click "New invoice" to open it.
2. Select the buyer company.
3. Enter the demo values for `INV-2026-002` and attach `docs/demo/INV-2026-002.pdf`.
4. Click "Save and register on-chain", then confirm `createInvoice` in MetaMask.

> The supplier registers the invoice. Our server keeps the document off-chain, and the registry receives only its hashes.

5. Wait for the success message. The invoice shows as pending, with a token number. Note this number (`#N`): steps 4 and 5 find the invoice by it.

> Now the supplier tries to register the same invoice again, with spaces in place of the hyphens. Our server removes separators before it computes the key, so it refuses the copy before any gas is spent.

[Say this line before step 6. It gives the public nodes about one block to see the new invoice.]

6. The form resets after a registration, and the issue date returns to today. Enter the demo values again, but type the invoice number as `INV 2026 002`, and attach the same PDF.
7. Click "Save and register on-chain".

Expected result: the page refuses at once, with no MetaMask prompt: "This invoice number already backs invoice #N for this buyer. It cannot be financed twice."

The public RPC spreads requests across nodes, and one node can lag behind another. If the server's node has not seen the new invoice yet:

- The upload can pass, and the page then stops at the simulation with "This invoice number already backs invoice #N for this buyer. It cannot be financed twice. The draft is saved in the list below." This is also a refusal. Point to the message.
- If MetaMask opens a prompt for the copy, click "Reject" in MetaMask. Wait one block, then do step 7 again.
- In both cases a draft row `INV 2026 002` stays in the list. Delete it with "Delete draft" after the class.

### Step 2. The buyer confirms (0:40)

1. Switch to the buyer.
2. On the buyer page, find `INV-2026-002`. Optional: click "View document".
3. Click "Confirm", accept the confirmation question, then confirm in MetaMask.

Expected result: the status changes to confirmed.

> The buyer checks the document and confirms the debt from its own wallet. Without this confirmation, nobody can list the invoice.

### Step 3. The supplier lists (0:40)

1. Switch to the supplier.
2. On the row of `INV-2026-002`, click "List".
3. Enter the ask price `4200.00`. The dialog shows the discount, the yield and the fee.
4. Click "List on the market", then confirm in MetaMask.

Expected result: the status changes to listed.

> The supplier offers the invoice at four thousand two hundred tSGD, below its face value of four thousand two hundred and fifty. The dialog shows the discount and the platform fee before the wallet opens.

### Step 4. The financier funds (0:50)

1. Switch to the financier.
2. The marketplace shows no invoice numbers. Find the row of token `#N`, with the face value 4,250.00 and the ask price 4,200.00 tSGD, and click "Fund".
3. Read the review aloud in brief: the amount, the supplier payout and the fee.
4. Confirm the review, then confirm in MetaMask.

Expected result: MetaMask asks once when it batches the approval and the payment (EIP-5792). Otherwise the page labels two prompts "Step 1 of 2" and "Step 2 of 2". Confirm both. The status changes to funded.

> The financier reviews the payment and confirms it. In one transaction, the financier pays the ask price, the supplier receives it less the fee, and the invoice token moves to the financier.

If MetaMask asks twice, say:

> This wallet does not batch the two calls, so it asks twice: first for the approval of the amount, and then for the payment.

### Step 5. The invoice page (0:25)

1. Click the token link `#N`.
2. Scroll to "Timeline".
3. Click one transaction link. Etherscan opens in a new tab. Close that tab to go back to the app.
4. If time allows, click "Verify document against the chain". The result is a match.

> The invoice page rebuilds this history from contract events. Each line links to its transaction on Etherscan, and the browser can check the document against the hash in the registry.

### Step 6. The buyer repays (0:40)

1. Switch to the buyer.
2. On the row of `INV-2026-002`, click "Repay".
3. The review shows the face value, the payee and no fee. Confirm the review, then confirm in MetaMask.

Expected result: one confirmation, or two labelled steps, as in step 4. The status changes to repaid.

> The buyer repays the face value. The contract pays the current holder of the invoice token, so the buyer does not need to know who financed the invoice.

### Close (0:10)

> We have now taken one invoice through its full lifecycle on Sepolia, and our server has refused a second copy of it.

[Switch back to the slides and click to slide 9.]

## If a transaction is slow

Sepolia makes a block about every 12 seconds. Say this while you wait:

> Sepolia produces a new block about every twelve seconds, so the confirmation takes a moment.

If the transaction is still pending after about 30 seconds, say:

> The public test network is busy. The transaction is pending, and the page will update when a block includes it.

- Do not send the same transaction again while the first one is pending.
- If the page shows a warning after the transaction is mined, reload the page. The server reads the transaction from the chain.

## If time runs short

- If step 1 or step 2 stalls, use the prepared invoice `INV-2026-003`. It is already confirmed, so continue at step 3 with its token number. For the duplicate attempt, type `INV 2026 003` with any new document.
- If you are behind after step 4, show only the timeline in step 5.
- Keep the duplicate attempt. It is the main point of the demonstration.

## If the main host fails

1. Open the backup host at http://localhost:5000.
2. Sign in again with the role that you need. Each host has its own session.
3. Continue at the current step. The chain holds the invoice state, so the backup host shows the same status after its sync.

The backup host has its own database. It shows the invoice, but not the invoice number or the document that you uploaded on the main host.

## Fallback A: local chain with demo data

Use Fallback A when Sepolia, the RPC node or MetaMask fails. It runs the same contracts on a local ganache chain. A debug-only test wallet replaces MetaMask, and `scripts/seed_local.py` fills the app with demo companies and one invoice in each main state.

> **Warning:** The pages load web3.js and Pico CSS from jsDelivr. Fallback A needs internet access, unless the browser has cached these files from an earlier visit to http://127.0.0.1:5055. With no internet access at all, use Fallback B.

> **Warning:** Fallback A takes several commands. Start it before the class if you want it as a quick switch. Rehearse it the day before.

Run each command from the repository root in Git Bash.

1. In terminal 1, start the local chain:
   ```bash
   npx ganache@7.9.2 --chain.chainId 1337 --server.port 8546 --wallet.deterministic
   ```
2. In terminal 2, build the contract artifacts if `build/artifacts` is missing or the contracts changed:
   ```bash
   pnpm run build:abi
   ```
3. Deploy the contracts to the local chain. The script prints the admin address (account #0).
   ```bash
   .venv/Scripts/python scripts/deploy_local.py --out instance/deploy-local.json
   ```
4. Delete the database of an earlier run, if there is one. The seed script needs a fresh chain and a fresh database.
   ```bash
   rm -f instance/demo-local.db
   ```
5. Set the debug settings. Replace `<account #0>` with the address from step 3.
   ```bash
   export FLASK_DEBUG=1 DEV_WALLET_RPC=http://127.0.0.1:8546 RPC_URL=http://127.0.0.1:8546 CHAIN_ID=1337 EXPLORER_URL= DEPLOYMENT_FILE=instance/deploy-local.json ADMIN_WALLETS=<account #0> DATABASE_URL=sqlite:///demo-local.db
   ```
6. Create the tables, then start the debug server on port 5055:
   ```bash
   .venv/Scripts/flask --app wsgi db upgrade
   .venv/Scripts/flask --app wsgi run --port 5055
   ```
7. In terminal 3, seed the demo data. The script uses http://127.0.0.1:5055 and http://127.0.0.1:8546 by default.
   ```bash
   .venv/Scripts/python scripts/seed_local.py
   ```
8. Open http://127.0.0.1:5055. The account switcher is in the bottom-left corner.

Use Git Bash for step 5. `EXPLORER_URL=` must be an empty value, so that the pages show no Etherscan links for the local chain.

### Seeded accounts and invoices

| Account | Company | Role |
| --- | --- | --- |
| #0 | None | Admin and verifier |
| #1 | Acme Components Pte Ltd | Supplier |
| #2 | Global Retail Pte Ltd | Buyer |
| #3 | Lion City Capital Pte Ltd | Financier |
| #4 | Harbour Finance Pte Ltd | Financier |
| #5 | Orchard Trading Pte Ltd | Pending application |

Acme invoices Global Retail. `INV-2026-101` is repaid, `102` is funded, `103` is listed, `104` is confirmed, `105` is pending and `106` is a draft.

### Local demonstration path

Each step uses the invoice that is already in the right state. To switch roles, select the account in the switcher, click "Sign out", then click "Connect wallet".

1. **Supplier (#1):** click "Register on-chain" on the draft `INV-2026-106`. Then, in the "New invoice" form, select the buyer Global Retail. Enter the number `INV 2026 104`, valid dates and a face value, and attach `docs/demo/INV-2026-002.pdf`. The page refuses it as a duplicate of invoice #4.
2. **Buyer (#2):** confirm `INV-2026-105`.
3. **Supplier (#1):** list `INV-2026-104` at an ask price below its face value of 15,375.50 tSGD.
4. **Financier (#3):** fund `INV-2026-103`. The test wallet sends two labelled steps. For one batched call, run `localStorage.setItem('devWallet.batch', '1')` in the browser console before the step.
5. **Invoice page:** open invoice #1 to show the full timeline from registration to repayment.
6. **Buyer (#2):** repay `INV-2026-102`.

Say this when you switch to Fallback A:

> We cannot reach the test network or the wallet, so we run the same contracts on a local test chain with prepared data.

## Fallback B: backup screenshot slides

Use Fallback B when Fallback A is not running or also fails.

1. Go to slide 14 in the deck.
2. Show slides 14 to 17: the supplier page, the buyer page, the financier page and the invoice timeline. The speaker notes of each slide hold the lines to say.
3. Go back to slide 9 and continue the talk.

Say this first:

> We will show the same steps with screenshots from our local test chain.

The screenshots come from `scripts/seed_local.py` on a local chain. They are described in `docs/screenshots/README.md`.
