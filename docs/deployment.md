# Deployment guide

This guide deploys the contracts to Sepolia, then deploys the web app to Render. Deploy the contracts with the script (section 1A) or by hand in Remix (section 1B). Both give the same contracts.

The deployer wallet becomes the registry admin, the verifier and the market admin. Give it Sepolia ETH from a faucet first.

The deployment of 2026-12-06 used 34,412,709 gas in total (see `gasUsed` in `deployments/sepolia.json`). Since the Glamsterdam upgrade (EIP-8037), deployed code costs 1,530 gas per byte of state gas, so the registry deployment alone needs about 18 million gas. That is valid: the 2^24 per-transaction cap (EIP-7825) applies only to execution gas. At the fees of that day, the whole deployment cost less than 0.0003 Sepolia ETH.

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
5. Go to section 2, step 3.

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
6. Deploy in this order. Copy each address.
   1. `TestSGD`, with no arguments.
   2. `InvoiceRegistry`, with no arguments. Note the block number of this transaction on Etherscan.
   3. `InvoiceMarket`, with these arguments:
      - `registry_`: the InvoiceRegistry address
      - `token_`: the TestSGD address
      - `treasury_`: the wallet that receives platform fees
      - `feeBps_`: `50` (0.5%)
      - `gracePeriod_`: seconds before a late invoice can default, for example `86400` (1 day)

      Each listing keeps the fee and grace period that apply when it is listed.
7. On `InvoiceRegistry`, call `setMarket` with the InvoiceMarket address.
   > **Warning:** `setMarket` works only once. Check the address before you send the transaction. A wrong address means you must redeploy the registry.

   You can also do this later from the app's verifier page ("Link market (one time)").
8. Optional: on `InvoiceRegistry`, call `setBaseURI` with `https://<your-render-host>/api/tokens/`, so wallets can show invoice token metadata.
9. Optional: verify the three contracts on Etherscan with Remix's contract verification plugin.

## 2. Record the deployment

The script (section 1A) writes the file itself. After a Remix deployment, record it from the four transaction hashes. This checks the links and roles on-chain and needs no key:

```bash
.venv/Scripts/python scripts/deploy.py --record TOKEN_TX REGISTRY_TX MARKET_TX SETMARKET_TX
```

Commit `deployments/sepolia.json`. The app reads it at start-up.

## 3. Deploy the app to Render

> **Warning:** A free Render Postgres database expires 30 days after creation. Render deletes it 14 days after that. Create the Blueprint close to the demonstration and grading dates.

1. In the Render dashboard, select **New > Blueprint**, and connect the GitHub repository. Render reads `render.yaml`.
2. When Render asks for `ADMIN_WALLETS`, enter the deployer wallet address. Separate more than one address with commas.
3. Deploy. The start command applies the database migrations, then starts gunicorn.
4. Open the app and sign in with the admin wallet. On the verifier page, check that every deployment check shows "yes".
5. Click "Sync events now" to index anything sent from Remix before the app existed.

A free Render web service stops after 15 minutes without traffic, and the first request after that takes about one minute. Open the app a few minutes before a live demonstration.

## 4. Prepare demo accounts

Each role needs its own MetaMask account with a little Sepolia ETH for gas.

1. With each account, open `/onboard`, sign in, and apply with a company name and UEN. Tick the financier box only for the account that will fund invoices.
2. With the admin account, open `/admin` and click "Verify on-chain" for each application. The financier flag goes on-chain with the registration. "Make financier" changes it later.
3. With each account, click "Get tSGD" in the header to receive test tokens.
