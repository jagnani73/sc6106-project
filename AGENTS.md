# Agent notes: SC6106 InvoiceChain

Invoice financing DApp for the SC6106 group project. The brief is in `docs/SC6106 Group Project.md`. The README describes the product, architecture and status.

## Identity and submission rules

- Put every team member on every deliverable (README, report, slides and the app footer), in this order:
  Yashvardhan Jagnani (G2608248H), Maxine Koh (G2604856A), Li Yunwei (G2607134L).
- The team shares credit equally. Commits come from one account.
- Before the final submission, remove course-internal notes. Search for "lecture", "slide", "week", "NTULearn" and "SC6106 Group Project.docx" references that cite course material.

## Stack

- Contracts: Solidity 0.8.28, OpenZeppelin 5.6.1. Tests use the Remix `_test.sol` format. `scripts/deploy.py` deploys to Sepolia; a Remix deployment also works (`docs/deployment.md`).
- Backend: Flask 3, Flask-SQLAlchemy, Flask-Migrate (Alembic), psycopg 3, web3.py 8.
- Frontend: Jinja templates, vanilla JavaScript, web3.js 4.16 and Pico CSS 2 from jsDelivr with SRI hashes.
- Database: SQLite file (`instance/sc6106.db`) for development and tests. Render Postgres in production. Do not add Docker or other infrastructure unless the brief asks for it.
- Hosting: Render Blueprint (`render.yaml`). Network: Sepolia.

## Commands

| Task | Command |
| --- | --- |
| Install contract tooling | `pnpm install` |
| Contract tests (Remix format) | `pnpm run test:contracts` |
| Rebuild ABIs after a contract change | `pnpm run build:abi` |
| Python environment | `uv venv --python 3.13 .venv` then `uv pip install --python .venv -r requirements-dev.txt` |
| API tests | `.venv/Scripts/python -m pytest` |
| New migration | `.venv/Scripts/flask --app wsgi db migrate -m "<message>"` |
| Run the server | `.venv/Scripts/flask --app wsgi run` |
| Index chain events | `.venv/Scripts/flask --app wsgi sync-chain` |
| Deploy to Sepolia (dry run, then real) | `.venv/Scripts/python scripts/deploy.py`, then add `--broadcast` |
| Deploy to a local test chain | `.venv/Scripts/python scripts/deploy_local.py --out <file>` |

Never open, print or grep the value of `DEPLOYER_PRIVATE_KEY` in `.env`. Check only that the line is set. The deploy script refuses any chain other than Sepolia; keep it that way.

Ask the user before you run `flask db upgrade` against a Render database. To check a migration's Postgres SQL without a server, run `flask --app wsgi db upgrade --sql` with a dummy `postgresql+psycopg://` `DATABASE_URL`.

## Tests

This repository needs tests: the brief grades smart contract testing. Write and maintain contract tests and API tests. This overrides the global no-tests default.

- Contract tests live in `contracts/tests/*_test.sol` and use `remix_tests.sol`. They must run in the Remix plugin and in the `remix-tests` CLI.
- Remix runs every public function without parameters in a test contract as a test. Keep helpers and state `internal` or `private`.
- Remix sends every call from the test contract. Use `Actor` contracts to give each role its own `msg.sender`.
- Check custom errors by selector: `Assert.equal(_sel(data), bytes32(Contract.Error.selector), ...)`.
- API tests use a FakeChain (`tests/conftest.py`) and a temporary SQLite file (`TEST_DATABASE_URL` overrides it). Signatures in auth tests are real.

## UI testing without MetaMask

`app/static/js/dev-wallet.js` stands in for MetaMask so a person or an agent can drive every page in a browser. It forwards JSON-RPC to a local chain whose accounts are unlocked (ganache) and shows an account switcher in the bottom-left corner. The server includes it only when `FLASK_DEBUG=1`, `DEV_WALLET_RPC` is set and `CHAIN_ID` is a local chain (1337 or 31337). The script also refuses a node whose chain id is not local. When it loads, it replaces MetaMask on every page.

