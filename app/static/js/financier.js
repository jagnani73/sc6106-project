/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('financier'), true)) return;
  const { me } = App.state;
  const suspended = me.company.status === 'suspended';
  // Funding needs an active financier. The portfolio stays visible either way, so a holder can still act.
  const marketNote = suspended ? 'Your company is suspended, so it cannot fund new invoices.'
    : !me.company.financier ? 'Only companies with the financier role can browse and fund listed invoices. Ask the verifier for the role if your company is a bank or licensed financier.'
      : null;
  const graceOf = {}; // token id -> grace period in seconds, fixed when the invoice was listed

  const e = App.escape;
  const nameOf = (p) => p.name || App.short(p.wallet);
  let paused = false;

  async function fund(inv, button) {
    await App.action(button, async () => {
      await App.wallet();
      const { market } = App.state.contracts;
      const price = BigInt(App.toWei(inv.askPrice));
      // The fee rate was fixed when the invoice was listed, so read it from the listing.
      const fee = (price * BigInt((await market.methods.listings(inv.tokenId).call()).feeBps)) / 10000n;
      const review = `Fund invoice #${inv.tokenId}? You pay ${App.exactMoney(price)}: ${App.exactMoney(price - fee)} goes to `
        + `${nameOf(inv.supplier)}, and ${App.exactMoney(fee)} is the platform fee. In return you hold the invoice: `
        + `${nameOf(inv.buyer)} owes you ${App.exactMoney(App.toWei(inv.faceValue))}, due ${App.dateTime(inv.dueAt)}.`;
      const receipt = await App.sendPayment('Fund invoice', market.methods.fundInvoice(inv.tokenId, price.toString()), price, review);
      if (!receipt) return;
      await App.refreshBalance();
      await load();
    });
  }

  async function markDefault(inv, button) {
    await App.action(button, async () => {
      const ok = await App.confirmAction(
        `Mark invoice #${inv.tokenId} as defaulted? This records on-chain that ${nameOf(inv.buyer)} did not pay by the `
        + 'due date and the grace period. It cannot be undone. The buyer can still repay you afterwards.',
        'Mark default',
      );
      if (!ok) return;
      await App.wallet();
      await App.send('Mark default', App.state.contracts.market.methods.markDefault(inv.tokenId));
      await load();
    });
  }

  // Each button keeps the invoice it was drawn for, so a later reload of the list cannot point it at another one.
  function bind(rows, list, handler) {
    rows.querySelectorAll('button[data-i]').forEach((b) => {
      const inv = list[Number(b.dataset.i)];
      b.onclick = () => handler(inv, b);
    });
  }

  // `now`: chain time in seconds (App.chainNow).
  function renderMarket(market, now) {
    const rows = document.getElementById('market-rows');
    App.listLimitNote(rows, market);
    if (marketNote) {
      rows.innerHTML = `<tr><td colspan="9" class="empty">${marketNote}</td></tr>`;
      return;
    }
    if (!market.length) {
      rows.innerHTML = '<tr><td colspan="9" class="empty">No invoices are listed right now.</td></tr>';
      return;
    }
    rows.innerHTML = market.map((inv, i) => {
      const own = [inv.supplier.wallet, inv.buyer.wallet].includes(me.wallet);
      // The contract refuses to fund an invoice on or after its due date, while the market is paused, or while
      // the supplier or the buyer is suspended.
      const pastDue = App.pastDue(inv, now);
      const blocked = App.inactiveParty(inv) || (paused ? 'market paused' : null);
      const fundCell = own ? '<small class="muted">your invoice</small>'
        : pastDue ? '<small class="muted">cannot be funded</small>'
          : `<button data-i="${i}" data-kind="fund"${blocked ? ' disabled' : ''}>Fund</button>`
            + (blocked ? `<small class="muted">${e(blocked)}</small>` : '');
      return `<tr data-key="${inv.id}">
        <td><a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a></td>
        <td>${App.party(inv.supplier)}</td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}</td>
        <td class="num">${App.money(inv.askPrice)}</td>
        <td class="num wide-only">${App.pct(inv.discountPct)}</td>
        <td class="num">${App.apr(App.yieldApr(inv, now))}</td>
        <td class="nowrap">${App.date(inv.dueAt)}${pastDue ? '<br><span class="badge defaulted">past due</span>' : ''}</td>
        <td><div class="actions">
          <a role="button" class="secondary outline" href="${App.invoiceUrl(inv)}">Review</a>
          ${fundCell}
        </div></td></tr>`;
    }).join('');
    bind(rows, market, fund);
  }

  // `now`: chain time in seconds (App.chainNow). The contract checks defaults against chain time, which can
  // differ from the browser clock.
  function renderPortfolio(portfolio, now) {
    const sum = (list, key) => list.reduce((s, i) => s + Number(i[key]), 0);
    // A defaulted invoice is still owed: the buyer can repay it after the default.
    const owed = portfolio.filter((i) => ['funded', 'defaulted'].includes(i.status));
    const inDefault = owed.filter((i) => i.status === 'defaulted');
    const repaid = portfolio.filter((i) => i.status === 'repaid');
    const profit = repaid.reduce((s, i) => s + Number(i.faceValue) - Number(i.askPrice), 0);
    document.getElementById('summary').innerHTML = `
      <div class="stat"><span class="value">${App.money(sum(portfolio, 'askPrice'))}</span><span class="label">Total deployed</span></div>
      <div class="stat"><span class="value">${App.money(sum(owed, 'faceValue'))}</span><span class="label">Receivable: face value still owed,
        defaulted invoices included${inDefault.length ? ` (${App.money(sum(inDefault, 'faceValue'))} in default)` : ''}</span></div>
      <div class="stat"><span class="value">${App.money(profit)}</span><span class="label">Realised discount income</span></div>`;

    const rows = document.getElementById('portfolio-rows');
    App.listLimitNote(rows, portfolio);
    if (!portfolio.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">You have not funded any invoice yet.</td></tr>';
      return;
    }
    rows.innerHTML = portfolio.map((inv, i) => {
      const grace = graceOf[inv.tokenId];
      const defaultable = inv.status === 'funded' && grace !== undefined && now > Date.parse(inv.dueAt) / 1000 + grace;
      return `<tr data-key="${inv.id}">
        <td><a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a></td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.askPrice)}</td>
        <td class="num">${App.money(inv.faceValue)}<br><small class="muted">${
          inv.status === 'repaid' ? 'received' : App.overdue(inv, now) ? 'overdue' : 'due'}</small></td>
        <td class="nowrap">${App.date(inv.dueAt)}</td>
        <td>${App.badge(inv.status)}${inv.repaidLate ? ' <small class="muted">late</small>' : ''}</td>
        <td><div class="actions">${defaultable ? `<button class="secondary" data-i="${i}" data-kind="default">Mark default</button>` : ''}</div></td></tr>`;
    }).join('');
    bind(rows, portfolio, markDefault);
  }

  // Reads everything first and draws once at the end, so the tables never show a half-updated state.
  async function load() {
    const [market, portfolio] = await Promise.all([
      marketNote ? Promise.resolve([]) : App.api('/invoices?view=market'),
      App.api('/invoices?view=financier'),
    ]);
    const contracts = await App.readContracts();
    const missing = contracts ? portfolio.filter((i) => i.status === 'funded' && graceOf[i.tokenId] === undefined) : [];
    const [now] = await Promise.all([
      App.chainNow(),
      ...missing.map(async (inv) => {
        try {
          graceOf[inv.tokenId] = Number((await contracts.market.methods.listings(inv.tokenId).call()).gracePeriod);
        } catch (err) {
          // Unknown for now: this row shows no "Mark default" button until a later load reads it.
        }
      }),
    ]);
    renderMarket(market, now);
    renderPortfolio(portfolio, now);
  }

  App.onRefresh(load);
  paused = Boolean(await App.marketPaused());
  if (paused) App.banner('The market is paused by the operator. Funding and new listings wait until it reopens. Repayments still work.');
  await load();
});
