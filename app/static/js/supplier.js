/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('supplier'), true)) return;
  const { me } = App.state;
  const e = App.escape;
  const suspended = me.company.status === 'suspended';
  const form = document.getElementById('new-invoice');

  // A date in Singapore time (UTC+8), as the server checks dates, `offsetDays` from today.
  function sgtDate(offsetDays = 0) {
    return new Date(Date.now() + 8 * 3600 * 1000 + offsetDays * 86400000).toISOString().slice(0, 10);
  }

  // Runs whenever the form is used, so a page left open past midnight still offers the right range.
  function setDateLimits() {
    const today = sgtDate();
    form.issueDate.max = today;
    form.dueDate.min = today;
    form.dueDate.max = sgtDate(364); // the server accepts due dates up to 364 days ahead
  }

  async function register(args) {
    await App.send('Register invoice', App.state.contracts.registry.methods.createInvoice(
      args.buyer, args.invoiceNumberHash, args.faceValueWei, args.dueDate, args.docHash,
    ), {
      InvalidInput: 'The registry refused the invoice terms. The due date must be after the chain\'s current time and at '
        + 'most 365 days after it, and the face value must be above 0.',
    });
  }

  async function setUpForm() {
    form.issueDate.value = sgtDate();
    setDateLimits();
    form.addEventListener('focusin', setDateLimits);
    form.onsubmit = (ev) => {
      ev.preventDefault();
      App.action(ev.submitter, async () => {
        App.toWei(form.faceValue.value); // rejects input such as "1e3" with a clear message
        await App.wallet();
        const { createArgs } = await App.api('/invoices', { method: 'POST', form: new FormData(form) });
        App.toast('Draft saved. Now confirm the registration in your wallet.');
        try {
          await register(createArgs);
          form.reset();
          form.issueDate.value = sgtDate();
        } finally {
          await load(); // show the draft even when registration failed, so it can be retried or deleted
        }
      }, document.getElementById('invoice-error'));
    };

    const companies = await App.api('/companies');
    // The verifier's wallet gets every company, including pending and rejected ones. Only a verified company
    // can be the buyer.
    const buyers = companies.filter((c) => c.status === 'verified' && c.wallet !== me.wallet);
    // No buyer is preselected: invoicing the wrong company by default would create a debt it never owed.
    document.getElementById('buyer-select').innerHTML = buyers.length
      ? '<option value="" disabled selected>Choose the buyer</option>'
        + buyers.map((c) => `<option value="${e(c.wallet)}">${e(c.name)} (${App.short(c.wallet)})</option>`).join('')
      : '<option value="" disabled selected>No other verified company yet</option>';
  }

  // ---------------------------------------------------------------- list

  const listDialog = document.getElementById('list-dialog');
  const listForm = document.getElementById('list-form');
  let listing = null;
  let listingFeeBps = 0;
  let listingNow = 0; // chain time when the dialog opened
  let paused = false;

  // The ask and the fee in wei, or an error that says what to change. The fee is an integer division in wei, as
  // the contract computes it, so the fee and the payout add up to the ask exactly.
  function checkAsk() {
    const text = listForm.ask.value.trim();
    if (!text) throw new Error('Enter an ask price below the face value.');
    const askWei = BigInt(App.toWei(text));
    if (/\.\d{3}/.test(text)) throw new Error('Enter the ask price with at most 2 decimals.');
    if (!(askWei > 0n && askWei < BigInt(App.toWei(listing.faceValue)))) {
      throw new Error('The ask price must be above 0 and below the face value.');
    }
    const feeWei = (askWei * BigInt(listingFeeBps)) / 10000n;
    if (askWei - feeWei < App.CENT) throw new Error('The ask price must leave you at least 0.01 tSGD after the platform fee.');
    return { askWei, feeWei };
  }

  function previewAsk() {
    const out = document.getElementById('list-preview');
    let ask;
    try {
      ask = checkAsk();
    } catch (err) {
      out.textContent = err.message;
      return;
    }
    const face = Number(listing.faceValue);
    const discount = ((face - Number(listForm.ask.value)) / face) * 100;
    const apr = App.yieldApr({ dueAt: listing.dueAt, faceValue: listing.faceValue, askPrice: listForm.ask.value }, listingNow);
    out.textContent = `Discount ${discount.toFixed(2)}%. A financier earns ${App.apr(apr)} a year if the buyer pays on time. `
      + `Platform fee ${(listingFeeBps / 100).toFixed(2)}% (${App.exactMoney(ask.feeWei)}). `
      + `You receive ${App.exactMoney(ask.askWei - ask.feeWei)} when it is funded.`;
  }

  listForm.ask.oninput = previewAsk;
  document.getElementById('list-cancel').onclick = () => listDialog.close();
  listForm.onsubmit = (ev) => {
    ev.preventDefault();
    App.action(ev.submitter, async () => {
      const { askWei } = checkAsk();
      await App.wallet();
      await App.send('List invoice', App.state.contracts.market.methods.listInvoice(listing.tokenId, askWei.toString()));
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
  // A suspended company cannot register or list (the contracts refuse), and the server deletes drafts only
  // for verified companies. Cancel and delist still work.
  const BLOCKED_WHEN_SUSPENDED = ['register', 'list', 'delete'];

  async function runAction(kind, inv, button) {
    await App.action(button, async () => {
      if (kind === 'delete') {
        if (!(await App.confirmAction(`Delete the draft of invoice ${inv.invoiceNumber}? Its document is deleted too.`, 'Delete draft'))) return;
        await App.api(`/invoices/${inv.id}`, { method: 'DELETE' });
      } else if (kind === 'list') {
        await App.wallet();
        // Read each time the dialog opens: the verifier may have changed the fee since the page loaded.
        [listingFeeBps, listingNow] = await Promise.all([
          App.state.contracts.market.methods.feeBps().call().then(Number),
          App.chainNow(),
        ]);
        listing = inv;
        listForm.reset();
        document.getElementById('list-summary').innerHTML = `Invoice ${e(inv.invoiceNumber)} for ${App.money(inv.faceValue)}, due ${App.date(inv.dueAt)}.`;
        document.getElementById('list-preview').textContent = 'Enter an ask price below the face value.';
        listDialog.showModal();
        return;
      } else {
        await App.wallet();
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

  // Why the contract would refuse to register or list this invoice now, or null. `now` is chain time.
  function blockOf(kind, inv, now) {
    if (kind !== 'register' && kind !== 'list') return null;
    if (App.pastDue(inv, now)) return 'past due';
    return App.inactiveParty(inv) || (kind === 'list' && paused ? 'market paused' : null);
  }

  async function load() {
    const [invoices, now] = await Promise.all([App.api('/invoices?view=supplier'), App.chainNow()]);
    const rows = document.getElementById('rows');
    if (!invoices.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">No invoices yet.</td></tr>';
      return;
    }
    rows.innerHTML = invoices.map((inv, i) => {
      const actions = (ACTIONS[inv.status] || []).filter(([, kind]) => !(suspended && BLOCKED_WHEN_SUSPENDED.includes(kind)));
      const blocks = actions.map(([, kind]) => blockOf(kind, inv, now));
      const reason = blocks.find(Boolean);
      const buttons = actions
        .map(([label, kind, cls], j) => `<button class="${cls || ''}" data-i="${i}" data-kind="${kind}"${
          blocks[j] ? ' disabled' : ''}>${label}</button>`).join('')
        + (reason ? `<small class="muted">${e(reason)}</small>` : '');
      // The supplier receives the ask price minus the fee at funding, and keeps it if the buyer later defaults.
      const extra = ['funded', 'repaid', 'defaulted'].includes(inv.status)
        ? `<small class="muted">Received ${App.exactMoney(BigInt(App.toWei(inv.askPrice)) - BigInt(App.toWei(inv.fee || '0')))} at funding</small>`
        : '';
      return `<tr data-key="${inv.id}">
        <td>${inv.tokenId ? `<a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a>` : `<a href="${App.invoiceUrl(inv)}">draft</a>`}</td>
        <td class="nowrap">${e(inv.invoiceNumber || '–')}</td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}${inv.askPrice ? `<br><small class="muted">ask ${App.money(inv.askPrice)}</small>` : ''}</td>
        <td class="nowrap">${App.date(inv.dueAt)}</td>
        <td>${App.badge(inv.status)}</td>
        <td><div class="actions">${buttons}${extra}</div></td></tr>`;
    }).join('');
    // Each button keeps the invoice it was drawn for, so a later reload of the list cannot point it at another one.
    rows.querySelectorAll('button[data-kind]').forEach((b) => {
      const inv = invoices[Number(b.dataset.i)];
      b.onclick = () => runAction(b.dataset.kind, inv, b);
    });
  }

  if (suspended) {
    // A suspended company cannot register new invoices, but it can still see, cancel and delist its own.
    form.closest('details').outerHTML = '<article>Your company is suspended, so it cannot register new invoices.</article>';
  }
  App.onRefresh(load);
  paused = Boolean(await App.marketPaused());
  if (paused) App.banner('The market is paused by the operator. New listings wait until it reopens. You can still delist and cancel.');
  await Promise.all([load(), suspended ? null : setUpForm()]);
});
