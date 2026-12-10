// Shared helpers for every page: API calls, wallet connection, wallet sign-in, contract calls,
// readable revert messages and formatting. Pages call App.start(onReady).
/* global Web3 */
const App = (() => {
  const state = {
    config: null, me: null, web3: null, account: null, contracts: {}, abis: {}, errorSelectors: {},
    signingIn: false, switching: false, busy: 0, reloadPending: false, lastRow: null, refresh: null, paying: false,
    lastMinedAt: 0, lastMinedBlock: 0, activeButton: null,
  };
  // Invoices fall due at 23:59:59 Singapore time, so every date and time shows in that zone.
  const TIME_ZONE = 'Asia/Singapore';
  const NO_WALLET = 'MetaMask is not installed. Install it from metamask.io, then reload this page.';
  // InvoiceRegistry.Status, in enum order.
  const STATUSES = ['none', 'pending', 'confirmed', 'rejected', 'cancelled', 'listed', 'funded', 'repaid', 'defaulted'];
  const CENT = 10n ** 16n; // 0.01 tSGD in wei

  // The same wording as the API's duplicate refusal (409) in app/api/invoices.py. The registry keeps a key until
  // the invoice is rejected or cancelled, so the existing invoice may already be repaid or defaulted.
  // `tokenId`: the existing invoice, or null when the revert data does not name it.
  function duplicateMessage(name, tokenId) {
    const which = tokenId === null ? 'another invoice' : `invoice #${tokenId}`;
    return name === 'DuplicateInvoice'
      ? `This invoice number already backs ${which} for this buyer. It cannot be financed twice.`
      : `This document already backs ${which}. It cannot be financed twice.`;
  }

  const FRIENDLY_ERRORS = {
    DuplicateInvoice: duplicateMessage('DuplicateInvoice', null),
    DuplicateDocument: duplicateMessage('DuplicateDocument', null),
    NotActiveCompany: 'Your wallet is not a verified, active company. Contact the verifier.',
    NotFinancier: 'Your company does not have the financier role. Ask the verifier for it.',
    InvalidStatus: 'The invoice is not in the right state for this action. Refresh the page.',
    InvoiceNotFound: 'No invoice exists with this token id.',
    NotBuyer: 'Only the buyer named on the invoice can do this.',
    NotSupplier: 'Only the supplier of this invoice can do this.',
    NotHolder: 'Only the current holder of the invoice token can do this.',
    SelfDealing: 'The supplier or the buyer cannot finance their own invoice.',
    InvalidPrice: 'The ask price must be above 0 and below the face value.',
    PriceAboveMax: 'The ask price changed. Refresh the page and try again.',
    InvoiceMatured: 'The invoice is past its due date.',
    NotOverdue: 'The due date and the grace period have not passed yet.',
    FaucetCooldown: 'This wallet used the faucet in the last 24 hours.',
    EnforcedPause: 'The market is paused by the operator.',
    AccessControlUnauthorizedAccount: 'Your wallet does not have the role for this action.',
    ERC20InsufficientBalance: 'Not enough tSGD in this wallet. Use "Get tSGD" first.',
    ERC20InsufficientAllowance: 'The tSGD approval is too low. Approve the amount again.',
    TransfersRestricted: 'Invoice tokens move only through the market contract.',
    InvalidInput: 'One of the values is not valid.',
    AlreadyRegistered: 'This wallet or UEN is already registered.',
  };

  // ---------------------------------------------------------------- API

  async function api(path, { method = 'GET', body, form } = {}) {
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (form) {
      opts.body = form;
    } else if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const res = await fetch('/api' + path, opts);
    const isJson = (res.headers.get('content-type') || '').includes('json');
    const data = isJson ? await res.json() : null;
    if (!res.ok) {
      const err = new Error((data && data.error) || `Request failed (${res.status})`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  // ---------------------------------------------------------------- setup

  // Builds the contract objects without any wallet request. Reads go through the wallet's node, so pages
  // get them from readContracts(), which first checks the network.
  async function loadConfig() {
    state.config = await api('/config');
    state.web3 = new Web3(provider());
    if (!state.config.configured) return;
    const names = ['TestSGD', 'InvoiceRegistry', 'InvoiceMarket'];
    const abis = await Promise.all(names.map((n) => fetch(`${state.config.abiBase}${n}.json`).then((r) => r.json())));
    names.forEach((n, i) => { state.abis[n] = abis[i]; });
    const coder = state.web3.eth.abi;
    for (const abi of abis) {
      for (const item of abi) {
        if (item.type !== 'error') continue;
        state.errorSelectors[coder.encodeFunctionSignature(errorSignature(item)).toLowerCase()] = item.name;
      }
    }
    const c = state.config.contracts;
    state.contracts.token = new state.web3.eth.Contract(state.abis.TestSGD, c.TestSGD);
    state.contracts.registry = new state.web3.eth.Contract(state.abis.InvoiceRegistry, c.InvoiceRegistry);
    // The market calls the registry and the token, so their custom errors (InvalidStatus,
    // ERC20InsufficientAllowance) revert through it. With them in its ABI, web3 decodes them instead of logging
    // "No matching error abi found".
    state.contracts.market = new state.web3.eth.Contract(
      withErrors(state.abis.InvoiceMarket, state.abis.InvoiceRegistry, state.abis.TestSGD), c.InvoiceMarket,
    );
  }

  function errorSignature(item) {
    return `${item.name}(${item.inputs.map((i) => i.type).join(',')})`;
  }

  // `abi` plus the error entries of `others` that it does not have yet, matched by signature.
  function withErrors(abi, ...others) {
    const known = new Set(abi.filter((item) => item.type === 'error').map(errorSignature));
    const extra = [];
    for (const item of others.flat()) {
      if (item.type !== 'error' || known.has(errorSignature(item))) continue;
      known.add(errorSignature(item));
      extra.push(item);
    }
    return [...abi, ...extra];
  }

  async function loadMe() {
    try {
      state.me = await api('/me');
    } catch (err) {
      if (err.status !== 401) throw err;
      state.me = null;
    }
  }

  // The wallet: MetaMask, or the development test wallet (dev-wallet.js), which the server loads only in debug
  // mode with DEV_WALLET_RPC set and a local CHAIN_ID.
  function provider() {
    return window.devWallet || window.ethereum;
  }

  function hasWallet() {
    return Boolean(provider());
  }

  // ---------------------------------------------------------------- wallet

  function wrongAccountMessage(signedIn) {
    return `Your wallet is on a different account from the one you signed in with (${short(signedIn)}). `
      + 'Switch back to that account, or sign out and sign in again.';
  }

  async function onRightChain() {
    return BigInt(await provider().request({ method: 'eth_chainId' })) === BigInt(state.config.chainId);
  }

  // Asks the wallet for its accounts and switches it to the app's network. A wallet window may open, so call
  // it only from a user action. `preferred`: the account to act as (used at sign-in). Once signed in, the app
  // acts only as the signed-in wallet: if the wallet no longer offers that account, it refuses, so nothing is
  // ever sent from another account.
  async function connect(preferred) {
    if (!hasWallet()) throw new Error(NO_WALLET);
    const accounts = (await provider().request({ method: 'eth_requestAccounts' })).map((a) => a.toLowerCase());
    const signedIn = state.me && state.me.wallet;
    if (signedIn && !accounts.includes(signedIn)) {
      state.account = null;
      throw new Error(wrongAccountMessage(signedIn));
    }
    state.account = signedIn || (preferred && accounts.includes(preferred) ? preferred : accounts[0]);
    await ensureChain();
    return state.account;
  }

  async function requestSwitch() {
    try {
      await provider().request({ method: 'wallet_switchEthereumChain', params: [{ chainId: state.config.chainIdHex }] });
    } catch (err) {
      throw new Error(`Switch your wallet to ${state.config.networkName} (chain id ${state.config.chainId}).`);
    }
  }

  async function ensureChain() {
    if (await onRightChain()) return;
    state.switching = true; // the chainChanged handler must not reload the page for a switch the app asked for
    try {
      await requestSwitch();
    } catch (err) {
      state.switching = false;
      throw err;
    }
  }

  // For contract actions, from a user action. Needs the contracts, the wallet on the signed-in account and the
  // right network, and a session that still belongs to that wallet: another tab may have signed in as another.
  async function wallet() {
    if (!state.config.configured) throw new Error('The contracts are not deployed yet.');
    if (!state.me) throw new Error('Connect your wallet and sign in first.');
    const account = await connect();
    await checkSession();
    return account;
  }

  async function checkSession() {
    let me;
    try {
      me = await api('/me');
    } catch (err) {
      if (err.status === 401) throw new Error('Your sign-in has expired. Reload the page and sign in again.');
      throw err;
    }
    if (me.wallet !== state.me.wallet) {
      throw new Error(`This browser is now signed in as ${short(me.wallet)}, probably from another tab. `
        + 'Reload the page before you continue.');
    }
  }

  // The contracts for page reads, or null when they cannot be read without a wallet window: no wallet, no
  // deployment, or a wallet on another network (its node would answer for the wrong chain).
  async function readContracts() {
    if (!state.config.configured || !hasWallet()) return null;
    try {
      return (await onRightChain()) ? state.contracts : null;
    } catch (err) {
      return null;
    }
  }

  let clock = null; // a promise of { block, readAt }: the latest block's timestamp and when it was read

  async function readClock() {
    if (!(await readContracts())) return null;
    try {
      return { block: Number((await state.web3.eth.getBlock('latest')).timestamp), readAt: Date.now() };
    } catch (err) {
      return null;
    }
  }

  // Seconds on the chain's clock, which the contracts use for due dates and defaults: the latest block's
  // timestamp plus the time since it was read. Read once per page load and again after each transaction. A local
  // test chain can run ahead of the browser clock (evm_increaseTime). Falls back to the browser clock when the
  // chain cannot be read.
  async function chainNow() {
    clock = clock || readClock();
    const read = await clock;
    return read ? read.block + (Date.now() - read.readAt) / 1000 : Date.now() / 1000;
  }

  let pausedRead = null;

  // Whether the market is paused, read once per page load. Null when the chain cannot be read.
  function marketPaused() {
    pausedRead = pausedRead || (async () => {
      const contracts = await readContracts();
      if (!contracts) return null;
      try {
        return Boolean(await contracts.market.methods.paused().call());
      } catch (err) {
        return null;
      }
    })();
    return pausedRead;
  }

  // Opens MetaMask's account picker. Without it, MetaMask only returns the account already connected to this
  // site, so a user could never sign in as a different account. The site connects exactly one account: with
  // several, MetaMask could switch the account under a signed-in session. MetaMask's picker allows several,
  // so the site disconnects them and asks again. Returns the chosen address, or null for a wallet without
  // the picker (connect() then falls back to eth_requestAccounts).
  async function pickAccount() {
    for (let attempt = 0; attempt < 3; attempt += 1) {
      let permissions;
      try {
        permissions = await provider().request({ method: 'wallet_requestPermissions', params: [{ eth_accounts: {} }] });
      } catch (err) {
        if (err && err.code === -32601) return null;
        throw err;
      }
      // Older MetaMask lists the chosen accounts in a restrictReturnedAccounts caveat. Newer MetaMask can return
      // the permission with no caveat, so ask the wallet which accounts this site can now see.
      let accounts = (permissions || [])
        .filter((p) => p.parentCapability === 'eth_accounts')
        .flatMap((p) => p.caveats || [])
        .filter((c) => c.type === 'restrictReturnedAccounts')
        .flatMap((c) => c.value || []);
      if (!accounts.length) accounts = await provider().request({ method: 'eth_accounts' });
      accounts = [...new Set(accounts.map((a) => a.toLowerCase()))];
      if (accounts.length <= 1) return accounts.length ? accounts[0] : null;
      await disconnectAccounts();
      toast(`You selected ${accounts.length} accounts. Select only the one account you want to sign in with.`, 'warn');
    }
    throw new Error('Select exactly one account in MetaMask, then sign in again.');
  }

  // Removes this site's account connection in the wallet. A wallet without the method keeps it; the session
  // still uses one account.
  async function disconnectAccounts() {
    try {
      await provider().request({ method: 'wallet_revokePermissions', params: [{ eth_accounts: {} }] });
    } catch (err) {
      // nothing to do
    }
  }

  // Needs a wallet but not the contracts, so companies can sign in and apply before the deployment.
  async function signIn() {
    if (!hasWallet()) throw new Error(NO_WALLET);
    // The account picker and the network switch make MetaMask emit accountsChanged and chainChanged. The
    // handlers in watchWallet() must not reload the page in the middle of sign-in.
    state.signingIn = true;
    try {
      const account = await connect(await pickAccount());
      const { message } = await api('/auth/nonce', { method: 'POST', body: { address: account } });
      const signature = await provider().request({
        method: 'personal_sign',
        params: [state.web3.utils.utf8ToHex(message), account],
      });
      state.me = await api('/auth/verify', { method: 'POST', body: { signature } });
      return state.me;
    } finally {
      state.signingIn = false;
    }
  }

  async function signOut() {
    if (state.busy) {
      toast('Wait until the current action finishes, then sign out.', 'error');
      return;
    }
    await api('/auth/logout', { method: 'POST', body: {} });
    state.me = null;
    // Disconnect the wallet too, so the next sign-in starts from the account picker with nothing selected.
    if (hasWallet()) await disconnectAccounts();
    window.location.reload();
  }

  // Holds back page reloads while fn runs, so a reload never cuts off a transaction or its report to the server.
  async function holdReloads(fn) {
    state.busy += 1;
    try {
      return await fn();
    } finally {
      state.busy -= 1;
      if (!state.busy && state.reloadPending) window.location.reload();
    }
  }

  function reloadWhenIdle(reason) {
    if (!state.busy) {
      window.location.reload();
      return;
    }
    if (!state.reloadPending) toast(`${reason} The page reloads when the current action finishes.`);
    state.reloadPending = true;
  }

  function watchWallet() {
    if (!hasWallet() || !provider().on) return;
    // MetaMask sends an empty list when it locks itself: ignore it. On a real account change, update the warning
    // in place. A reload would throw away a half-filled form.
    provider().on('accountsChanged', (accounts) => {
      if (state.signingIn || !accounts || !accounts.length) return;
      checkWallet();
    });
    provider().on('chainChanged', (chainId) => {
      if (state.signingIn) return;
      if (state.switching && BigInt(chainId) === BigInt(state.config.chainId)) {
        state.switching = false; // the switch this app asked for: the action carries on
        clock = null; // reads made on the other network are not valid here
        pausedRead = null;
        checkWallet();
        return;
      }
      reloadWhenIdle('The wallet changed network.');
    });
  }

  let walletCheck = 0; // counts checkWallet() calls

  // Header check of the wallet's network and account. It uses only requests that never open a wallet window
  // (eth_chainId, eth_accounts), so a locked wallet or an ignored pop-up cannot hold up the page. Start-up and
  // wallet events can run it at the same time, so only the latest call writes the banner: a slow earlier
  // call must not replace a newer result.
  async function checkWallet() {
    if (!state.me || !hasWallet()) return;
    walletCheck += 1;
    const call = walletCheck;
    try {
      const [rightChain, accounts] = await Promise.all([
        onRightChain(),
        provider().request({ method: 'eth_accounts' }),
      ]);
      if (call !== walletCheck) return;
      const notes = [];
      if (!rightChain) {
        notes.push(`Your wallet is on another network. <button type="button" id="switch-chain" class="secondary outline">`
          + `Switch to ${escape(state.config.networkName)}</button>`);
      }
      // An empty list means a locked or disconnected wallet. The next transaction button asks to unlock it.
      const list = accounts.map((a) => a.toLowerCase());
      if (list.length && !list.includes(state.me.wallet)) notes.push(escape(wrongAccountMessage(state.me.wallet)));
      walletBanner(notes.join(' '));
      const switchBtn = document.getElementById('switch-chain');
      // After this switch the chainChanged handler reloads the page, so on-chain figures load from the right chain.
      if (switchBtn) switchBtn.onclick = () => action(switchBtn, requestSwitch);
      await refreshBalance();
    } catch (err) {
      if (call === walletCheck) walletBanner(escape(explain(err)));
    }
  }

  // ---------------------------------------------------------------- transactions

  // The custom error of a revert: its name, raw data and, when web3 decoded them, its arguments.
  function revertInfo(err, depth = 0) {
    if (!err || depth > 6) return null;
    const data = typeof err.data === 'string' ? err.data : (err.data && typeof err.data.data === 'string' ? err.data.data : null);
    const fromData = data && data.length >= 10 ? state.errorSelectors[data.slice(0, 10).toLowerCase()] : null;
    const name = err.errorName || err.customErrorName || fromData;
    if (name) return { name, data, args: err.errorArgs };
    return revertInfo(err.cause || err.innerError || err.error, depth + 1);
  }

  // The first argument of a custom error, as web3 decoded it or as the first 32-byte word of the raw data.
  function firstArg(info, name) {
    const arg = info.args && (info.args[name] ?? info.args[0]);
    if (arg !== undefined && arg !== null) return arg;
    return info.data && info.data.length >= 74 ? `0x${info.data.slice(10, 74)}` : null;
  }

  // `messages`: friendlier texts for errors whose cause depends on the call, by error name.
  function explain(err, messages = {}) {
    const message = (err && err.message) || String(err);
    if ((err && err.code === 4001) || /user (denied|rejected)/i.test(message)) return 'You rejected the request in your wallet.';
    const info = revertInfo(err);
    if (info) {
      // NotActiveCompany names the company that failed the check. It is often the other party, not this wallet.
      const arg = info.name === 'NotActiveCompany' ? firstArg(info, 'account') : null;
      const account = arg ? `0x${String(arg).slice(-40)}`.toLowerCase() : null;
      const self = state.account || (state.me && state.me.wallet);
      if (account && self && account !== self) {
        return `The company with wallet ${short(account)} on this invoice is suspended or not verified. `
          + 'This action is blocked until the verifier restores that company.';
      }
      if (info.name === 'InvalidStatus') {
        const current = firstArg(info, 'current');
        const status = current === null ? null : STATUSES[Number(BigInt(current))];
        if (status) {
          return `This invoice is already ${status} on-chain, so this action no longer applies. The list reloads now. `
            + 'The change shows once the server has indexed it.';
        }
      }
      if (!messages[info.name] && (info.name === 'DuplicateInvoice' || info.name === 'DuplicateDocument')) {
        const existing = firstArg(info, 'existingTokenId');
        return duplicateMessage(info.name, existing === null ? null : BigInt(existing).toString());
      }
      return messages[info.name] || FRIENDLY_ERRORS[info.name] || `The contract rejected the call (${info.name}).`;
    }
    if ((err && err.name === 'TransactionRevertedWithoutReasonError') || /reverted by the EVM/i.test(message)) {
      return 'The transaction reverted on-chain. Refresh the page and try again.';
    }
    if (/validator found/i.test(message)) return 'One of the values is not valid. Check the form and try again.';
    // Never dump a receipt or a long library message into a toast.
    return message.length > 200 ? `${message.slice(0, 200)}…` : message;
  }

  // A simulation failure as a readable error. InvalidStatus means the chain is ahead of this page, for example
  // after a change made outside the app: ask the server to index new events, and mark the error so that
  // action() reloads the page's list (see onRefresh).
  async function simulationError(err, messages) {
    const failure = new Error(explain(err, messages));
    const info = revertInfo(err);
    if (info && info.name === 'InvalidStatus') {
      failure.stale = true;
      await api('/sync', { method: 'POST', body: {} }).catch(() => {});
    }
    return failure;
  }

  // Simulates the call first so a revert shows a clear reason before the wallet opens. Sets the gas limit
  // itself (estimate + 20%), because a wallet or node that does not estimate falls back to a small default.
  // `messages`: see explain(). `promptText`: replaces the message that shows while the wallet asks for
  // confirmation. It shows only once the simulation passes.
  // Simulates a transaction and estimates its gas. The wallet's RPC balances requests across nodes that can lag
  // one another, so right after this page's last transaction a simulation may run on a node that has not seen
  // it yet (for example, a funding right after its approval would see no allowance). When a simulation fails in
  // that window, the call runs again at the block of that last transaction: a revert there is a real failure
  // and shows at once; an unknown block or a pass there means the first node lagged, so it is retried.
  async function simulate(method, from) {
    const deadline = state.lastMinedAt + 45000;
    let waiting = null;
    try {
      for (let retries = 0; ; retries += 1) {
        try {
          await method.call({ from });
          return (BigInt(await method.estimateGas({ from })) * 12n) / 10n;
        } catch (err) {
          if (Date.now() > deadline || retries >= 6 || await failsAtLastBlock(method, from)) throw err;
          if (!waiting) waiting = toast('Waiting for the network to include your last transaction...', '', null, 0);
          await new Promise((r) => setTimeout(r, 2500));
        }
      }
    } finally {
      if (waiting) waiting.remove();
    }
  }

  // True when the call reverts on a state that includes this page's last transaction.
  async function failsAtLastBlock(method, from) {
    try {
      await method.call({ from }, state.lastMinedBlock);
      return false; // it passes there: the node that failed it had not seen that block
    } catch (err) {
      return Boolean(revertInfo(err)) || /revert/i.test(String(err && err.message));
    }
  }

  async function send(label, method, messages = {}, promptText = null) {
    return holdReloads(async () => {
      const from = await wallet(); // re-checked on every send: refuses if the wallet or the session changed
      let gas;
      try {
        gas = await simulate(method, from);
      } catch (err) {
        throw await simulationError(err, messages);
      }
      const prompt = toast(promptText || `${label}: confirm in your wallet.`, '', null, 0);
      let receipt;
      try {
        receipt = await method.send({ from, gas: gas.toString() });
      } catch (err) {
        throw new Error(explain(err));
      } finally {
        prompt.remove();
      }
      await afterMined(label, [receipt]);
      return receipt;
    });
  }

  // After a mined transaction (or batch): reset the chain clock, remember the block for simulate(), report each
  // transaction to the server, and show the result. The success message stays up while the server indexes.
  async function afterMined(label, receipts) {
    const last = receipts[receipts.length - 1];
    clock = null; // the next chainNow() reads the new block
    state.lastMinedAt = Date.now();
    state.lastMinedBlock = Number(last.blockNumber);
    const done = toast(`${label}: confirmed in block ${Number(last.blockNumber)}.`, 'ok', last.transactionHash, 0);
    for (const hash of new Set(receipts.map((r) => r.transactionHash))) await reportTx(hash);
    dismissLater(done, 6000);
  }

  // ---------------------------------------------------------------- one-confirmation payments (EIP-5792)

  // True when the wallet can run several calls as one atomic transaction on this chain: MetaMask with a smart
  // account (EIP-7702), or one it may upgrade. Any error means no.
  async function canBatch(from) {
    try {
      const caps = await provider().request({ method: 'wallet_getCapabilities', params: [from, [state.config.chainIdHex]] });
      const chain = caps && (caps[state.config.chainIdHex] || caps[String(state.config.chainIdHex).toLowerCase()]);
      const status = chain && chain.atomic && chain.atomic.status;
      return status === 'supported' || status === 'ready';
    } catch (err) {
      return false;
    }
  }

  // Sends the approval and the payment as one atomic batch with wallet_sendCalls, then waits for it to be mined.
  // Returns the receipts, or null when the wallet will not batch (for example the user declined the smart-account
  // upgrade), so the caller can fall back to two transactions. A rejection by the user, or a reverted batch, throws.
  async function sendBatch(label, calls, from) {
    const prompt = toast(`${label}: confirm once in your wallet. It approves the tSGD and pays in one transaction.`, '', null, 0);
    try {
      let id;
      try {
        const result = await provider().request({
          method: 'wallet_sendCalls',
          params: [{ version: '2.0.0', chainId: state.config.chainIdHex, from, atomicRequired: true, calls }],
        });
        id = typeof result === 'string' ? result : (result && (result.id || result.batchId));
      } catch (err) {
        if (err && err.code === 4001) throw new Error(explain(err)); // the user rejected the request
        return null; // the wallet cannot batch here, or the user declined the upgrade
      }
      for (let i = 0; i < 240; i += 1) { // up to about 12 minutes, like a normal transaction wait
        let status;
        try {
          status = await provider().request({ method: 'wallet_getCallsStatus', params: [id] });
        } catch (err) {
          status = null; // the wallet may not know the batch for a moment
        }
        const code = status ? status.status : null;
        // EIP-5792 2.0 uses numbers (1xx pending, 200 confirmed, 4xx-6xx failed); older wallets use strings.
        const confirmed = code === 200 || code === 'CONFIRMED';
        const failed = (typeof code === 'number' && code >= 400) || code === 'FAILED';
        const receipts = (status && status.receipts) || [];
        if (confirmed && receipts.length) {
          if (receipts.some((r) => r.status === '0x0' || r.status === 0 || r.status === false)) {
            throw new Error(`${label} reverted on-chain. Nothing was paid; only the gas was spent.`);
          }
          return receipts;
        }
        if (failed) {
          throw new Error(`${label} did not complete (wallet status ${code}). Check the wallet activity, then reload the page.`);
        }
        await new Promise((r) => setTimeout(r, 3000));
      }
      throw new Error(`${label} is still pending in the wallet. Reload the page in a minute to see the result.`);
    } finally {
      prompt.remove();
    }
  }

  // Asks the server to index a mined transaction now. Never throws: the transaction is already on-chain, so a
  // server problem must not look like a failed transaction. Retries while the server's node lags (202), the
  // server fails (5xx), the rate limit applies (429) or the request does not get through. Gives up at once on
  // other errors, such as 401 after the session ends.
  async function reportTx(txHash) {
    let reason = '';
    for (let i = 0; i < 6; i += 1) {
      try {
        const result = await api('/tx', { method: 'POST', body: { txHash } });
        if (result && result.failed > 0) {
          toast('The server could not apply part of this transaction. It retries at each sync; the verifier '
            + 'sees the count on the admin page.', 'warn');
        }
        if (!(result && result.pending)) return result;
      } catch (err) {
        // No status: the request did not get through. 429: rate limited, so the next attempt may pass.
        const retryable = err.status === undefined || err.status >= 500 || err.status === 429;
        if (!retryable) {
          if (err.status === 401) reason = ' Your sign-in has expired: sign in again to see it.';
          break;
        }
      }
      if (i < 5) await new Promise((r) => setTimeout(r, 2500));
    }
    toast('The transaction is on-chain, but the server has not indexed it yet. It appears after the next sync: '
      + `refresh the page in a minute.${reason}`, 'warn');
    return null;
  }

  // A payment that needs a tSGD approval first (funding, repaying). Checks the balance and simulates the payment
  // before the approval, so a payment that would fail (paused market, past due, suspended party) stops before
  // the wallet asks for an approval that costs gas. Only the missing approval may fail the simulation. Then
  // `review` (a plain-text summary of the payment) must be confirmed. Returns null if the user goes back.
  // One payment at a time: an approval sets the allowance, it does not add to it. With two payments open, the
  // second approval would replace the first before the first payment runs, and that payment would revert.
  async function sendPayment(label, method, amountWei, review) {
    if (state.paying) throw new Error('Another payment is still in progress. Wait until it finishes, then try again.');
    state.paying = true;
    try {
      return await holdReloads(async () => {
        const from = await wallet();
        const { token, market } = state.contracts;
        const amount = BigInt(amountWei);
        if (BigInt(await token.methods.balanceOf(from).call()) < amount) throw new Error(FRIENDLY_ERRORS.ERC20InsufficientBalance);
        try {
          await method.call({ from });
        } catch (err) {
          const info = revertInfo(err);
          if (!info || info.name !== 'ERC20InsufficientAllowance') throw await simulationError(err);
        }
        // ERC-20 needs an approval before the payment when the allowance is short. A wallet that batches
        // (EIP-5792) runs both in one transaction with one confirmation; otherwise the wallet asks twice. Say
        // which in the review, and show the step on the button and in the wallet prompt.
        const allowance = BigInt(await token.methods.allowance(from, market.options.address).call());
        const twoSteps = allowance < amount;
        const batch = twoSteps && await canBatch(from);
        const steps = !twoSteps ? ''
          : batch
            ? ` Your wallet asks once: it approves ${exactMoney(amount)} for the market and runs "${label}" in one transaction.`
            : ` Your wallet asks twice: step 1 approves ${exactMoney(amount)} for the market, step 2 is "${label}".`;
        if (!(await confirmAction(review + steps, label))) return null;
        if (!twoSteps) return send(label, method);
        const approve = token.methods.approve(market.options.address, amount.toString());
        if (batch) {
          const restoreBatch = buttonText('Confirm in your wallet...');
          try {
            const receipts = await sendBatch(label, [
              { to: token.options.address, data: approve.encodeABI(), value: '0x0' },
              { to: market.options.address, data: method.encodeABI(), value: '0x0' },
            ], from);
            if (receipts) {
              await afterMined(label, receipts);
              return receipts[receipts.length - 1];
            }
            toast('Your wallet did not run the payment as one transaction, so it asks twice instead.', 'warn');
          } finally {
            restoreBatch();
          }
        }
        const restore = buttonText(`Step 1 of 2: approve...`);
        try {
          await send('Step 1 of 2: approve tSGD', approve, {},
            'Step 1 of 2: approve the tSGD amount in your wallet.');
          buttonText(`Step 2 of 2: ${label.toLowerCase()}...`);
          return await send(`Step 2 of 2: ${label}`, method, {}, `Step 2 of 2: confirm "${label}" in your wallet.`);
        } finally {
          restore();
        }
      });
    } finally {
      state.paying = false;
    }
  }

  // Shows progress on the button of the running action. Returns a function that restores the old text.
  function buttonText(text) {
    const button = state.activeButton;
    if (!button) return () => {};
    if (!('stepOriginal' in button.dataset)) button.dataset.stepOriginal = button.textContent;
    button.textContent = text;
    return () => {
      if ('stepOriginal' in button.dataset) button.textContent = button.dataset.stepOriginal;
      delete button.dataset.stepOriginal;
    };
  }

  // ---------------------------------------------------------------- formatting

  // Plain decimal amounts only. Input such as "1e3" would otherwise reach web3's parser and fail with an
  // unclear error.
  function toWei(decimalString) {
    let text = String(decimalString ?? '').trim();
    if (text.startsWith('.')) text = `0${text}`;
    if (!/^\d+(\.\d{1,18})?$/.test(text)) throw new Error('Enter the amount as a plain number, for example 1250.50.');
    return new Web3().utils.toWei(text, 'ether');
  }

  function fromWei(wei) {
    return new Web3().utils.fromWei(BigInt(wei), 'ether');
  }

  function money(value) {
    if (value === null || value === undefined) return '–';
    const n = Number(value);
    // Below one cent, 2 decimals would show 0.00: show the exact amount instead.
    if (n !== 0 && Math.abs(n) < 0.01) {
      try {
        return exactMoney(toWei(String(value)));
      } catch (err) {
        // not a plain decimal: round as usual
      }
    }
    return `${n.toLocaleString('en-SG', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} tSGD`;
  }

  // An exact amount from wei, with every significant decimal (at least 2), so that parts add up to the whole.
  function exactMoney(wei) {
    const value = BigInt(wei);
    const unit = 10n ** 18n;
    const abs = value < 0n ? -value : value;
    const fraction = (abs % unit).toString().padStart(18, '0').replace(/0+$/, '').padEnd(2, '0');
    return `${value < 0n ? '-' : ''}${(abs / unit).toLocaleString('en-SG')}.${fraction} tSGD`;
  }

  function pct(value) {
    return value === null || value === undefined ? '–' : `${Number(value).toFixed(2)}%`;
  }

  // An annualised yield explodes for a very short term, so anything above 1,000% shows as "over 1,000%".
  function apr(value) {
    if (value === null || value === undefined) return '–';
    return Number(value) > 1000 ? 'over 1,000%' : pct(value);
  }

  // True once the chain clock (`now`, from chainNow) reaches the due date: the contracts then refuse to list
  // or fund the invoice, and a repayment counts as late.
  function pastDue(inv, now) {
    return Date.parse(inv.dueAt) / 1000 <= now;
  }

  // True for a funded or defaulted invoice that is past due by chain time: the buyer still owes the face value,
  // and a repayment counts as late. The buyer page and the financier portfolio both label it "overdue".
  function overdue(inv, now) {
    return ['funded', 'defaulted'].includes(inv.status) && pastDue(inv, now);
  }

  // Annualised yield of the ask price, in percent. A funded invoice keeps the server's figure, fixed at funding.
  // Otherwise it runs from `now` (chain time) to the due date, and there is none once the invoice is past due.
  function yieldApr(inv, now) {
    if (inv.fundedAt || inv.askPrice === null || inv.askPrice === undefined) return inv.yieldApr;
    const days = (Date.parse(inv.dueAt) / 1000 - now) / 86400;
    if (days <= 0) return null;
    const face = Number(inv.faceValue);
    const ask = Number(inv.askPrice);
    return ((face - ask) / ask) * (365 / Math.max(days, 1 / 24)) * 100;
  }

  // Why a party blocks listing and funding (the contracts need the supplier and the buyer active), from the
  // company status in the invoice payload. For example "buyer suspended". Null when nothing blocks.
  function inactiveParty(inv) {
    for (const role of ['supplier', 'buyer']) {
      const status = inv[role] && inv[role].status;
      if (status && status !== 'verified') return `${role} ${status}`;
    }
    return null;
  }

  // A date-only string such as "2026-12-06" is a calendar date, not an instant: it shows as is, with no time
  // zone shift. A timestamp shows as its date in Singapore time.
  function date(value) {
    if (!value) return '–';
    const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    const instant = parts ? new Date(Date.UTC(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]))) : new Date(value);
    return instant.toLocaleDateString('en-SG', {
      day: 'numeric', month: 'short', year: 'numeric', timeZone: parts ? 'UTC' : TIME_ZONE,
    });
  }

  function dateTime(value) {
    if (!value) return '–';
    return `${new Date(value).toLocaleString('en-SG', { dateStyle: 'medium', timeStyle: 'short', timeZone: TIME_ZONE })} SGT`;
  }

  function short(address) {
    return address ? `${address.slice(0, 6)}…${address.slice(-4)}` : '–';
  }

  function party(p) {
    if (!p) return '–';
    const flag = p.status && p.status !== 'verified' ? ` ${badge(p.status)}` : '';
    return `${escape(p.name || 'Unregistered')} <span class="muted mono nowrap">${short(p.wallet)}</span>${flag}`;
  }

  // Registered invoices are addressed by token id (the number users see); drafts by their database id.
  function invoiceUrl(inv) {
    return inv.tokenId ? `/invoices/token/${inv.tokenId}` : `/invoices/${inv.id}`;
  }

  function badge(status) {
    return `<span class="badge ${escape(status)}">${escape(status)}</span>`;
  }

  // Links to the block explorer, or plain text when none is configured (for example on a local chain).
  function explorerLink(path, label) {
    const base = state.config && state.config.explorerUrl;
    return base ? `<a href="${base}/${path}" target="_blank" rel="noopener">${label}</a>` : `<span class="mono">${label}</span>`;
  }

  function txLink(hash, text) {
    return explorerLink(`tx/${hash}`, text || short(hash));
  }

  function addressLink(address, text) {
    return explorerLink(`address/${address}`, text || short(address));
  }

  // GET /api/invoices returns at most `listLimit` rows (from /api/config). Shows a note under the table of
  // `tbody` when `list` reaches that limit, and hides it otherwise. Call it on every redraw of the list.
  function listLimitNote(tbody, list) {
    const box = tbody.closest('.overflow-auto') || tbody.closest('table');
    let note = box.nextElementSibling;
    if (!note || !note.classList.contains('list-limit')) {
      note = document.createElement('p');
      note.className = 'muted list-limit';
      box.after(note);
    }
    const limit = Number(state.config && state.config.listLimit) || 0;
    note.hidden = !(limit && list.length >= limit);
    note.innerHTML = note.hidden ? '' : `<small>Only the first ${limit} rows are shown.</small>`;
  }

  function escape(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  }

  // ---------------------------------------------------------------- messages and actions

  // Short messages in the corner. While a modal dialog is open they go inside it, because everything outside a
  // modal dialog is inert: hidden behind its backdrop and from screen readers. `timeout` 0 keeps a message
  // until the user dismisses it or the caller calls dismissLater().
  function toast(message, kind = '', txHash = null, timeout = kind === 'error' || kind === 'warn' ? 9000 : 5000) {
    const el = document.createElement('div');
    el.className = `toast ${kind}`;
    if (kind === 'error') el.setAttribute('role', 'alert');
    el.innerHTML = `<span>${escape(message)}${txHash ? ` ${txLink(txHash, 'View transaction')}` : ''}</span>`
      + '<button type="button" class="toast-close" aria-label="Dismiss message">&times;</button>';
    el.title = 'Click to dismiss';
    el.onclick = (ev) => { if (ev.target.tagName !== 'A') el.remove(); };
    const dialog = document.querySelector('dialog[open]');
    const area = dialog && dialog.querySelector('.dialog-toasts');
    if (area) el.classList.add('in-dialog');
    (area || document.getElementById('toasts')).appendChild(el);
    if (timeout) dismissLater(el, timeout);
    return el;
  }

  function dismissLater(el, ms) {
    setTimeout(() => el.remove(), ms);
  }

  // Gives each dialog its own live region for messages. It exists before any message arrives, so screen readers
  // announce new ones. Messages still showing when the dialog closes move to the corner.
  function prepareDialogs() {
    document.querySelectorAll('dialog').forEach((dialog) => {
      const area = document.createElement('div');
      area.className = 'dialog-toasts';
      area.setAttribute('aria-live', 'polite');
      (dialog.querySelector('article') || dialog).appendChild(area);
      dialog.addEventListener('close', () => {
        area.querySelectorAll('.toast').forEach((t) => {
          t.classList.remove('in-dialog');
          document.getElementById('toasts').appendChild(t);
        });
      });
    });
  }

  // Asks before an action that cannot be undone. Resolves to true if the user confirms.
  function confirmAction(message, confirmLabel = 'Confirm') {
    const dialog = document.getElementById('confirm-dialog');
    document.getElementById('confirm-message').textContent = message;
    const ok = document.getElementById('confirm-ok');
    ok.textContent = confirmLabel;
    dialog.showModal();
    return new Promise((resolve) => {
      const done = (value) => () => { dialog.close(); resolve(value); };
      ok.onclick = done(true);
      document.getElementById('confirm-cancel').onclick = done(false);
      dialog.oncancel = done(false);
    });
  }

  // Rows with an action in progress, by data-key: { count, kind }, where `kind` is the data-kind of the clicked
  // button. A list reload, for example after another row's action, draws such a row again with new, enabled
  // buttons. The observer disables those too, until the action ends.
  const busyRows = new Map();
  const rowObserver = new MutationObserver(() => [...busyRows.keys()].forEach(lockRows));

  function rowsWithKey(key) {
    return document.querySelectorAll(`tr[data-key="${CSS.escape(key)}"]`);
  }

  // Disables and marks the enabled buttons of the rows with this key, so unlockRows() re-enables only those.
  // A button that is disabled for another reason, such as "market paused", stays disabled.
  function lockRows(key) {
    const busy = busyRows.get(key);
    rowsWithKey(key).forEach((row) => row.querySelectorAll('button').forEach((b) => {
      if (!b.disabled) {
        b.disabled = true;
        b.dataset.rowLock = '';
      }
      if (busy.kind && b.dataset.kind === busy.kind && !b.hasAttribute('aria-busy')) {
        b.setAttribute('aria-busy', 'true'); // a redrawn copy of the clicked button keeps its spinner
        b.dataset.rowBusy = '';
      }
    }));
  }

  function unlockRows(key) {
    rowsWithKey(key).forEach((row) => {
      row.querySelectorAll('button[data-row-lock]').forEach((b) => {
        b.disabled = false;
        delete b.dataset.rowLock;
      });
      row.querySelectorAll('button[data-row-busy]').forEach((b) => {
        b.removeAttribute('aria-busy');
        delete b.dataset.rowBusy;
      });
    });
  }

  function holdRow(key, kind) {
    const busy = busyRows.get(key);
    busyRows.set(key, busy ? { ...busy, count: busy.count + 1 } : { count: 1, kind });
    rowObserver.observe(document.body, { childList: true, subtree: true });
    lockRows(key);
  }

  function releaseRow(key) {
    const busy = busyRows.get(key);
    if (busy.count > 1) {
      busyRows.set(key, { ...busy, count: busy.count - 1 });
      return;
    }
    busyRows.delete(key);
    unlockRows(key);
    if (!busyRows.size) rowObserver.disconnect();
  }

  // Runs an async UI action with its button disabled. In a table row with data-key, every button of that row
  // stays disabled until the action ends, also after a re-render, so a second action cannot start on the same
  // invoice meanwhile. A dialog that a row opened carries that row's data-key (the page sets it), so the
  // dialog's action holds the row too. Errors show as a toast and, if given, in `errorEl`. The key also lets
  // focus return to the same row after a re-render.
  async function action(button, fn, errorEl = null) {
    const row = button ? button.closest('tr') : null;
    const dialog = button ? button.closest('dialog') : null;
    const holder = row || dialog;
    const key = holder && holder.dataset.key ? holder.dataset.key : null;
    // Buttons that this action disables and re-enables itself: those of a row without a key, or the button.
    const buttons = (row ? (key ? [] : [...row.querySelectorAll('button')]) : [button]).filter((b) => b && !b.disabled);
    const origin = row && key ? { key, kind: button.dataset.kind } : null;
    if (origin) state.lastRow = origin;
    if (button) button.setAttribute('aria-busy', 'true');
    buttons.forEach((b) => { b.disabled = true; });
    if (key) holdRow(key, row ? button.dataset.kind : null);
    if (errorEl) errorEl.textContent = '';
    const outerButton = state.activeButton;
    state.activeButton = button; // buttonText() shows the steps of a payment on it
    try {
      return await holdReloads(fn);
    } catch (err) {
      const message = err.message || String(err);
      if (errorEl) errorEl.textContent = message;
      toast(message, 'error');
      if (err.stale && state.refresh) await state.refresh().catch(() => {});
      return undefined;
    } finally {
      state.activeButton = outerButton;
      if (button) button.removeAttribute('aria-busy');
      buttons.forEach((b) => { b.disabled = false; });
      if (key) releaseRow(key);
      // A button in a dialog that has closed (such as "List on the market") hands focus back to the row that
      // opened the dialog.
      restoreFocus(button, origin || (dialog ? state.lastRow : null));
    }
  }

  // Registers the page's reload function, which must return a promise. action() runs it when a transaction finds
  // the chain ahead of the page, and start() runs it once when the page-load sync applies new events.
  function onRefresh(fn) {
    state.refresh = fn;
  }

  // A disabled button loses focus, and a re-render replaces it. Focus goes back to the button, or to the same
  // button of the same row, or to that row's first control.
  function restoreFocus(button, origin) {
    const active = document.activeElement;
    if (active && active !== document.body) return; // focus already sits somewhere on purpose, such as a dialog
    if (button && button.isConnected && !button.closest('dialog:not([open])')) {
      button.focus();
      return;
    }
    const row = origin && document.querySelector(`tr[data-key="${CSS.escape(String(origin.key))}"]`);
    if (!row) return;
    const same = origin.kind && row.querySelector(`button[data-kind="${CSS.escape(origin.kind)}"]:not(:disabled)`);
    const target = same || row.querySelector('button:not(:disabled), a[href]');
    if (target) target.focus();
  }

  // ---------------------------------------------------------------- header

  // Never waits for the wallet: the page script runs while the background check updates the header.
  function renderWallet() {
    const area = document.getElementById('wallet-area');
    document.querySelectorAll('.admin-only').forEach((el) => { el.hidden = !(state.me && state.me.isAdmin); });
    if (!state.me) {
      area.innerHTML = '<button id="connect-btn" class="outline">Connect wallet</button>';
      const connectBtn = document.getElementById('connect-btn');
      connectBtn.onclick = () => action(connectBtn, async () => {
        await signIn();
        window.location.reload();
      });
      return;
    }
    const company = state.me.company;
    const label = company ? `${escape(company.name)} · ${escape(company.status)}`
      : state.me.isAdmin ? 'Platform verifier' : 'No company yet';
    const w = state.me.wallet;
    // Narrow screens show the compact address and hide the company line (app.css).
    area.innerHTML = `
      <span class="wallet-chip"><span class="addr-full">${short(w)}</span><span class="addr-compact">${w.slice(0, 4)}…${w.slice(-3)}</span>
        <small class="wallet-label">${label}</small><small id="balance"></small></span>
      ${state.config.configured ? '<button id="faucet-btn" class="secondary outline">Get tSGD</button>' : ''}
      <button id="logout-btn" class="secondary outline">Sign out</button>`;
    document.getElementById('logout-btn').onclick = () => signOut().catch((err) => toast(err.message, 'error'));
    const faucet = document.getElementById('faucet-btn');
    if (faucet) {
      faucet.onclick = () => action(faucet, async () => {
        await send('Faucet', state.contracts.token.methods.faucet());
        await refreshBalance();
      });
    }
    checkWallet();
  }

  // Never throws: it runs after transactions, and a failed balance read must not look like a failed transaction.
  async function refreshBalance() {
    const el = document.getElementById('balance');
    if (!el || !state.me) return;
    try {
      const contracts = await readContracts();
      if (!contracts) return;
      el.textContent = money(fromWei(await contracts.token.methods.balanceOf(state.me.wallet).call()));
    } catch (err) {
      el.textContent = '';
    }
  }

  function banner(message, isError = false) {
    const el = document.getElementById('network-banner');
    el.innerHTML = message;
    el.className = isError ? 'banner error' : 'banner';
    el.hidden = false;
  }

  // Wallet warnings (wrong network, wrong account) have their own banner, so clearing them keeps other notices.
  function walletBanner(html) {
    const el = document.getElementById('wallet-banner');
    if (!el) return;
    el.innerHTML = html || '';
    el.hidden = !html;
  }

  async function start(onReady) {
    try {
      prepareDialogs();
      await loadConfig();
      await loadMe();
      // A page-load sync indexes transactions sent outside the app. The page draws without waiting for it.
      let synced = null;
      if (!state.config.configured) {
        banner('The smart contracts are not deployed yet. Pages show off-chain data only.');
      } else {
        synced = api('/sync', { method: 'POST', body: {} }).catch(() => null);
      }
      renderWallet();
      watchWallet();
      if (onReady) await onReady();
      // If the sync applied new events, the page may show old data: redraw it once with its refresh function
      // (onRefresh). A failed redraw leaves the first one in place.
      const result = await synced;
      if (result && result.applied > 0 && state.refresh) await state.refresh().catch(() => {});
    } catch (err) {
      banner(escape(err.message || String(err)), true);
    }
  }

  // Shows `el` only when the signed-in wallet has a verified company (or a suspended one, if allowed: the
  // contracts still let a suspended company repay and mark defaults). Returns true if it may continue.
  function requireVerified(el, allowSuspended = false) {
    const status = state.me && state.me.company && state.me.company.status;
    const ok = status === 'verified' || (allowSuspended && status === 'suspended');
    const msg = ok ? null
      : !state.me
        ? 'Connect your wallet and sign in to continue.'
        : !state.me.company
          ? 'Your wallet has no company yet. <a href="/onboard">Apply for verification</a>.'
          : `Your company is <strong>${escape(status)}</strong>. <a href="/onboard">See your application</a>.`;
    if (msg) {
      el.innerHTML = `<article>${msg}</article>`;
      return false;
    }
    return true;
  }

  return {
    state, STATUSES, CENT, api, start, signIn, wallet, readContracts, chainNow, marketPaused, send, sendPayment,
    refreshBalance, requireVerified, hasWallet, confirmAction, banner, onRefresh,
    toWei, fromWei, money, exactMoney, pct, apr, pastDue, overdue, yieldApr, inactiveParty, date, dateTime, short, party,
    badge, txLink, addressLink, escape, toast, action, invoiceUrl, listLimitNote,
  };
})();
