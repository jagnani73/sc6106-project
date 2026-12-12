# InvoiceChain: SME invoice financing without double financing

Group project for SC6106 Blockchain Development Fundamentals (Part 1), Nanyang Technological University.

**Team** (equal contribution):

- Yashvardhan Jagnani (G2608248H)
- Maxine Koh (G2604856A)
- Li Yunwei (G2607134L)

**Demonstration video:** [InvoiceChain on Sepolia, slides and live demonstration (8 min 20 s)](https://entuedu-my.sharepoint.com/:v:/g/personal/g260005_e_ntu_edu_sg/IQAxom7Z47qTQIn8t9qmKsT-AYjxaUet_o8VcjEEo3w-MWE?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJPbmVEcml2ZUZvckJ1c2luZXNzIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXciLCJyZWZlcnJhbFZpZXciOiJNeUZpbGVzTGlua0NvcHkifX0&e=jb7lvY). **Live app:** https://sc6106-invoicechain.onrender.com

InvoiceChain is a decentralised application (DApp) for invoice financing, also called factoring. A small supplier sells a buyer-confirmed invoice to a financier at a discount and gets cash before the due date. By the due date, the buyer pays the full amount to the financier.

The DApp targets one fraud type: double financing. In that fraud, a supplier pledges the same invoice to more than one lender. Each lender sees only its own records, so no single lender can detect it. InvoiceChain keeps one shared registry of live invoices on Ethereum. The registry rejects a second invoice with the same supplier, buyer and invoice number, or a second invoice from the same supplier with the same document.

The registry catches exact duplicates only. A supplier who changes the invoice number and re-saves the document creates a new key. The buyer's on-chain confirmation is therefore the final control: no invoice can be financed until its buyer confirms the debt.

## Status

| Part | State |
| --- | --- |
| Smart contracts | Built. The Remix unit tests pass in the command-line runner. |
| Flask API and indexer | Built. The pytest suite passes. |
| Web pages | Built. The full flow was driven in Chrome with the debug-only test wallet on a local chain. Full invoice lifecycles ran on Sepolia with MetaMask: on 2026-12-07 locally, on 2026-12-10 on Render, where the one-confirmation payments and the one-account sign-in rule also passed, and on 2026-12-12 on Render for the demonstration video. |
| Sepolia deployment | Done on 2026-12-06. The app indexes it. See the addresses below. |
| Render deployment | Live at https://sc6106-invoicechain.onrender.com since 2026-12-10, from the Blueprint in `render.yaml`. |
| Report | Done, in `report/` (LaTeX). |
| Testing report | Done, in `docs/testing-report/` (LaTeX). |
| User manual | Done, in `docs/user-manual/` (LaTeX). |
| Slides and demo | Deck and demonstration video done. The spoken script, the demo runbook and the recording guide are in `docs/presentation/`. |
| Individual contribution reports | Each member writes their own. |

## How it works

1. **Verify.** A company signs in with one wallet account and applies with its name, UEN and contact email. The application is locked while the verifier reviews it. The platform verifier links each company wallet to its Singapore UEN with `registerCompany`. One UEN maps to one wallet. The verifier also decides whether the company is a financier (for example a bank or licensed lender). Only financiers can see listed invoices and fund them.
2. **Register.** The supplier uploads the invoice to the API. The API stores the document and invoice number off-chain and returns their hashes. The supplier then calls `createInvoice`, which mints an ERC-721 invoice token.
3. **Confirm.** The buyer checks the document and calls `confirmInvoice`. Nobody can list an invoice that the buyer has not confirmed.
4. **Finance.** The supplier calls `listInvoice` with an ask price below face value. A verified financier calls `fundInvoice`. The financier pays the ask price in tSGD, the supplier receives it less the platform fee, and the invoice token moves to the financier.
5. **Repay.** The buyer calls `repayInvoice`, at any time up to the due date or later. The market sends the face value to the token holder. After the due date and the grace period, the holder can call `markDefault`. A defaulted invoice can still be repaid.

```mermaid
stateDiagram-v2
    [*] --> Pending: createInvoice
    Pending --> Confirmed: confirmInvoice (buyer)
    Pending --> Rejected: rejectInvoice (buyer)
    Pending --> Cancelled: cancelInvoice (supplier)
    Confirmed --> Cancelled: cancelInvoice (supplier)
    Confirmed --> Listed: listInvoice (supplier)
    Listed --> Confirmed: delistInvoice (supplier)
    Listed --> Funded: fundInvoice (financier)
    Funded --> Repaid: repayInvoice (buyer)
    Funded --> Defaulted: markDefault (holder)
    Defaulted --> Repaid: repayInvoice (buyer)
```

A rejected or cancelled invoice releases its invoice key and document key, so the supplier can register a corrected invoice. A listed or financed invoice never releases them.

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>Jinja pages + web3.js] -- signs transactions --> M[MetaMask]
    M -- JSON-RPC --> S[(Sepolia<br/>TestSGD, InvoiceRegistry,<br/>InvoiceMarket)]
    U -- REST /api --> F[Flask API<br/>on Render]
    F -- reads receipts and logs --> S
    F -- SQLAlchemy --> D[(Render Postgres<br/>off-chain data + event cache)]
