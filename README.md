# InvoiceChain: SME invoice financing without double financing

Group project for SC6106 Blockchain Development Fundamentals (Part 1), Nanyang Technological University.

**Team** (equal contribution):

- Yashvardhan Jagnani (G2608248H)
- Maxine Koh (G2604856A)
- Li Yunwei (G2607134L)

InvoiceChain is a decentralised application (DApp) for invoice financing, also called factoring. A small supplier sells a buyer-confirmed invoice to a financier at a discount and gets cash before the due date. At maturity, the buyer pays the full amount to the financier.

The DApp targets one fraud type: double financing. In that fraud, a supplier pledges the same invoice to more than one lender. Each lender sees only its own records, so no single lender can detect it. InvoiceChain keeps one shared registry of live invoices on Ethereum. The registry rejects a second invoice with the same supplier, buyer and invoice number, or a second invoice from the same supplier with the same document.

The registry catches exact duplicates only. A supplier who changes the invoice number and re-saves the document creates a new key. The buyer's on-chain confirmation is therefore the final control: no invoice can be financed until its buyer confirms the debt.

## Status

| Part | State |
| --- | --- |
| Smart contracts | Built. Remix unit tests pass in the command-line runner. |
| Flask API and indexer | Built. The pytest suite passes. A local end-to-end run on a test EVM passed. |
| Web pages | Built. Not yet tried in a browser with MetaMask. |
| Sepolia deployment | Done on 2026-12-06. The app indexes it. See the addresses below. |
| Render deployment | Not done. `render.yaml` is ready. |
| Report, diagrams, slides, video, user manual | Not started. |

## How it works

1. **Verify.** The platform verifier links each company wallet to its Singapore UEN with `registerCompany`. One UEN maps to one wallet. The verifier also decides whether the company is a financier (for example a bank or licensed lender). Only financiers can see listed invoices and fund them.
2. **Register.** The supplier uploads the invoice to the API. The API stores the document and invoice number off-chain and returns their hashes. The supplier then calls `createInvoice`, which mints an ERC-721 invoice token.
3. **Confirm.** The buyer checks the document and calls `confirmInvoice`. Nobody can list an invoice that the buyer has not confirmed.
4. **Finance.** The supplier calls `listInvoice` with an ask price below face value. A verified financier calls `fundInvoice`. The financier pays the ask price in tSGD, the supplier receives it less the platform fee, and the invoice token moves to the financier.
5. **Repay.** At maturity the buyer calls `repayInvoice`. The market sends the face value to the token holder. After the due date and grace period, the holder can call `markDefault`.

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

A rejected or cancelled invoice releases its invoice key and document key, so the supplier can register a corrected invoice. A financed invoice never releases them.

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>Jinja pages + web3.js] -- signs transactions --> M[MetaMask]
    M -- JSON-RPC --> S[(Sepolia<br/>TestSGD, InvoiceRegistry,<br/>InvoiceMarket)]
    U -- REST /api --> F[Flask API<br/>on Render]
    F -- reads receipts and logs --> S
    F -- SQLAlchemy --> D[(Render Postgres<br/>off-chain data + event cache)]
