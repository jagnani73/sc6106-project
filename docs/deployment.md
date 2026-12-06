# Deployment guide

This guide deploys the contracts to Sepolia, then deploys the web app to Render. Deploy the contracts with the script (section 1A) or by hand in Remix (section 1B). Both give the same contracts.

The deployer wallet receives these roles: registry admin and verifier, and market admin and pauser. Unless you name another treasury, it also receives the platform fees. Give it Sepolia ETH from a faucet first.

The deployment of 2026-12-06 used 34,412,709 gas in total (see `gasUsed` in `deployments/sepolia.json`). Since the Glamsterdam upgrade (EIP-8037), deployed code costs 1,530 gas per byte of state gas. The registry deployment alone used about 18 million gas. That is valid, because the 2^24 per-transaction cap (EIP-7825) applies only to execution gas. The four transactions cost 0.000093 Sepolia ETH in total, at effective gas prices of 0.0026 to 0.0028 gwei.

`scripts/deploy.py` stops if `deployments/sepolia.json` exists, in both modes below. That file holds the current deployment and is committed. To make a new deployment, move the file away first.

## 1A. Deploy the contracts with the script

`scripts/deploy.py` deploys the three contracts, calls `setMarket`, checks the result on-chain, and writes `deployments/sepolia.json`. It runs only on Sepolia and never prints the key.

> **Warning:** Keep the private key only in your local `.env`. `.env` is git-ignored, and the script stops if git tracks it. Never put the key on Render.

1. Rebuild the artifacts, so the deployed bytecode matches the committed ABIs:
   ```bash
   pnpm run build:abi
   ```
2. In `.env`, set `DEPLOYER_PRIVATE_KEY` to the deployer wallet's key.
3. Run a dry run. It estimates the gas and checks the deployer balance against the worst-case cost:
   ```bash
   .venv/Scripts/python scripts/deploy.py
   ```
4. Deploy:
   ```bash
   .venv/Scripts/python scripts/deploy.py --broadcast
   ```
   The script refuses to send if the max fee is above 50 gwei (change it with `--max-fee-gwei`). The deployer receives the platform fees unless you pass `--treasury`.

   The script signs each step, writes it to `deployments/sepolia.progress.json`, and only then sends it. If the run stops part-way, run the same command again. It waits for the recorded steps, sends a recorded step again only if no node knows it, and never signs a recorded step twice. A resumed step keeps its recorded fee. If fees have risen above it, wait for them to fall. If a step reverts, the script stops and keeps the mined steps: find the cause on Etherscan, then run the same command again to sign that step afresh. The progress file holds signed transactions, is git-ignored, and is deleted when the deployment file is written.
5. Commit `deployments/sepolia.json`, then go to section 3.

## 1B. Deploy the contracts with Remix

Prerequisites: MetaMask on the Sepolia network, with the deployer account selected.

1. Open https://remix.ethereum.org and create a blank workspace.
2. Upload the repository's `contracts/` folder to the workspace root, so the files sit at `contracts/*.sol`.
   The test files import `contracts/...` from the workspace root, so keep this layout.
3. In the "Solidity Compiler" tab, set:
   - Compiler: `0.8.28`
   - Optimization: enabled, 200 runs
   These match `scripts/build-abi.mjs`, so the deployed bytecode matches the committed ABIs.
4. Optional: open the "Solidity Unit Testing" plugin, select `contracts/tests`, and run all tests.
5. In "Deploy & Run Transactions", set the environment to "Injected Provider - MetaMask". Check that MetaMask shows Sepolia.
6. Deploy in this order. Copy each transaction hash.
   1. `TestSGD`, with no arguments.
   2. `InvoiceRegistry`, with no arguments.
   3. `InvoiceMarket`, with these arguments:
      - `registry_`: the InvoiceRegistry address
      - `token_`: the TestSGD address
      - `treasury_`: the wallet that receives platform fees
      - `feeBps_`: `50` (0.5%)
      - `gracePeriod_`: seconds before a late invoice can default, for example `86400` (1 day)

      Each listing keeps the fee and grace period that apply when it is listed.
7. On `InvoiceRegistry`, call `setMarket` with the InvoiceMarket address.
   > **Warning:** `setMarket` works only once. Check the address before you send the transaction. A wrong address means you must redeploy the registry.
8. Optional: verify the three contracts on Etherscan with Remix's contract verification plugin.

## 2. Record a Remix deployment

The script (section 1A) writes the deployment file itself. After a Remix deployment, record it from the four transaction hashes. The command checks the links and roles on-chain and needs no key.

1. Build the artifacts. The command reads the contract ABIs from them:
   ```bash
   pnpm run build:abi
   ```
2. Record the deployment:
   ```bash
   .venv/Scripts/python scripts/deploy.py --record TOKEN_TX REGISTRY_TX MARKET_TX SETMARKET_TX
   ```
   The command stops unless `setMarket` linked the registry to the market. It also compares each contract's creation code with the build artifacts, without solc's trailing metadata. A Remix deployment therefore passes only if it used the same source, compiler 0.8.28 and the optimizer at 200 runs.
3. Commit `deployments/sepolia.json`. The app reads it at start-up.

## 3. Deploy the app to Render

> **Warning:** A free Render Postgres database expires 30 days after creation. Render deletes it 14 days after that. Create the Blueprint close to the demonstration and grading dates.

1. In the Render dashboard, select **New > Blueprint**, and connect the GitHub repository. Render reads `render.yaml`.
2. When Render asks for `ADMIN_WALLETS`, enter the deployer wallet address. Separate more than one address with commas.
3. Deploy. The start command applies the database migrations, then starts gunicorn with 2 workers of 4 threads each.
4. Open the app and sign in with the admin wallet. On the verifier page, check that every deployment check shows "yes".
5. Click "Sync events now" to index the transactions sent before the app existed. One sync scans at most 100,000 blocks. Click again until the message says that the index is up to date.
6. Optional: set the token metadata URL, so wallets can show invoice tokens. The app has no button for this. In Remix, load `InvoiceRegistry` with "At Address" and the deployer account. Call `setBaseURI` with `https://<your-render-host>/api/tokens/`.

A free Render web service stops after 15 minutes without traffic, and the first request after that takes about one minute. Open the app a few minutes before a live demonstration.

## 4. Prepare demo accounts

Each role needs its own MetaMask account with a little Sepolia ETH for gas.

1. With each account, open `/onboard`, sign in, and apply with a company name, UEN and contact email. Tick the financier box only for the account that will fund invoices.
2. With the admin account, open `/admin` and click "Verify on-chain" for each application. The financier flag goes on-chain with the registration. "Make financier" changes it later.
3. With each account, click "Get tSGD" in the header to receive test tokens.
4. Use the sample invoices in `docs/demo/` as invoice documents.
