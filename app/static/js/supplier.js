/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('supplier'), true)) return;
  const { me } = App.state;
  const e = App.escape;
  if (me.company.status === 'suspended') {
    // A suspended company cannot register or list invoices, but it can still see and withdraw its own.
    document.querySelector('#supplier details').outerHTML = '<article>Your company is suspended, so it cannot register new invoices.</article>';
  }
  // The server checks dates in Singapore time (UTC+8).
  const today = new Date(Date.now() + 8 * 3600 * 1000).toISOString().slice(0, 10);
  const form = document.getElementById('new-invoice');
  form.issueDate.value = today;
  form.issueDate.max = today;
  form.dueDate.min = today;

  const companies = await App.api('/companies');
  const buyers = companies.filter((c) => c.wallet !== me.wallet);
  // No buyer is preselected: invoicing the wrong company by default would create a debt it never owed.
  document.getElementById('buyer-select').innerHTML = buyers.length
    ? '<option value="" disabled selected>Choose the buyer</option>'
      + buyers.map((c) => `<option value="${e(c.wallet)}">${e(c.name)} (${App.short(c.wallet)})</option>`).join('')
    : '<option value="" disabled selected>No other verified company yet</option>';

  async function register(args) {
    await App.send('Register invoice', App.state.contracts.registry.methods.createInvoice(
      args.buyer, args.invoiceNumberHash, args.faceValueWei, args.dueDate, args.docHash,
    ));
  }

  form.onsubmit = (ev) => {
    ev.preventDefault();
    App.action(ev.submitter, async () => {
      await App.connect();
      const { createArgs } = await App.api('/invoices', { method: 'POST', form: new FormData(form) });
      App.toast('Draft saved. Now confirm the registration in your wallet.');
      try {
        await register(createArgs);
        form.reset();
        form.issueDate.value = today;
      } finally {
        await load(); // show the draft even when registration failed, so it can be retried or deleted
      }
    }, document.getElementById('invoice-error'));
  };

  // ---------------------------------------------------------------- list

  let invoices = [];
  const listDialog = document.getElementById('list-dialog');
  const listForm = document.getElementById('list-form');
  let listing = null;
  let listingFeeBps = 0;

  function daysToDue(inv) {
    return Math.max((Date.parse(inv.dueAt) - Date.now()) / 86400000, 1 / 24);
  }

  function previewAsk() {
    const ask = Number(listForm.ask.value);
    const face = Number(listing.faceValue);
    const out = document.getElementById('list-preview');
    if (!(ask > 0 && ask < face)) {
      out.textContent = 'The ask price must be above 0 and below the face value.';
      return;
    }
    const discount = ((face - ask) / face) * 100;
    const apr = ((face - ask) / ask) * (365 / daysToDue(listing)) * 100;
    const fee = (ask * listingFeeBps) / 10000;
    const aprText = apr > 1000 ? 'over 1,000%' : `${apr.toFixed(2)}%`;
    out.textContent = `Discount ${discount.toFixed(2)}%. A financier earns ${aprText} a year if the buyer pays on time. `
      + `Platform fee ${(listingFeeBps / 100).toFixed(2)}% (${App.money(fee)}). You receive ${App.money(ask - fee)} when it is funded.`;
  }

  listForm.ask.oninput = previewAsk;
  document.getElementById('list-cancel').onclick = () => listDialog.close();
  listForm.onsubmit = (ev) => {
    ev.preventDefault();
    App.action(ev.submitter, async () => {
      await App.connect();
      await App.send('List invoice', App.state.contracts.market.methods.listInvoice(listing.tokenId, App.toWei(listForm.ask.value)));
      listDialog.close();
      await load();
    });
  };

  const ACTIONS = {
    draft: [['Register on-chain', 'register'], ['Delete draft', 'delete', 'secondary outline']],
    pending: [['Cancel', 'cancel', 'secondary outline']],
    confirmed: [['List', 'list'], ['Cancel', 'cancel', 'secondary outline']],
    listed: [['Delist', 'delist', 'secondary outline']],
  };

  async function runAction(kind, inv, button) {
    await App.action(button, async () => {
      if (kind === 'delete') {
        if (!(await App.confirmAction(`Delete the draft of invoice ${inv.invoiceNumber}? Its document is deleted too.`, 'Delete draft'))) return;
        await App.api(`/invoices/${inv.id}`, { method: 'DELETE' });
      } else if (kind === 'list') {
        listing = inv;
        listForm.reset();
        await App.connect();
        listingFeeBps = Number(await App.state.contracts.market.methods.feeBps().call());
        document.getElementById('list-summary').innerHTML = `Invoice ${e(inv.invoiceNumber)} for ${App.money(inv.faceValue)}, due ${App.date(inv.dueAt)}.`;
        document.getElementById('list-preview').textContent = 'Enter an ask price below the face value.';
        listDialog.showModal();
        return;
      } else {
        await App.connect();
        const { registry, market } = App.state.contracts;
        if (kind === 'register') {
          await register({
            buyer: inv.buyer.wallet,
            invoiceNumberHash: inv.invoiceNumberHash,
            faceValueWei: App.toWei(inv.faceValue),
            dueDate: Math.floor(Date.parse(inv.dueAt) / 1000),
            docHash: inv.docHash,
          });
        } else if (kind === 'cancel') {
          const ok = await App.confirmAction(
            `Cancel invoice ${inv.invoiceNumber || `#${inv.tokenId}`}? It can no longer be financed. You can register it again afterwards.`,
            'Cancel invoice',
          );
          if (!ok) return;
          await App.send('Cancel invoice', registry.methods.cancelInvoice(inv.tokenId));
        } else if (kind === 'delist') {
          await App.send('Delist invoice', market.methods.delistInvoice(inv.tokenId));
        }
      }
      await load();
    });
  }

  async function load() {
    invoices = await App.api('/invoices?view=supplier');
    const rows = document.getElementById('rows');
    if (!invoices.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">No invoices yet.</td></tr>';
      return;
    }
    rows.innerHTML = invoices.map((inv, i) => {
      const buttons = (ACTIONS[inv.status] || [])
        .map(([label, kind, cls]) => `<button class="${cls || ''}" data-i="${i}" data-kind="${kind}">${label}</button>`).join('');
      const extra = inv.status === 'funded' || inv.status === 'repaid'
        ? `<small class="muted">Received ${App.money(Number(inv.askPrice) - Number(inv.fee || 0))}</small>` : '';
      return `<tr>
        <td>${inv.tokenId ? `<a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a>` : `<a href="${App.invoiceUrl(inv)}">draft</a>`}</td>
        <td>${e(inv.invoiceNumber)}</td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}${inv.askPrice ? `<br><small class="muted">ask ${App.money(inv.askPrice)}</small>` : ''}</td>
        <td>${App.date(inv.dueAt)}</td>
        <td>${App.badge(inv.status)}</td>
        <td><div class="actions">${buttons}${extra}</div></td></tr>`;
    }).join('');
    rows.querySelectorAll('button[data-kind]').forEach((b) => {
      b.onclick = () => runAction(b.dataset.kind, invoices[Number(b.dataset.i)], b);
    });
  }

  await load();
});
