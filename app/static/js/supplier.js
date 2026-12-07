/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('supplier'), true)) return;
  const { me } = App.state;
  const e = App.escape;
  const suspended = me.company.status === 'suspended';
  const form = document.getElementById('new-invoice');

  // The Singapore (UTC+8) calendar date at `seconds`, plus `offsetDays`.
  function sgtDate(seconds, offsetDays = 0) {
    return new Date((seconds + 8 * 3600 + offsetDays * 86400) * 1000).toISOString().slice(0, 10);
  }

  // Runs whenever the form is used, so a page left open past midnight still offers the right range. The server
  // checks both dates against its own clock (the browser clock stands in for it): the due date from today to
  // 364 days ahead. The registry checks the due date against chain time (App.chainNow), which runs ahead of
  // the browser clock after a time jump on a local chain. The due date range keeps to both clocks.
  async function setDateLimits() {
    const browser = Date.now() / 1000;
    const chain = await App.chainNow();
    const later = (a, b) => (a > b ? a : b);
    const earlier = (a, b) => (a < b ? a : b);
    form.issueDate.max = sgtDate(browser);
    form.dueDate.min = later(sgtDate(browser), sgtDate(chain));
    form.dueDate.max = earlier(sgtDate(browser, 364), sgtDate(chain, 364));
  }

  // `promptText`: the message while the wallet asks. It shows only once the simulation passes.
  // The registry's InvalidInput covers a due date out of range and a face value of 0. The API has already refused
  // a face value below 1.00 tSGD, so for a saved draft the due date is the likely cause.
  async function register(args, promptText = null) {
    await App.send('Register invoice', App.state.contracts.registry.methods.createInvoice(
      args.buyer, args.invoiceNumberHash, args.faceValueWei, args.dueDate, args.docHash,
    ), {
      InvalidInput: 'The registry refused the invoice terms. The due date must be after the chain\'s current time and at '
        + 'most 365 days after it. The face value must be above 0.',
    }, promptText);
  }

  async function setUpForm() {
    form.issueDate.value = sgtDate(Date.now() / 1000);
    await setDateLimits();
    form.addEventListener('focusin', setDateLimits);
    form.onsubmit = (ev) => {
      ev.preventDefault();
      App.action(ev.submitter, async () => {
        App.toWei(form.faceValue.value); // rejects input such as "1e3" with a clear message
        await App.wallet();
        const { createArgs } = await App.api('/invoices', { method: 'POST', form: new FormData(form) });
        try {
          await register(createArgs, 'Draft saved. Now confirm the registration in your wallet.');
          form.reset();
          form.issueDate.value = sgtDate(Date.now() / 1000);
        } catch (err) {
          err.message = `${err.message} The draft is saved in the list below.`;
          throw err;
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
  // A suspended company cannot register or list (the contracts refuse). Cancel and delist still work, and the
  // server still lets it delete its own drafts, which are off-chain.
  const BLOCKED_WHEN_SUSPENDED = ['register', 'list'];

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
        listDialog.dataset.key = inv.id; // the row's key: App.action holds this row while the listing runs
        listForm.reset();
        // The exact face value: the ask must be below it, and an invoice registered outside the app can have
        // up to 18 decimals.
        document.getElementById('list-summary').innerHTML = `Invoice ${e(inv.invoiceNumber || `#${inv.tokenId}`)} for `
          + `${App.exactMoney(App.toWei(inv.faceValue))}, due ${App.date(inv.dueAt)}.`;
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

  // Why the contract would refuse this action now, or null. `now` is chain time. 'fund' is the financier's
  // action on a listed invoice, which the supplier has no button for.
  function blockOf(kind, inv, now) {
    if (!['register', 'list', 'fund'].includes(kind)) return null;
    if (App.pastDue(inv, now)) return 'past due';
    return App.inactiveParty(inv) || (kind !== 'register' && paused ? 'market paused' : null);
  }

  // A note for the actions column: why a button is disabled, or why a listed invoice cannot be funded.
  function noteOf(inv, blocks, now) {
    const fundBlock = inv.status === 'listed' ? blockOf('fund', inv, now) : null;
    return blocks.find(Boolean) || (fundBlock ? `${fundBlock}, so it cannot be funded` : null);
  }

  async function load() {
    const [invoices, now] = await Promise.all([App.api('/invoices?view=supplier'), App.chainNow()]);
    const rows = document.getElementById('rows');
    App.listLimitNote(rows, invoices);
    if (!invoices.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">No invoices yet.</td></tr>';
      return;
    }
    rows.innerHTML = invoices.map((inv, i) => {
      const actions = (ACTIONS[inv.status] || []).filter(([, kind]) => !(suspended && BLOCKED_WHEN_SUSPENDED.includes(kind)));
      const blocks = actions.map(([, kind]) => blockOf(kind, inv, now));
      const reason = noteOf(inv, blocks, now);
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
