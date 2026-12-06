/* global App, Web3 */
App.start(async () => {
  const root = document.getElementById('admin');
  const { me, config } = App.state;
  const e = App.escape;
  root.hidden = false; // the skeleton stays hidden until the access check below has run
  if (!me || !me.isAdmin) {
    root.innerHTML = me
      ? '<article>Only the platform verifier can open this page. Sign out and sign in with the verifier wallet.</article>'
      : '<article>Connect the verifier wallet and sign in to open this page.</article>';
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
      <div class="overflow-auto"><table class="data"><tbody>
        <tr><td>Registry is linked to this market contract</td><td>${tick(marketLinked)}</td><td>${marketAction}</td></tr>
        <tr><td>Connected wallet has VERIFIER_ROLE</td><td>${tick(iAmVerifier)}</td><td></td></tr>
        <tr><td>Connected wallet is market admin</td><td>${tick(iAmMarketAdmin)}</td><td></td></tr>
        <tr><td>Contracts</td><td colspan="2">
          Registry ${App.addressLink(config.contracts.InvoiceRegistry)} ·
          Market ${App.addressLink(config.contracts.InvoiceMarket)} ·
          tSGD ${App.addressLink(config.contracts.TestSGD)}</td></tr>
      </tbody></table></div>
      <div class="section-actions"><button id="force-sync" class="secondary outline">Sync events now</button></div>`;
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
      // The scan stays a few blocks below the head; transactions sent from this app are indexed at once anyway.
      const gap = r.latestBlock - r.lastBlock;
      App.toast(`Synced to block ${r.lastBlock}. ${r.applied} new ${r.applied === 1 ? 'event' : 'events'}.`
        + (gap > 0 ? ` The newest ${gap} ${gap === 1 ? 'block waits' : 'blocks wait'} for confirmations.` : ''), 'ok');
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
        <label>Platform fee for new listings (basis points, 500 at most) <input name="fee" type="text" inputmode="numeric" value="${Number(feeBps)}"></label>
        <label>Treasury wallet <input name="treasury" value="${e(treasury)}"></label>
        <label>&nbsp;<button type="submit">Update fee</button></label>
      </form>
      <form id="grace-form" class="grid">
        <label>Grace period before default, for new listings (hours, 720 at most) <input name="hours" type="text" inputmode="decimal" value="${Number(grace) / 3600}"></label>
        <label>&nbsp;<button type="submit">Update grace period</button></label>
        <label>Market is ${paused ? '<strong>paused</strong>' : 'open'}
          <button type="button" id="pause-btn" class="${paused ? '' : 'secondary'}">${paused ? 'Unpause' : 'Pause new listings and funding'}</button></label>
      </form>`;
    el.removeAttribute('aria-busy');
    document.getElementById('fee-form').onsubmit = (ev) => {
      ev.preventDefault();
      const f = ev.target;
      App.action(ev.submitter, async () => {
        // An empty field would otherwise become 0 bps.
        const raw = f.fee.value.trim();
        const fee = Number(raw);
        if (raw === '' || !Number.isInteger(fee) || fee < 0 || fee > 500) {
          throw new Error('Enter the fee as a whole number of basis points from 0 to 500 (100 bps = 1%).');
        }
        const treasury = f.treasury.value.trim();
        if (!new Web3().utils.isAddress(treasury)) throw new Error('Enter a valid treasury wallet address (0x followed by 40 hex characters).');
        await App.send('Update fee', market.methods.setFee(fee, treasury));
        await loadSettings();
      });
    };
    document.getElementById('grace-form').onsubmit = (ev) => {
      ev.preventDefault();
      App.action(ev.submitter, async () => {
        const raw = ev.target.hours.value.trim();
        const hours = Number(raw);
        if (raw === '' || !Number.isFinite(hours) || hours < 0 || hours > 720) {
          throw new Error('Enter the grace period in hours, from 0 to 720.');
        }
        await App.send('Update grace period', market.methods.setGracePeriod(Math.round(hours * 3600)));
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
          document.getElementById('reject-company').textContent = `${c.name} (UEN ${c.uen}, ${App.short(c.wallet)})`;
          rejectDialog.showModal();
          return;
        }
        App.action(b, async () => {
          const rivals = pending.filter((p) => p.uenHash === c.uenHash && p.wallet !== c.wallet).length;
          if (rivals && !(await App.confirmAction(
            `${rivals} other ${rivals === 1 ? 'wallet has' : 'wallets have'} applied with UEN ${c.uen}. `
            + `Verifying ${c.name} rejects ${rivals === 1 ? 'it' : 'them'} automatically. Continue?`, 'Verify'))) return;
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
          const question = c.financier
            ? `Remove the financier role from ${c.name}? It can no longer see listed invoices or fund them.`
            : `Make ${c.name} a financier? It will see listed invoices and their documents, and can fund them.`;
          if (!(await App.confirmAction(question, c.financier ? 'Remove role' : 'Make financier'))) return;
          await App.send(c.financier ? 'Remove financier role' : 'Grant financier role',
            registry.methods.setFinancier(c.wallet, !c.financier));
        } else {
          const active = c.status !== 'verified';
          if (!active && !(await App.confirmAction(
            `Suspend ${c.name}? It cannot register, list or fund invoices until you restore it. It can still repay.`,
            'Suspend'))) return;
          await App.send(active ? 'Restore company' : 'Suspend company', registry.methods.setCompanyActive(c.wallet, active));
        }
        await loadCompanies();
      });
    });

    // Rejected applications, with the reason, so a verifier can see what happened to each one.
    const rejected = companies.filter((c) => c.status === 'rejected');
    document.getElementById('rejected-rows').innerHTML = rejected.length ? rejected.map((c) => `<tr>
        <td>${e(c.name)}</td><td class="mono">${e(c.uen || '–')}</td><td>${App.addressLink(c.wallet)}</td>
        <td>${e(c.reviewNote || '–')}</td></tr>`).join('')
      : '<tr><td colspan="4" class="empty">No rejected applications.</td></tr>';
  }

  async function loadInvoices() {
    const invoices = await App.api('/invoices?view=all');
    document.getElementById('invoice-rows').innerHTML = invoices.length ? invoices.map((inv) => `<tr>
        <td><a href="${App.invoiceUrl(inv)}">${inv.tokenId ? `#${inv.tokenId}` : 'draft'}</a></td>
        <td>${App.party(inv.supplier)}</td><td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}</td><td>${App.date(inv.dueAt)}</td><td>${App.badge(inv.status)}</td></tr>`).join('')
      : '<tr><td colspan="6" class="empty">No invoices yet.</td></tr>';
  }

  async function loadAll() {
    await Promise.all([loadChecks(), loadSettings(), loadCompanies(), loadInvoices()]);
  }

  await loadAll();
});
