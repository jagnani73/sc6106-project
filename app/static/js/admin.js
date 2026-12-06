/* global App */
App.start(async () => {
  const root = document.getElementById('admin');
  const { me, config } = App.state;
  const e = App.escape;
  if (!me || !me.isAdmin) {
    root.innerHTML = '<article>Only the platform verifier can open this page. Sign in with a wallet listed in ADMIN_WALLETS.</article>';
    return;
  }
  if (!config.configured) {
    root.innerHTML = '<article>Deploy the contracts and add deployments/sepolia.json first. See docs/deployment.md.</article>';
    return;
  }
  await App.connect();
  const { registry, market } = App.state.contracts;

  // ---------------------------------------------------------------- deployment checks and settings

  async function loadChecks() {
    const [linkedMarket, verifierRole, adminRole] = await Promise.all([
      registry.methods.market().call(), registry.methods.VERIFIER_ROLE().call(), market.methods.DEFAULT_ADMIN_ROLE().call(),
    ]);
    const [iAmVerifier, iAmMarketAdmin] = await Promise.all([
      registry.methods.hasRole(verifierRole, App.state.account).call(),
      market.methods.hasRole(adminRole, App.state.account).call(),
    ]);
    const unset = /^0x0{40}$/i.test(linkedMarket);
    const marketLinked = linkedMarket.toLowerCase() === market.options.address.toLowerCase();
    const tick = (ok) => (ok ? '<span class="badge verified">yes</span>' : '<span class="badge rejected">no</span>');
    // setMarket works once. If the registry points elsewhere, this deployment cannot be fixed: redeploy.
    const marketAction = marketLinked ? ''
      : unset ? '<button id="set-market">Link market (one time)</button>'
        : `Linked to ${App.addressLink(linkedMarket)}. Redeploy the registry.`;
    document.getElementById('checks').innerHTML = `
      <table class="data"><tbody>
        <tr><td>Registry is linked to this market contract</td><td>${tick(marketLinked)}</td><td>${marketAction}</td></tr>
        <tr><td>Connected wallet has VERIFIER_ROLE</td><td>${tick(iAmVerifier)}</td><td></td></tr>
        <tr><td>Connected wallet is market admin</td><td>${tick(iAmMarketAdmin)}</td><td></td></tr>
        <tr><td>Contracts</td><td colspan="2">
          Registry ${App.addressLink(config.contracts.InvoiceRegistry)} ·
          Market ${App.addressLink(config.contracts.InvoiceMarket)} ·
          tSGD ${App.addressLink(config.contracts.TestSGD)}</td></tr>
      </tbody></table>
      <button id="force-sync" class="secondary outline">Sync events now</button>`;
    document.getElementById('checks').removeAttribute('aria-busy');
    const link = document.getElementById('set-market');
    if (link) {
      link.onclick = () => App.action(link, async () => {
        await App.send('Link market', registry.methods.setMarket(market.options.address));
        await loadChecks();
      });
    }
    const syncBtn = document.getElementById('force-sync');
    syncBtn.onclick = () => App.action(syncBtn, async () => {
      const r = await App.api('/sync', { method: 'POST', body: { force: true } });
      App.toast(`Synced to block ${r.lastBlock}. ${r.applied} new events.`, 'ok');
      await loadAll();
    });
  }

  async function loadSettings() {
    const [feeBps, treasury, grace, paused] = await Promise.all([
      market.methods.feeBps().call(), market.methods.treasury().call(), market.methods.gracePeriod().call(), market.methods.paused().call(),
    ]);
    const el = document.getElementById('settings');
    el.innerHTML = `
      <form id="fee-form" class="grid">
        <label>Platform fee for new listings (basis points, 500 at most) <input name="fee" type="number" min="0" max="500" value="${Number(feeBps)}"></label>
        <label>Treasury wallet <input name="treasury" value="${e(treasury)}"></label>
        <label>&nbsp;<button type="submit">Update fee</button></label>
      </form>
      <form id="grace-form" class="grid">
        <label>Grace period before default, for new listings (hours, 720 at most) <input name="hours" type="number" min="0" max="720" step="0.25" value="${Number(grace) / 3600}"></label>
        <label>&nbsp;<button type="submit">Update grace period</button></label>
        <label>Market is ${paused ? '<strong>paused</strong>' : 'open'}
          <button type="button" id="pause-btn" class="${paused ? '' : 'secondary'}">${paused ? 'Unpause' : 'Pause new listings and funding'}</button></label>
      </form>`;
    el.removeAttribute('aria-busy');
    document.getElementById('fee-form').onsubmit = (ev) => {
      ev.preventDefault();
      const f = ev.target;
      App.action(ev.submitter, async () => {
        await App.send('Update fee', market.methods.setFee(Number(f.fee.value), f.treasury.value.trim()));
        await loadSettings();
      });
    };
    document.getElementById('grace-form').onsubmit = (ev) => {
      ev.preventDefault();
      App.action(ev.submitter, async () => {
        await App.send('Update grace period', market.methods.setGracePeriod(Math.round(Number(ev.target.hours.value) * 3600)));
        await loadSettings();
      });
    };
    const pauseBtn = document.getElementById('pause-btn');
    pauseBtn.onclick = () => App.action(pauseBtn, async () => {
      await App.send(paused ? 'Unpause market' : 'Pause market', paused ? market.methods.unpause() : market.methods.pause());
      await loadSettings();
    });
  }

  // ---------------------------------------------------------------- companies

  const rejectDialog = document.getElementById('reject-dialog');
  const rejectForm = document.getElementById('reject-form');
  let rejecting = null;
  document.getElementById('reject-cancel').onclick = () => rejectDialog.close();
  rejectForm.onsubmit = (ev) => {
    ev.preventDefault();
    App.action(ev.submitter, async () => {
      await App.api(`/companies/${rejecting.wallet}/reject`, { method: 'POST', body: { note: rejectForm.note.value } });
      rejectDialog.close();
      await loadCompanies();
    });
  };

  async function loadCompanies() {
    const companies = await App.api('/companies');
    const pending = companies.filter((c) => c.status === 'pending');
    const others = companies.filter((c) => ['verified', 'suspended'].includes(c.status));

    // Several wallets may claim one UEN. Verifying one rejects the others, so flag the conflict.
    const claims = {};
    pending.forEach((c) => { claims[c.uenHash] = (claims[c.uenHash] || 0) + 1; });
    const pendingRows = document.getElementById('pending-rows');
    const role = (c) => (c.financier ? '<span class="badge listed">financier</span>' : '<span class="badge">business</span>');
    pendingRows.innerHTML = pending.length ? pending.map((c, i) => `<tr>
        <td>${e(c.name)}<br>${role(c)} <small class="muted">requested</small></td>
        <td class="mono">${e(c.uen)}${claims[c.uenHash] > 1 ? '<br><span class="badge rejected">claimed by several wallets</span>' : ''}</td>
        <td>${e(c.email)}</td>
        <td>${App.addressLink(c.wallet)}</td><td>${App.date(c.appliedAt)}</td>
        <td><div class="actions"><button data-i="${i}" data-kind="verify">Verify on-chain</button>
          <button class="secondary outline" data-i="${i}" data-kind="reject">Reject</button></div></td></tr>`).join('')
      : '<tr><td colspan="6" class="empty">No pending applications.</td></tr>';
    pendingRows.querySelectorAll('button').forEach((b) => {
      const c = pending[Number(b.dataset.i)];
      b.onclick = () => {
        if (b.dataset.kind === 'reject') {
          rejecting = c;
          rejectForm.reset();
          rejectDialog.showModal();
          return;
        }
        App.action(b, async () => {
          await App.send('Verify company', registry.methods.registerCompany(c.wallet, c.uenHash, c.name, c.financier));
          await loadCompanies();
        });
      };
    });

    const companyRows = document.getElementById('company-rows');
    companyRows.innerHTML = others.length ? others.map((c, i) => `<tr>
        <td>${e(c.name)}<br>${role(c)}</td><td class="mono">${e(c.uen || '–')}</td><td>${App.addressLink(c.wallet)}</td><td>${App.badge(c.status)}</td>
        <td><div class="actions">
          <button class="secondary outline" data-i="${i}" data-kind="status">${c.status === 'verified' ? 'Suspend' : 'Restore'}</button>
          <button class="secondary outline" data-i="${i}" data-kind="role">${c.financier ? 'Remove financier role' : 'Make financier'}</button>
        </div></td></tr>`).join('')
      : '<tr><td colspan="5" class="empty">No verified companies yet.</td></tr>';
    companyRows.querySelectorAll('button').forEach((b) => {
      const c = others[Number(b.dataset.i)];
      b.onclick = () => App.action(b, async () => {
        if (b.dataset.kind === 'role') {
          await App.send(c.financier ? 'Remove financier role' : 'Grant financier role',
            registry.methods.setFinancier(c.wallet, !c.financier));
        } else {
          const active = c.status !== 'verified';
          await App.send(active ? 'Restore company' : 'Suspend company', registry.methods.setCompanyActive(c.wallet, active));
        }
        await loadCompanies();
      });
    });
  }

  async function loadInvoices() {
    const invoices = await App.api('/invoices?view=all');
    document.getElementById('invoice-rows').innerHTML = invoices.length ? invoices.map((inv) => `<tr>
        <td><a href="/invoices/${inv.id}">${inv.tokenId ? `#${inv.tokenId}` : 'draft'}</a></td>
        <td>${App.party(inv.supplier)}</td><td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}</td><td>${App.date(inv.dueAt)}</td><td>${App.badge(inv.status)}</td></tr>`).join('')
      : '<tr><td colspan="6" class="empty">No invoices yet.</td></tr>';
  }

  async function loadAll() {
    await Promise.all([loadChecks(), loadSettings(), loadCompanies(), loadInvoices()]);
  }

  await loadAll();
});