```

- **Chain as the source of truth.** Users sign every state change in MetaMask. The server never holds a key. After each transaction, the browser sends the hash to `POST /api/tx`. The server reads the receipt itself and applies only logs that the deployed contracts emitted. `POST /api/sync` scans logs for transactions sent outside the app, for example from Remix. The scan stops two blocks below the chain head. If an event arrives after a later event of the same invoice or company, the server replays all events of that invoice or company in chain order.
- **Off-chain data.** Invoice numbers, documents and descriptions stay in the database. Only their keccak256 hashes go on-chain. The invoice page recomputes the document hash in the browser and compares it with the registry.
- **Wallet sign-in.** The API uses a Sign-In with Ethereum style message (EIP-4361). The server checks that the signature recovers to the claimed address. A signature costs no gas.

### Smart contracts

| Contract | Purpose |
| --- | --- |
| `TestSGD` | ERC-20 test stablecoin with a faucet (100,000 tSGD per wallet per day). It has no value. |
| `InvoiceRegistry` | Company registry and ERC-721 invoice tokens. Blocks duplicate invoice keys and document keys. Only the market can change financing status or move a token. |
| `InvoiceMarket` | Listing, funding, repayment and default. Charges a platform fee (capped at 5%). Pausing stops new listings and funding, but repayment stays open. |

The contracts use OpenZeppelin Contracts 5.6.1: `ERC20`, `ERC721`, `AccessControl`, `Pausable`, `ReentrancyGuard` and `SafeERC20`.

Sepolia deployment (`deployments/sepolia.json`):

| Contract | Address |
| --- | --- |
| `TestSGD` | [0xdABEC049c5323cBAC5892810d9b2d3eEf022fCB1](https://sepolia.etherscan.io/address/0xdABEC049c5323cBAC5892810d9b2d3eEf022fCB1) |
| `InvoiceRegistry` | [0x29Af793FC8d7ceCf254c6FA15172666e27184168](https://sepolia.etherscan.io/address/0x29Af793FC8d7ceCf254c6FA15172666e27184168) |
| `InvoiceMarket` | [0x1b6EfBd1456a8b8F1e60B3A05C05D03437B0A0F1](https://sepolia.etherscan.io/address/0x1b6EfBd1456a8b8F1e60B3A05C05D03437B0A0F1) |

### Security measures

- Roles: `VERIFIER_ROLE` registers and suspends companies and grants the financier flag, and `PAUSER_ROLE` pauses the market.
- Only active financier companies can call `fundInvoice`. The API shows listed invoices and their documents to financiers only, so a competitor of the supplier or buyer cannot read them.
- The admin links the registry to the market once with `setMarket`. Nobody can change that link later, so no admin can take over financing status or move invoice tokens.
- The registry checks every status transition, even when the market calls it.
- The document key combines the supplier's UEN with the document hash. Another company cannot block a supplier's document by registering the same hash first.
- `fundInvoice` takes a `maxPrice`, so a relist at a higher price cannot overcharge the financier.
- The fee rate and the grace period are fixed when an invoice is listed. A later admin change cannot alter the agreed terms.
- The market blocks self-dealing: the supplier or buyer cannot fund their own invoice. It also blocks listing and funding while the supplier or the buyer is suspended. A suspended buyer can still repay.
- State changes happen before token transfers, and the funding and repayment functions use `nonReentrant`.
- The API checks file signatures on uploads, blocks cross-site writes, sends `nosniff`, and forbids framing by other sites (`X-Frame-Options: SAMEORIGIN`).

### Trust assumptions

- The verifier is trusted to register only real companies, with the correct UEN for each wallet.
- The pauser can stop new listings and funding, but cannot stop repayment or move funds.
- The market contract never holds tokens. Each payment goes directly from the payer to the payee.

## Repository layout

```
contracts/            Solidity sources
contracts/tests/      Remix unit tests (*_test.sol) and test helpers
app/                  Flask app: API (app/api), indexer, chain reader, models
app/templates/        Jinja pages
app/static/           JavaScript, CSS and contract ABIs (app/static/abi, generated)
migrations/           Alembic migrations (Flask-Migrate)
tests/                pytest API tests
scripts/build-abi.mjs Compiles the contracts and writes the ABIs
deployments/          Contract addresses per network
docs/                 Project brief and deployment guide
```

## Local development

Prerequisites: Python 3.13, Node.js with pnpm, and MetaMask with Sepolia ETH. Local development uses a SQLite file (`instance/sc6106.db`), so no database server is needed. Production uses Render Postgres.

1. Install the contract tooling:
   ```bash
   pnpm install
   ```
2. Create the Python environment:
   ```bash
   uv venv --python 3.13 .venv
   uv pip install --python .venv -r requirements-dev.txt
   ```
3. Copy `.env.example` to `.env`. Set `SECRET_KEY` and `ADMIN_WALLETS`.
4. Create the database tables:
   ```bash
   .venv/Scripts/flask --app wsgi db upgrade
   ```
5. Start the server:
   ```bash
   .venv/Scripts/flask --app wsgi run
   ```

Without `deployments/sepolia.json`, the app runs but shows that the contracts are not deployed.

## Tests

- **Contracts.** The tests use Remix's `_test.sol` format. Run them in the Remix "Solidity Unit Testing" plugin, or from the command line:
  ```bash
  pnpm run test:contracts
  ```
  The command-line runner prints `dumpStorage` stack traces from Remix's simulator. They do not affect the results.
- **API.** The tests use a temporary SQLite file. To run them against Postgres instead, set `TEST_DATABASE_URL`.
  ```bash
  .venv/Scripts/python -m pytest
  ```

After a contract change, run `pnpm run build:abi` and commit the new files in `app/static/abi`.

## Deployment

See [docs/deployment.md](docs/deployment.md) for the Sepolia deployment (with `scripts/deploy.py` or by hand in Remix) and the Render Blueprint.

## Limitations

- tSGD is a test token. A production system would settle in a regulated stablecoin or through a bank.
- The verifier is one trusted role. A production system would check UENs against the ACRA register.
- Invoice amounts, parties and due dates are public on-chain. Only the invoice number and document are hidden behind hashes.
- The server accepts a reported transaction as soon as it is mined. If a chain reorganisation drops that transaction, the database keeps it. The log scan avoids this only for the two newest blocks.
- The contract tests cannot move time forward, so they do not cover a successful `markDefault` or a repayment after default.
- A free Render Postgres database expires 30 days after creation.

## Documents

- [Project brief](docs/SC6106%20Group%20Project.md): text copy of [SC6106 Group Project.docx](docs/SC6106%20Group%20Project.docx).
- [Deployment guide](docs/deployment.md)
