// Shared helpers for every page: API calls, MetaMask connection, wallet sign-in, contract calls,
// readable revert messages and formatting. Pages call App.start(onReady).
/* global Web3 */
const App = (() => {
  const state = { config: null, me: null, web3: null, account: null, contracts: {}, abis: {}, errorSelectors: {} };

  const FRIENDLY_ERRORS = {
    DuplicateInvoice: 'This invoice number already backs a live invoice. It cannot be financed twice.',
    DuplicateDocument: 'This document already backs a live invoice. It cannot be financed twice.',
    NotActiveCompany: 'This wallet is not a verified, active company.',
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

  async function loadConfig() {
    state.config = await api('/config');
    if (!state.config.configured) return;
    const names = ['TestSGD', 'InvoiceRegistry', 'InvoiceMarket'];
    const abis = await Promise.all(names.map((n) => fetch(`${state.config.abiBase}${n}.json`).then((r) => r.json())));
    names.forEach((n, i) => { state.abis[n] = abis[i]; });
    const coder = new Web3().eth.abi;
    for (const abi of abis) {
      for (const item of abi) {
        if (item.type !== 'error') continue;
        const signature = `${item.name}(${item.inputs.map((i) => i.type).join(',')})`;
        state.errorSelectors[coder.encodeFunctionSignature(signature).toLowerCase()] = item.name;
      }
    }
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
  // mode with DEV_WALLET_RPC set.
  function provider() {
    return window.devWallet || window.ethereum;
  }

  function hasWallet() {
    return Boolean(provider());
  }

  // `preferred`: the account to act as. Defaults to the signed-in wallet, so the app keeps using it even when
  // MetaMask has several accounts connected to this site.
  async function connect(preferred) {
    if (!state.config.configured) throw new Error('The contracts are not deployed yet.');
    if (!hasWallet()) throw new Error('MetaMask is not installed. Install it from metamask.io, then reload this page.');
    state.web3 = state.web3 || new Web3(provider());
    const accounts = (await provider().request({ method: 'eth_requestAccounts' })).map((a) => a.toLowerCase());
    const want = preferred || (state.me && state.me.wallet);
    state.account = want && accounts.includes(want) ? want : accounts[0];
    await ensureChain();
    const c = state.config.contracts;
    state.contracts.token = new state.web3.eth.Contract(state.abis.TestSGD, c.TestSGD);
    state.contracts.registry = new state.web3.eth.Contract(state.abis.InvoiceRegistry, c.InvoiceRegistry);
    state.contracts.market = new state.web3.eth.Contract(state.abis.InvoiceMarket, c.InvoiceMarket);
    return state.account;
  }

  async function ensureChain() {
    const want = state.config.chainIdHex.toLowerCase();
    const current = (await provider().request({ method: 'eth_chainId' })).toLowerCase();
    if (current === want) return;
    try {
      await provider().request({ method: 'wallet_switchEthereumChain', params: [{ chainId: want }] });
    } catch (err) {
      throw new Error(`Switch MetaMask to the Sepolia test network (chain id ${state.config.chainId}).`);
    }
  }

  // Opens MetaMask's account picker. Without it, MetaMask only returns the account already connected to this
  // site, so a user could never sign in as a different account. Returns the chosen address if exactly one.
  async function pickAccount() {
    try {
      const permissions = await provider().request({
        method: 'wallet_requestPermissions',
        params: [{ eth_accounts: {} }],
      });
      const accounts = (permissions || [])
        .filter((p) => p.parentCapability === 'eth_accounts')
        .flatMap((p) => p.caveats || [])
        .filter((c) => c.type === 'restrictReturnedAccounts')
        .flatMap((c) => c.value || []);
      return accounts.length === 1 ? accounts[0].toLowerCase() : null;
    } catch (err) {
      if (err && err.code === -32601) return null; // a wallet without the picker: fall back to eth_requestAccounts
      throw err;
    }
  }

  async function signIn() {
    if (!hasWallet()) throw new Error('MetaMask is not installed. Install it from metamask.io, then reload this page.');
    // The account picker makes MetaMask emit accountsChanged; the handler in start() must not reload mid sign-in.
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
    await api('/auth/logout', { method: 'POST', body: {} });
    state.me = null;
    window.location.reload();
  }

  // ---------------------------------------------------------------- transactions

  function errorName(err, depth = 0) {
    if (!err || depth > 6) return null;
    if (err.errorName) return err.errorName;
    if (err.customErrorName) return err.customErrorName;
    const data = typeof err.data === 'string' ? err.data : (err.data && typeof err.data.data === 'string' ? err.data.data : null);
    if (data && data.length >= 10) {
      const name = state.errorSelectors[data.slice(0, 10).toLowerCase()];
      if (name) return name;
    }
    return errorName(err.cause || err.innerError || err.error, depth + 1);
  }

  function explain(err) {
    const message = (err && err.message) || String(err);
    if ((err && err.code === 4001) || /user (denied|rejected)/i.test(message)) return 'You rejected the request in MetaMask.';
    const name = errorName(err);
    if (name) return FRIENDLY_ERRORS[name] || `The contract rejected the call (${name}).`;
    return message;
  }

  // Simulates the call first so a revert shows a clear reason before MetaMask opens.
  async function send(label, method) {
    const from = state.account || (await connect());
    try {
      await method.call({ from });
    } catch (err) {
      throw new Error(explain(err));
    }
    toast(`${label}: confirm in MetaMask.`);
    let receipt;
    try {
      receipt = await method.send({ from });
    } catch (err) {
      throw new Error(explain(err));
    }
    const hash = receipt.transactionHash;
    toast(`${label}: confirmed in block ${receipt.blockNumber}.`, 'ok', hash);
    await reportTx(hash);
    return receipt;
  }

  async function reportTx(txHash) {
    for (let i = 0; i < 6; i += 1) {
      const result = await api('/tx', { method: 'POST', body: { txHash } });
      if (!result.pending) return result;
      await new Promise((r) => setTimeout(r, 2500));
    }
    // The server's node can lag behind MetaMask's. The background sync picks the transaction up later.
    toast('The transaction is on-chain, but the server has not indexed it yet. Refresh the page in a minute.');
    return null;
  }

  // Approves exactly `amountWei` for the market when the current allowance is lower.
  async function ensureAllowance(amountWei) {
    const { token, market } = state.contracts;
    const allowance = BigInt(await token.methods.allowance(state.account, market.options.address).call());
    if (allowance >= BigInt(amountWei)) return;
    await send('Approve tSGD', token.methods.approve(market.options.address, amountWei.toString()));
  }

  // ---------------------------------------------------------------- formatting

  function toWei(decimalString) {
    return new Web3().utils.toWei(String(decimalString), 'ether');
  }

  function fromWei(wei) {
    return new Web3().utils.fromWei(BigInt(wei), 'ether');
  }

  function money(value) {
    if (value === null || value === undefined) return '–';
    const n = Number(value);
    return `${n.toLocaleString('en-SG', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} tSGD`;
  }

  function pct(value) {
    return value === null || value === undefined ? '–' : `${Number(value).toFixed(2)}%`;
  }

  function date(iso) {
    return iso ? new Date(iso).toLocaleDateString('en-SG', { day: 'numeric', month: 'short', year: 'numeric' }) : '–';
  }

  function dateTime(iso) {
    return iso ? new Date(iso).toLocaleString('en-SG', { dateStyle: 'medium', timeStyle: 'short' }) : '–';
  }

  function short(address) {
    return address ? `${address.slice(0, 6)}…${address.slice(-4)}` : '–';
  }

  function party(p) {
    if (!p) return '–';
    return `${escape(p.name || 'Unregistered')} <span class="muted mono">${short(p.wallet)}</span>`;
  }

  function badge(status) {
    return `<span class="badge ${escape(status)}">${escape(status)}</span>`;
  }

  function txLink(hash, text) {
    return `<a href="${state.config.explorerUrl}/tx/${hash}" target="_blank" rel="noopener">${text || short(hash)}</a>`;
  }

  function addressLink(address, text) {
    return `<a href="${state.config.explorerUrl}/address/${address}" target="_blank" rel="noopener">${text || short(address)}</a>`;
  }

  function escape(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  }

  function toast(message, kind = '', txHash = null) {
    const el = document.createElement('div');
    el.className = `toast ${kind}`;
    el.innerHTML = escape(message) + (txHash ? ` ${txLink(txHash, 'View on Etherscan')}` : '');
    document.getElementById('toasts').appendChild(el);
    setTimeout(() => el.remove(), kind === 'error' ? 9000 : 6000);
  }

  // Runs an async UI action with the button disabled and errors shown as a toast.
  async function action(button, fn) {
    if (button) button.setAttribute('aria-busy', 'true');
    if (button) button.disabled = true;
    try {
      return await fn();
    } catch (err) {
      toast(err.message || String(err), 'error');
      return undefined;
    } finally {
      if (button) {
        button.removeAttribute('aria-busy');
        button.disabled = false;
      }
    }
  }

  // ---------------------------------------------------------------- header

  async function renderWallet() {
    const area = document.getElementById('wallet-area');
    document.querySelectorAll('.admin-only').forEach((el) => { el.hidden = !(state.me && state.me.isAdmin); });
    if (!state.me) {
      area.innerHTML = '<button id="connect-btn" class="outline">Connect wallet</button>';
      document.getElementById('connect-btn').onclick = (e) => action(e.target, async () => {
        await signIn();
        window.location.reload();
      });
      return;
    }
    const company = state.me.company;
    const label = company ? `${escape(company.name)} · ${escape(company.status)}` : 'No company yet';
    area.innerHTML = `
      <span class="wallet-chip">${short(state.me.wallet)}<small>${label}</small><small id="balance"></small></span>
      <button id="faucet-btn" class="secondary outline">Get tSGD</button>
      <button id="logout-btn" class="secondary outline">Sign out</button>`;
    document.getElementById('logout-btn').onclick = () => signOut();
    document.getElementById('faucet-btn').onclick = (e) => action(e.target, async () => {
      await connect();
      await send('Faucet', state.contracts.token.methods.faucet());
      await refreshBalance();
    });
    if (hasWallet() && state.config.configured) {
      try {
        await connect();
        if (state.account !== state.me.wallet) {
          banner(`You signed in as ${short(state.me.wallet)}, but MetaMask has not connected that account to this site. Click "Sign out", then sign in again and pick the account in MetaMask.`, true);
        }
        await refreshBalance();
      } catch (err) {
        banner(escape(err.message), true);
      }
    }
  }

  async function refreshBalance() {
    const el = document.getElementById('balance');
    if (!el || !state.contracts.token || !state.me) return;
    const wei = await state.contracts.token.methods.balanceOf(state.me.wallet).call();
    el.textContent = money(fromWei(wei));
  }

  function banner(message, isError = false) {
    const el = document.getElementById('network-banner');
    el.innerHTML = message;
    el.className = isError ? 'banner error' : 'banner';
    el.hidden = false;
  }

  async function start(onReady) {
    try {
      await loadConfig();
      await loadMe();
      if (!state.config.configured) {
        banner('The smart contracts are not deployed yet. Pages show off-chain data only.');
      } else {
        api('/sync', { method: 'POST', body: {} }).catch(() => {});
      }
      await renderWallet();
      if (hasWallet()) {
        provider().on?.('accountsChanged', (accounts) => {
          if (state.signingIn) return;
          // Keep the page if the signed-in wallet is still connected: the app keeps acting as that wallet.
          const connected = (accounts || []).map((a) => a.toLowerCase());
          if (state.me && connected.includes(state.me.wallet)) return;
          window.location.reload();
        });
        provider().on?.('chainChanged', () => window.location.reload());
      }
      if (onReady) await onReady();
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
    state, api, start, connect, signIn, send, ensureAllowance, reportTx, explain, refreshBalance, requireVerified, hasWallet,
    toWei, fromWei, money, pct, date, dateTime, short, party, badge, txLink, addressLink, escape, toast, action,
  };
})();
