/* global App, Web3 */
App.start(async () => {
  const root = document.getElementById('invoice');
  const e = App.escape;
  const amount = (wei) => App.money(App.fromWei(wei));
  const when = (ts) => App.dateTime(new Date(Number(ts) * 1000).toISOString());
  const row = (label, value) => `<tr><th scope="row">${label}</th><td>${value}</td></tr>`;

  async function load() {
    let inv;
    try {
      inv = await App.api(`/invoices/${root.dataset.id}`);
    } catch (err) {
      root.innerHTML = App.state.me
        ? `<article>${e(err.message)} Only the supplier, the buyer, the financier and the verifier can see this invoice.
          Financier companies can also see it while it is listed.</article>`
        : '<article>Connect your wallet and sign in to see this invoice.</article>';
      root.removeAttribute('aria-busy');
      return;
    }

    // Name the invoice's parties in the timeline; other addresses stay as short links.
    const names = {};
    [inv.supplier, inv.buyer, inv.financier].forEach((p) => { if (p && p.name) names[p.wallet] = p.name; });
    const who = (address) => {
      const key = String(address || '').toLowerCase();
      return names[key] ? `${e(names[key])} (${App.addressLink(key)})` : App.addressLink(key);
    };
    const describe = (ev) => {
      const a = ev.args;
      switch (ev.name) {
        case 'InvoiceCreated': return `Registered for ${amount(a.faceValue)}, due ${when(a.dueDate)}.`;
        case 'InvoiceStatusChanged': return `Status changed to <strong>${e(App.STATUSES[a.to])}</strong>.`;
        case 'Transfer': return a.from === '0x0000000000000000000000000000000000000000'
          ? `Token minted to ${who(a.to)}.` : `Token moved from ${who(a.from)} to ${who(a.to)}.`;
        case 'InvoiceListed': return `Listed at an ask price of ${amount(a.askPrice)}.`;
        case 'InvoiceDelisted': return 'Withdrawn from the market.';
        case 'InvoiceFunded': return `Funded by ${who(a.financier)} for ${amount(a.price)} (platform fee ${amount(a.fee)}).`;
        case 'InvoiceRepaid': return `Repaid ${amount(a.amount)} to ${who(a.holder)}${a.late ? ' after the due date' : ''}.`;
        case 'InvoiceDefaulted': return `Declared in default by ${who(a.holder)}.`;
        default: return e(ev.name);
      }
    };

    const now = await App.chainNow(); // a listed invoice's yield runs from chain time to the due date
    root.innerHTML = `
      <hgroup>
        <h1>Invoice ${inv.tokenId ? `#${inv.tokenId}` : '(draft)'} ${App.badge(inv.status)}</h1>
        <p>${e(inv.invoiceNumber || 'Registered outside the app')}${inv.description ? ` · ${e(inv.description)}` : ''}</p>
      </hgroup>
      <div class="grid">
        <article>
          <header><strong>Terms</strong></header>
          <table class="data"><tbody>
            ${row('Supplier', App.party(inv.supplier))}
            ${row('Buyer (debtor)', App.party(inv.buyer))}
            ${row('Financier', App.party(inv.financier))}
            ${row('Face value', App.money(inv.faceValue))}
            ${row('Ask price', App.money(inv.askPrice))}
            ${row('Discount', App.pct(inv.discountPct))}
            ${row('Yield (APR)', App.apr(App.yieldApr(inv, now)))}
            ${row('Issue date', App.date(inv.issueDate))}
            ${row('Due', App.dateTime(inv.dueAt))}
          </tbody></table>
        </article>
        <article>
          <header><strong>On-chain evidence</strong></header>
          <table class="data"><tbody>
            ${row('Token id', inv.tokenId ?? '–')}
            ${row('Registered', inv.registeredTx ? `${App.dateTime(inv.registeredAt)} · ${App.txLink(inv.registeredTx)}` : 'Not yet')}
            ${row('Document hash', `<span class="mono">${e(inv.docHash)}</span>`)}
            ${row('Invoice number hash', `<span class="mono">${e(inv.invoiceNumberHash || '–')}</span>`)}
            ${row('Registry key', `<span class="mono">${e(inv.invoiceKey || '–')}</span>`)}
          </tbody></table>
          <div class="actions">
            ${inv.hasDocument ? `<a role="button" class="secondary outline" href="/api/invoices/${inv.id}/document" target="_blank" rel="noopener">Open document</a>
            <button id="verify-doc" class="secondary">Verify document against the chain</button>` : ''}
          </div>
          <p id="verify-result" aria-live="polite"></p>
        </article>
      </div>
      <h2>Timeline</h2>
      ${inv.events.length ? `<ul class="timeline">${inv.events.map((ev) => `<li>
          <strong>${App.dateTime(ev.blockTime)}</strong> · ${describe(ev)}
          <br><small class="muted">${e(ev.contract)} · block ${ev.blockNumber} · ${App.txLink(ev.txHash)}</small></li>`).join('')}</ul>`
      : '<p class="empty">No on-chain events yet.</p>'}`;
    root.removeAttribute('aria-busy');

    const verifyBtn = document.getElementById('verify-doc');
    if (!verifyBtn) return;
    const out = document.getElementById('verify-result');
    verifyBtn.onclick = () => App.action(verifyBtn, async () => {
      const res = await fetch(`/api/invoices/${inv.id}/document`, { credentials: 'same-origin' });
      // An error body is not the document: hashing it would report a false mismatch.
      if (res.status === 403 || res.status === 404) {
        // The server answers 404 when this wallet may no longer read the document. The page still shows the
        // invoice as it was when it loaded.
        throw new Error('This wallet can no longer read the document, so it was not checked. For example, another '
          + 'financier may have funded the invoice, or your sign-in may have ended. Reload the page to see its current state.');
      }
      if (!res.ok) {
        const data = (res.headers.get('content-type') || '').includes('json') ? await res.json().catch(() => null) : null;
        throw new Error(`The document could not be loaded, so it was not checked. ${(data && data.error) || `Request failed (${res.status}).`}`);
      }
      const localHash = new Web3().utils.keccak256(new Uint8Array(await res.arrayBuffer())).toLowerCase();
      let chainHash = null;
      let source = '';
      // A live read needs the wallet on the right network. Otherwise the indexed event serves, with no wallet window.
      const contracts = inv.tokenId ? await App.readContracts() : null;
      if (contracts) {
        chainHash = (await contracts.registry.methods.getInvoice(inv.tokenId).call()).docHash.toLowerCase();
        source = 'read live from the registry contract';
      } else {
        const created = inv.events.find((ev) => ev.name === 'InvoiceCreated');
        chainHash = created ? created.args.docHash.toLowerCase() : null;
        source = 'from the InvoiceCreated event';
      }
      if (!chainHash) {
        out.textContent = 'This invoice is not on-chain yet.';
      } else if (chainHash === localHash) {
        out.innerHTML = `<span class="badge verified">match</span> The document hashes to ${e(localHash)}, the same value ${source}.`;
      } else {
        out.innerHTML = `<span class="badge rejected">mismatch</span> The document hashes to ${e(localHash)}, but the chain holds ${e(chainHash)}.`;
      }
    }, out);
  }

  // The page-load sync can index new events of this invoice after the first draw. Draw again, unless a
  // document check is running or shows its result.
  App.onRefresh(async () => {
    const out = document.getElementById('verify-result');
    if (App.state.busy || (out && out.textContent)) return;
    await load();
  });
  await load();
});
