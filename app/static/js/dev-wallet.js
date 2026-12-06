// DEVELOPMENT ONLY. A stand-in for MetaMask for automated UI testing against a local chain (ganache) whose
// accounts are unlocked. The server includes this file only in debug mode, with DEV_WALLET_RPC set and a local
// CHAIN_ID. The file also refuses any node that is not a local chain. When loaded, it replaces MetaMask.
// It forwards JSON-RPC to the node and shows an account switcher.
(() => {
  const rpc = window.DEV_WALLET_RPC;
  const storageKey = 'devWallet.account';
  const listeners = {};
  let accounts = [];
  let selected = localStorage.getItem(storageKey);
  let nextId = 0;

  async function call(method, params = []) {
    const res = await fetch(rpc, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', id: (nextId += 1), method, params }),
    });
    const body = await res.json();
    if (body.error) {
      const err = new Error(body.error.message);
      err.code = body.error.code;
      err.data = body.error.data;
      throw err;
    }
    return body.result;
  }

  async function ready() {
    if (!accounts.length) {
      const chainId = Number(await call('eth_chainId'));
      if (![1337, 31337].includes(chainId)) throw new Error(`Dev wallet refused chain ${chainId}: local chains only.`);
      accounts = (await call('eth_accounts')).map((a) => a.toLowerCase());
    }
    if (!selected || !accounts.includes(selected)) selected = accounts[0];
  }

  function emit(event, value) {
    (listeners[event] || []).forEach((fn) => fn(value));
  }

  function rpcError(code, message) {
    const err = new Error(message);
    err.code = code;
    return err;
  }

  // Batches run by wallet_sendCalls: batch id -> receipts.
  const batches = {};

  async function runBatch({ from, calls }) {
    const receipts = [];
    for (const c of calls) {
      const tx = { from: from || selected, to: c.to, data: c.data, value: c.value || '0x0' };
      // ganache's default gas is too low for these contracts, so estimate (after the earlier call is mined).
      tx.gas = '0x' + Math.ceil(Number(await call('eth_estimateGas', [tx])) * 1.2).toString(16);
      const hash = await call('eth_sendTransaction', [tx]);
      let receipt = null;
      while (!receipt) receipt = await call('eth_getTransactionReceipt', [hash]); // ganache mines at once
      receipts.push(receipt);
    }
    const id = `0x${Date.now().toString(16)}${Math.random().toString(16).slice(2, 10)}`;
    batches[id] = receipts;
    return id;
  }

  window.devWallet = {
    isDevWallet: true,
    async request({ method, params = [] }) {
      await ready();
      switch (method) {
        case 'eth_requestAccounts':
        case 'eth_accounts':
          return [selected];
        case 'wallet_requestPermissions':
          return [{ parentCapability: 'eth_accounts', caveats: [{ type: 'restrictReturnedAccounts', value: [selected] }] }];
        case 'wallet_switchEthereumChain':
          return null;
        case 'personal_sign': // ganache has no personal_sign; its eth_sign applies the same message prefix
          return call('eth_sign', [params[1], params[0]]);
        // EIP-5792 batches, off unless localStorage 'devWallet.batch' is '1'. The calls run one after another,
        // not atomically: enough to test the page's batch path, not the wallet's atomicity.
        case 'wallet_getCapabilities':
          if (localStorage.getItem('devWallet.batch') !== '1') throw rpcError(-32601, 'wallet_getCapabilities is off');
          return { [await call('eth_chainId')]: { atomic: { status: 'supported' } } };
        case 'wallet_sendCalls':
          if (localStorage.getItem('devWallet.batch') !== '1') throw rpcError(-32601, 'wallet_sendCalls is off');
          return { id: await runBatch(params[0]) };
        case 'wallet_getCallsStatus': {
          const receipts = batches[params[0]];
          if (!receipts) throw rpcError(5730, 'No matching bundle found');
          return { version: '2.0.0', id: params[0], status: 200, atomic: false, receipts };
        }
        default:
          return call(method, params);
      }
    },
    on(event, fn) {
      (listeners[event] = listeners[event] || []).push(fn);
    },
    removeListener(event, fn) {
      listeners[event] = (listeners[event] || []).filter((f) => f !== fn);
    },
  };

  // Account switcher, fixed in the bottom-left corner.
  ready().then(() => {
    const box = document.createElement('div');
    box.id = 'dev-wallet';
    box.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:60;background:#fff3cd;border:1px solid #e0a800;'
      + 'border-radius:6px;padding:4px 8px;font:12px monospace;max-width:calc(100vw - 16px);box-sizing:border-box;';
    const select = document.createElement('select');
    select.setAttribute('aria-label', 'Dev wallet account');
    select.style.cssText = 'margin:0;padding:2px 4px;font:12px monospace;width:auto;max-width:calc(100vw - 112px);';
    accounts.forEach((a, i) => {
      const option = document.createElement('option');
      option.value = a;
      option.textContent = `#${i} ${a}`;
      option.selected = a === selected;
      select.appendChild(option);
    });
    select.onchange = () => {
      selected = select.value;
      localStorage.setItem(storageKey, selected);
      emit('accountsChanged', [selected]);
    };
    const label = document.createElement('span');
    label.textContent = 'DEV WALLET ';
    box.append(label, select);
    document.body.appendChild(box);
    // Keeps the end of the page and the messages clear of this box (body.has-dev-wallet in app.css).
    document.body.classList.add('has-dev-wallet');
    const fit = () => document.documentElement.style.setProperty('--dev-wallet-height', `${box.offsetHeight}px`);
    fit();
    if (window.ResizeObserver) new ResizeObserver(fit).observe(box);
  });
})();