1. Start a local chain: `npx ganache@7.9.2 --chain.chainId 1337 --server.port 8546 --wallet.deterministic`.
2. Run `pnpm run build:abi`, then `.venv/Scripts/python scripts/deploy_local.py --out <file>`. The script deploys from account #0 with a zero grace period and writes the deployment file (`chainId`, `startBlock`, `contracts`).
3. Run the server with `FLASK_DEBUG=1`, `DEV_WALLET_RPC=http://127.0.0.1:8546`, `RPC_URL=http://127.0.0.1:8546`, `CHAIN_ID=1337`, `EXPLORER_URL=`, `DEPLOYMENT_FILE=<that file>`, `ADMIN_WALLETS=<account #0>` and a separate `DATABASE_URL`.
4. To act as another account, pick it in the switcher, click "Sign out", then sign in again.

Ganache mines a block only when it receives a transaction. A transaction sent outside the app appears after two more blocks (`SYNC_CONFIRMATIONS`). To test a default, move chain time with `evm_increaseTime` and `evm_mine`.

Ganache has no `personal_sign`; the test wallet maps it to `eth_sign`, which signs the same prefixed message.

## Conventions

- Contracts import OpenZeppelin as `@openzeppelin/contracts@5.6.1/...`. Remix resolves this through unpkg. `scripts/build-abi.mjs` maps it to `node_modules` and stops if the installed version differs. To upgrade, change the import paths, `OZ_VERSION` and the pin in `package.json` together.
- Test files import contracts from the workspace root (`contracts/...`). Relative imports break the `remix-tests` CLI on Windows: it passes backslash paths, and solc then resolves `../X.sol` to `X.sol`.
- After a contract change, run `pnpm run build:abi` and commit `app/static/abi/*.json`. Render does not run Node.
- The server never signs transactions. The chain is the source of truth. `app/indexer.py` applies each event once, keyed by `(tx_hash, log_index)`. To react to a new event, add a handler to `HANDLERS`.
- Handlers assume chain order. When an invoice or company event arrives after a later event of the same token or wallet, the indexer replays all of that subject's events in chain order (`_rebuild`). Keep handlers idempotent and limited to their own row, so a replay is safe.
- Off-chain rows never override the chain: the on-chain company name wins, UEN uniqueness applies only to verified and suspended companies, and a draft links to a token only when every on-chain term matches.
- The log scan stops `SYNC_CONFIRMATIONS` (2) blocks below the head. The API tests set it to 0.
- `InvoiceRegistry.setMarket` works once. There is no `MARKET_ROLE`. A test that needs a second market must deploy a new registry.
- Only `POST /api/tx` and `POST /api/sync` write chain data. Both read logs from the node, never from the client.
- Escape every dynamic string in page scripts with `App.escape` before you put it in `innerHTML`.
- Amounts: tSGD has 18 decimals. Use `ExactDecimal` (`app/types.py`): `NUMERIC(38, 18)` on Postgres, text on SQLite, which would otherwise store a float. The API returns exact decimal strings.
- Datetimes: use `UTCDateTime` (`app/types.py`), which returns timezone-aware UTC on both databases. SQLite drops time zones without it, and naive and aware datetimes never compare equal.
- New migrations import `app.types` through `migrations/script.py.mako`. Keep that import.
- Dates: invoices fall due at 23:59:59 Singapore time (UTC+8) on the due date.

## Gotchas

- `remix-tests` prints `dumpStorage ... existing account` stack traces. They come from the Remix simulator and do not mean a test failed.
- The Remix simulator RPC server (`ethsim`) is not spec-compliant: every log has `logIndex` 0x1, and `eth_getLogs` needs exactly one lowercase address and a `topics` array. Do not change app code for it. Real Sepolia nodes follow the spec.
- Free Render web services cannot use `preDeployCommand`, so `render.yaml` runs migrations in the start command.
- Sepolia runs Glamsterdam (EIP-8037): deployed code costs 1,530 gas per byte of state gas, so deployments use far more gas than the Remix simulator reports. Total tx gas may exceed 2^24; only execution gas is capped. Estimate gas against Sepolia, not the simulator.
- The public RPC balances requests across nodes that can lag one another. Read state right after a transaction at the receipt's block (`block_identifier`) with retries, never at "latest".
- A free Render Postgres database expires 30 days after creation.
- On Windows, an inline `python -c` or heredoc that writes non-ASCII bytes can fail mid-write and leave the target file empty. Use the editor tools for file edits.

## Documentation to keep in step

After a change to architecture, data flow or the API, update `README.md` (status table, architecture, contracts) and `docs/deployment.md`. Keep `.env.example` in step with `app/config.py`.
