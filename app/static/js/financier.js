/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('financier'), true)) return;
  const { me } = App.state;
  const suspended = me.company.status === 'suspended';
  // Funding needs an active financier. The portfolio stays visible either way, so a holder can still act.
  const marketNote = suspended ? 'Your company is suspended, so it cannot fund new invoices.'
    : !me.company.financier ? 'Only companies with the financier role can browse and fund listed invoices. Ask the verifier for the role if your company is a bank or licensed financier.'
      : null;
  let market = [];
  let portfolio = [];
  const graceOf = {}; // token id -> grace period in seconds, fixed when the invoice was listed

  if (App.state.config.configured) {
    try {
      await App.connect();
    } catch (err) {
      App.toast(err.message, 'error');
    }
  }

  async function fund(inv, button) {
    await App.action(button, async () => {
      await App.connect();
      const price = App.toWei(inv.askPrice);
      await App.ensureAllowance(price);
      await App.send('Fund invoice', App.state.contracts.market.methods.fundInvoice(inv.tokenId, price));
      await App.refreshBalance();
      await load();
    });
  }

  async function markDefault(inv, button) {
    await App.action(button, async () => {
      await App.connect();
      await App.send('Mark default', App.state.contracts.market.methods.markDefault(inv.tokenId));
      await load();
    });
  }

  function renderMarket() {
    const rows = document.getElementById('market-rows');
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
      return `<tr>
        <td><a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a></td>
        <td>${App.party(inv.supplier)}</td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}</td>
        <td class="num">${App.money(inv.askPrice)}</td>
        <td class="num">${App.pct(inv.discountPct)}</td>
        <td class="num">${App.pct(inv.yieldApr)}</td>
        <td>${App.date(inv.dueAt)}</td>
        <td><div class="actions">
          <a role="button" class="secondary outline" href="${App.invoiceUrl(inv)}">Review</a>
          ${own ? '<small class="muted">your invoice</small>' : `<button data-i="${i}">Fund</button>`}
        </div></td></tr>`;
    }).join('');
    rows.querySelectorAll('button[data-i]').forEach((b) => { b.onclick = () => fund(market[Number(b.dataset.i)], b); });
  }

  function renderPortfolio() {
    const active = portfolio.filter((i) => i.status === 'funded');
    const paid = portfolio.reduce((s, i) => s + Number(i.askPrice), 0);
    const receivable = active.reduce((s, i) => s + Number(i.faceValue), 0);
    const repaid = portfolio.filter((i) => i.status === 'repaid');
    const profit = repaid.reduce((s, i) => s + Number(i.faceValue) - Number(i.askPrice), 0);
    document.getElementById('summary').innerHTML = `
      <div class="stat"><span class="value">${App.money(paid)}</span><span class="label">Total deployed</span></div>
      <div class="stat"><span class="value">${App.money(receivable)}</span><span class="label">Receivable from active invoices</span></div>
      <div class="stat"><span class="value">${App.money(profit)}</span><span class="label">Realised discount income</span></div>`;

    const rows = document.getElementById('portfolio-rows');
    if (!portfolio.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">You have not funded any invoice yet.</td></tr>';
      return;
    }
    const now = Date.now() / 1000;
    rows.innerHTML = portfolio.map((inv, i) => {
      const grace = graceOf[inv.tokenId];
      const defaultable = inv.status === 'funded' && grace !== undefined && now > Date.parse(inv.dueAt) / 1000 + grace;
      return `<tr>
        <td><a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a></td>
        <td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.askPrice)}</td>
        <td class="num">${App.money(inv.faceValue)}<br><small class="muted">${
          inv.status === 'repaid' ? 'received' : inv.status === 'defaulted' ? 'overdue' : 'due'}</small></td>
        <td>${App.date(inv.dueAt)}</td>
        <td>${App.badge(inv.status)}${inv.repaidLate ? ' <small class="muted">late</small>' : ''}</td>
        <td><div class="actions">${defaultable ? `<button class="secondary" data-i="${i}">Mark default</button>` : ''}</div></td></tr>`;
    }).join('');
    rows.querySelectorAll('button[data-i]').forEach((b) => { b.onclick = () => markDefault(portfolio[Number(b.dataset.i)], b); });
  }

  async function load() {
    [market, portfolio] = await Promise.all([
      marketNote ? Promise.resolve([]) : App.api('/invoices?view=market'),
      App.api('/invoices?view=financier'),
    ]);
    const contract = App.state.contracts.market;
    if (contract) {
      await Promise.all(portfolio.filter((i) => i.status === 'funded').map(async (inv) => {
        graceOf[inv.tokenId] = Number((await contract.methods.listings(inv.tokenId).call()).gracePeriod);
      }));
    }
    renderMarket();
    renderPortfolio();
  }

  await load();
});