```

- **Chain as the source of truth.** Users sign every state change in MetaMask. The server never holds a key. After each transaction, the browser sends the hash to `POST /api/tx`. The server reads the receipt itself and applies only logs that the deployed contracts emitted. It reads the chain through the nodes listed in `RPC_URL`, in order, and moves to the next node when one refuses, for example because it pruned old history. If an event arrives after a later event of the same invoice or company, the server replays all events of that invoice or company in chain order.
- **Transactions sent outside the app.** Each page load calls `POST /api/sync`, at most once every 20 seconds. The sync scans contract logs up to two blocks below the chain head (`SYNC_CONFIRMATIONS`), so a transaction sent from Remix or Etherscan appears after two more blocks. Each scan starts 64 blocks below the last scanned block, so it also catches events that a short reorganisation moved. A page-load sync scans at most 10,000 blocks. The verifier's "Sync events now" scans up to 100,000 blocks.
- **Failed events.** If the server cannot apply an event, it stores the error with the event and retries at every sync. `GET /api/stats` reports the count as `failedEvents`, and the verifier page warns when it is above zero.
- **Off-chain data.** Invoice numbers, documents and descriptions stay in the database. Only their keccak256 hashes go on-chain. The invoice page recomputes the document hash in the browser and compares it with the registry.
- **Wallet sign-in.** The API uses a Sign-In with Ethereum style message (EIP-4361). The server checks that the signature recovers to the claimed address. A signature costs no gas.
- **Impact figures.** `GET /api/stats` computes platform figures. Most come from the indexed chain data: financed volume, average discount, time to confirm and to fund, and repayment rate. The count of blocked duplicates comes from the off-chain `duplicate_attempts` table: `POST /api/invoices` stores each upload that it refuses as a duplicate, and the figure counts each supplier, kind and existing invoice once. A duplicate that reverts on-chain is not counted.

### Pages and API

| Path | Purpose |
| --- | --- |
| `/` | Home page and platform figures |
| `/onboard` | Company application (name, UEN, contact email, financier request) |
| `/supplier`, `/buyer`, `/financier` | Role pages. The financier page shows the marketplace. |
| `/admin` | Verifier page: applications, companies, market settings, deployment checks |
| `/invoices/<id>` | A draft invoice, by its database id, before it goes on-chain |
| `/invoices/token/<id>` | A registered invoice, by its token id |
| `/api/auth/nonce`, `/api/auth/verify`, `/api/auth/logout`, `/api/me` | Wallet sign-in and session |
| `/api/companies`, `/api/companies/<wallet>/reject` | Applications and the company list |
| `/api/invoices`, `/api/invoices/<id>`, `/api/invoices/<id>/document` | Invoices and their documents |
| `/api/tokens/<id>` | ERC-721 token metadata |
| `/api/config`, `/api/stats` | Chain configuration, the invoice list limit (`listLimit`) and platform figures |
| `/api/tx`, `/api/sync` | The only routes that write chain data |

A draft is an invoice that the supplier uploaded but did not yet register on-chain. An upload with the same terms reuses the existing draft. A new upload never deletes a draft, because its registration may still be in flight; the supplier deletes old drafts from the supplier page. A draft links to its token when the `InvoiceCreated` event matches every term.

### Smart contracts

| Contract | Purpose |
| --- | --- |
| `TestSGD` | ERC-20 test stablecoin with a faucet (100,000 tSGD per wallet per day). It has no value. |
| `InvoiceRegistry` | Company registry and ERC-721 invoice tokens. Blocks duplicate invoice keys and document keys. Only the market can change financing status or move a token. |
| `InvoiceMarket` | Listing, funding, repayment and default. Charges a platform fee. Pausing stops new listings and funding, but repayment stays open. |

The contracts use OpenZeppelin Contracts 5.6.1: `ERC20`, `ERC721`, `AccessControl`, `Pausable`, `ReentrancyGuard` and `SafeERC20`.

Sepolia deployment (`deployments/sepolia.json`):

| Contract | Address |
| --- | --- |
| `TestSGD` | [0xdABEC049c5323cBAC5892810d9b2d3eEf022fCB1](https://sepolia.etherscan.io/address/0xdABEC049c5323cBAC5892810d9b2d3eEf022fCB1) |
| `InvoiceRegistry` | [0x29Af793FC8d7ceCf254c6FA15172666e27184168](https://sepolia.etherscan.io/address/0x29Af793FC8d7ceCf254c6FA15172666e27184168) |
| `InvoiceMarket` | [0x1b6EfBd1456a8b8F1e60B3A05C05D03437B0A0F1](https://sepolia.etherscan.io/address/0x1b6EfBd1456a8b8F1e60B3A05C05D03437B0A0F1) |

### Limits

| Item | Limit |
| --- | --- |
| Platform fee | 0.5% on Sepolia. The contract caps it at 5%. |
| Grace period before default | 1 day on Sepolia. The contract caps it at 30 days. |
| Invoice tenor | Up to 365 days on-chain. The API accepts due dates up to 364 days ahead. |
| Face value | From 1.00 to 1,000,000,000 tSGD, with at most 2 decimals |
| Document | PDF, PNG or JPEG, up to 2 MB |
| Invoice number | The API hashes a canonical form: upper case, letters A-Z and digits 0-9 only, every separator removed. `inv-2026-003`, `INV 2026 003` and `INV2026003` give the same key. The API refuses other letters and digits, for example look-alike Cyrillic letters. The page shows the number as typed, in upper case. |
| Invoice lists | `GET /api/invoices` returns at most 200 invoices (`LIST_LIMIT`): the newest first, or in the marketplace the earliest due date first. A table that reaches the limit shows "Only the first 200 rows are shown." under it. |
| Transaction reports | `POST /api/tx` accepts 60 reports per wallet per minute on each server worker |

### Security measures

- Roles: `VERIFIER_ROLE` registers and suspends companies and sets the financier flag. `PAUSER_ROLE` pauses the market. `DEFAULT_ADMIN_ROLE` grants roles, links the market once (`setMarket`), sets the token metadata URL (`setBaseURI`), and changes the fee, the treasury and the grace period.
- Only active financier companies can call `fundInvoice`. The API shows listed invoices and their documents to financiers only, so a competitor of the supplier or buyer cannot read them.
- The admin links the registry to the market once with `setMarket`. Nobody can change that link later, so no admin can take over financing status or move invoice tokens.
- The registry checks every status transition, even when the market calls it.
- The document key combines the supplier's UEN with the document hash. Another company cannot block a supplier's document by registering the same hash first.
- `fundInvoice` takes a `maxPrice`, so a relist at a higher price cannot overcharge the financier.
- The fee rate and the grace period are fixed when an invoice is listed. A later admin change cannot alter the agreed terms.
- The market blocks self-dealing: the supplier or buyer cannot fund their own invoice. It also blocks listing and funding while the supplier or the buyer is suspended. A suspended buyer can still repay.
- State changes happen before token transfers, and the funding and repayment functions use `nonReentrant`.
- The API checks file signatures on uploads, blocks cross-site writes, sends `nosniff`, and forbids framing by other sites (`X-Frame-Options: SAMEORIGIN`). The session cookie is `HttpOnly`, `SameSite=Lax` and, outside debug mode, `Secure`.
- The pages load web3.js and Pico CSS from jsDelivr with Subresource Integrity (SRI) hashes, so a changed file does not run.
- The pages simulate each transaction before the wallet prompt. A payment (fund or repay) is checked and reviewed before the tSGD approval, so a payment that would fail costs no approval gas. Only one payment runs at a time, so two payments cannot share one allowance. When a payment needs an approval and the wallet supports batched calls (EIP-5792, for example MetaMask smart accounts), the approval and the payment run as one atomic transaction with one confirmation. Other wallets ask twice: the button and the wallet prompts show "Step 1 of 2" and "Step 2 of 2", and the page waits until the network shows the approval before it simulates the payment. Irreversible actions, such as confirming an invoice, marking a default or pausing the market, ask for confirmation first.

### Trust assumptions

- The verifier is trusted to register only real companies, with the correct UEN for each wallet.
- The pauser can stop new listings and funding, but cannot stop repayment or move funds.
- The market contract never holds tokens. Each payment goes directly from the payer to the payee.
- The server operator and the wallets in `ADMIN_WALLETS` can read every stored document and invoice number. `ADMIN_WALLETS` gives off-chain access only. It does not give an on-chain role.

## Repository layout

```
contracts/              Solidity sources
contracts/tests/        Remix unit tests (*_test.sol) and test helpers
app/                    Flask app: API (app/api), indexer, chain reader, models
app/templates/          Jinja pages
app/static/             JavaScript, CSS and contract ABIs (app/static/abi, generated)
migrations/             Alembic migrations (Flask-Migrate)
tests/                  pytest API tests
scripts/build-abi.mjs   Compiles the contracts and writes the ABIs and build artifacts
scripts/deploy.py       Deploys to Sepolia, or records a Remix deployment
scripts/deploy_local.py Deploys to a local test chain for UI testing
scripts/seed_local.py   Fills a local test deployment with demo data
deployments/            Contract addresses per network
docs/                   Deployment guide, testing report, user manual, presentation, demo invoices
docs/demo/              Sample invoice PDFs for demonstrations
docs/screenshots/       Screenshots of every page, from the seeded local deployment
report/                 Project report (LaTeX)
render.yaml             Render Blueprint
.github/workflows/      CI: contract tests, ABI check, API tests and migrations
wsgi.py                 App entry point
```

## Local development

Prerequisites: Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js with pnpm, and MetaMask with Sepolia ETH. Local development uses a SQLite file (`instance/sc6106.db`), so no database server is needed. Production uses Render Postgres.

The commands use Windows paths (`.venv/Scripts/`). On macOS or Linux, use `.venv/bin/`.

1. Install the contract tooling:
   ```bash
   pnpm install
   ```
2. Create the Python environment:
   ```bash
   uv venv --python 3.13 .venv
   uv pip install --python .venv -r requirements-dev.txt
   ```
3. Copy `.env.example` to `.env`. In that file, a name that ends in `!` is required: remove the `!` and add `=<value>`. Set `SECRET_KEY`. To use the verifier page, set `ADMIN_WALLETS` to your wallet address.
4. Create the database tables:
   ```bash
   .venv/Scripts/flask --app wsgi db upgrade
   ```
5. Start the server:
   ```bash
   .venv/Scripts/flask --app wsgi run
   ```

Without `deployments/sepolia.json`, the app runs but shows that the contracts are not deployed.

To drive the pages without MetaMask, use the debug-only test wallet on a local chain. See "UI testing without MetaMask" in [AGENTS.md](AGENTS.md).

## Tests

- **Contracts.** The tests use Remix's `_test.sol` format. Run them in the Remix "Solidity Unit Testing" plugin, or from the command line:
  ```bash
  pnpm run test:contracts
  ```
  The command-line runner prints `dumpStorage` stack traces from Remix's simulator. They do not affect the results.
- **API.** The tests use a temporary SQLite file:
  ```bash
  .venv/Scripts/python -m pytest
  ```
  > **Warning:** The tests drop every table at the start and at the end of the run. Never point `TEST_DATABASE_URL` at a database that holds data.

  To run the tests against Postgres, set `TEST_DATABASE_URL` to an empty Postgres database.

After a contract change, run `pnpm run build:abi` and commit the new files in `app/static/abi`.

GitHub Actions runs both suites on every push to `main` and on every pull request. It also rebuilds the ABIs and fails if they differ from the committed files, and it applies the migrations to an empty database.

## Deployment

See [docs/deployment.md](docs/deployment.md) for the Sepolia deployment (with `scripts/deploy.py` or by hand in Remix) and the Render Blueprint.

## Limitations

- tSGD is a test token. A production system would settle in a regulated stablecoin or through a bank.
- The verifier is one trusted role. A production system would check UENs against the ACRA register.
- Invoice amounts, parties, company names and due dates are public on-chain. The invoice number and the document go on-chain only as hashes. The number hash is not salted, so a guessable number such as `INV0042` can be found by trial. The design is pseudonymous, not private.
- The server accepts a reported transaction as soon as it is mined. If a chain reorganisation drops that transaction, the database keeps it. The scan overlap adds events that a reorganisation moved, but it does not remove events of dropped blocks.
- A company name that is not valid UTF-8 stops the log scan at that block, because web3.py cannot decode the event. Only the verifier can register a name.
- The contract tests cannot move time forward, so they do not cover a successful `markDefault` or a repayment after default. The UI test on a local chain with a zero grace period covers both.
- A free Render Postgres database expires 30 days after creation.
- MetaMask's security scan marks https://sc6106-invoicechain.onrender.com as malicious and warns at each connection and sign-in (observed on 2026-12-10). The same app on a local host shows no warning, and the domain is not on MetaMask's public phishing list. The likely cause is the shared `onrender.com` hosting domain, which many phishing sites use. To continue, acknowledge the warning in MetaMask.

## Documents

- [Deployment guide](docs/deployment.md)
- [Testing report](docs/testing-report/main.tex) and [user manual](docs/user-manual/main.tex) (LaTeX; build with any LaTeX distribution)
- [Presentation script](docs/presentation/script.md) and [demo runbook](docs/presentation/demo-runbook.md)
- Sample invoices: `INV-2026-001.pdf` to `INV-2026-005.pdf` in [docs/demo](docs/demo). `scripts/make_demo_invoice.py` makes more.
