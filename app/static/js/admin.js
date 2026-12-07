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
  const { registry, market } = App.state.contracts;

  // ---------------------------------------------------------------- deployment checks and settings

  const SYNC_ACTIONS = '<div class="section-actions"><button id="force-sync" class="secondary outline">Sync events now</button></div>';

  function bindSync() {
    const syncBtn = document.getElementById('force-sync');
    syncBtn.onclick = () => App.action(syncBtn, async () => {
      const r = await App.api('/sync', { method: 'POST', body: { force: true } });
      const events = `${r.applied} new ${r.applied === 1 ? 'event' : 'events'}`;
      if (r.behind > 0) {
        // One sync scans a limited number of blocks. The rest waits for the next sync.
        App.toast(`Synced to block ${r.lastBlock} (${events}). ${r.behind} more ${r.behind === 1 ? 'block is' : 'blocks are'} `
          + 'left to scan. Click "Sync events now" again.', 'warn');
      } else {
        // The scan stays below the head; transactions sent from this app are indexed at once anyway.
        const waiting = r.latestBlock - r.safeBlock;
        App.toast(`The index is up to date to block ${r.lastBlock} (${events}).`
          + (waiting > 0 ? ` Blocks after ${r.safeBlock} wait for ${waiting} confirmations before they are indexed.` : ''), 'ok');
      }
      await loadAll(); // also redraws the failed-event warning
    });
  }

  // Chain events whose handler fails (failedEvents in GET /api/stats). The warning shows only above 0.
  async function loadFailedEvents() {
    const count = Number((await App.api('/stats')).failedEvents) || 0;
    const el = document.getElementById('failed-events');
    el.textContent = count > 0
      ? `${count} indexed chain ${count === 1 ? 'event fails' : 'events fail'} to apply, so some invoices or companies `
        + 'may show an old state. Each sync retries them. Check the server log for the cause.'
      : '';
    el.hidden = count === 0;
  }

  // The checks and settings are contract reads. They never open a wallet window: when the wallet is not ready
  // (locked, or on another network), a button asks for it.
  async function loadChain() {
    if (await App.readContracts()) {
      await Promise.all([loadChecks(), loadSettings()]);
      return;
    }
    const checks = document.getElementById('checks');
    const settings = document.getElementById('settings');
    checks.innerHTML = `<article>Connect your wallet on ${e(config.networkName)} to see the deployment checks and the market settings.
      <div class="actions"><button type="button" id="chain-connect">Connect wallet</button></div></article>${SYNC_ACTIONS}`;
    settings.innerHTML = '<p class="muted">Connect your wallet above to see the market settings.</p>';
    [checks, settings].forEach((el) => el.removeAttribute('aria-busy'));
    bindSync();
    const connectBtn = document.getElementById('chain-connect');
    connectBtn.onclick = () => App.action(connectBtn, async () => {
      await App.wallet();
      await loadChain();
    });
  }

  async function loadChecks() {
    const [linkedMarket, verifierRole, adminRole, pauserRole] = await Promise.all([
      registry.methods.market().call(), registry.methods.VERIFIER_ROLE().call(), market.methods.DEFAULT_ADMIN_ROLE().call(),
      market.methods.PAUSER_ROLE().call(),
    ]);
    const [iAmVerifier, iAmMarketAdmin, iAmPauser] = await Promise.all([
      registry.methods.hasRole(verifierRole, me.wallet).call(),
      market.methods.hasRole(adminRole, me.wallet).call(),
      market.methods.hasRole(pauserRole, me.wallet).call(), // pause() and unpause() need it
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
        <tr><td>Signed-in wallet has VERIFIER_ROLE</td><td>${tick(iAmVerifier)}</td><td></td></tr>
        <tr><td>Signed-in wallet is market admin</td><td>${tick(iAmMarketAdmin)}</td><td></td></tr>
        <tr><td>Signed-in wallet has PAUSER_ROLE</td><td>${tick(iAmPauser)}</td><td></td></tr>
        <tr><td>Contracts</td><td colspan="2">
          Registry ${App.addressLink(config.contracts.InvoiceRegistry)} ·
          Market ${App.addressLink(config.contracts.InvoiceMarket)} ·
          tSGD ${App.addressLink(config.contracts.TestSGD)}</td></tr>
      </tbody></table></div>
      ${SYNC_ACTIONS}`;
    document.getElementById('checks').removeAttribute('aria-busy');
    const link = document.getElementById('set-market');
    if (link) {
      link.onclick = () => App.action(link, async () => {
        const ok = await App.confirmAction(
          `Link the registry to the market contract ${market.options.address}? This works only once. `
          + 'It cannot be changed or undone later.',
          'Link market',
        );
        if (!ok) return;
        await App.send('Link market', registry.methods.setMarket(market.options.address));
        await loadChecks();
      });
    }
    bindSync();
  }

  // Seconds in hours, or in days from one day up, with at most 2 decimals.
  function duration(seconds) {
    const round = (v) => Number(v.toFixed(2)).toLocaleString('en-SG');
    return seconds >= 86400 ? `${round(seconds / 86400)} ${seconds === 86400 ? 'day' : 'days'}`
      : `${round(seconds / 3600)} ${seconds === 3600 ? 'hour' : 'hours'}`;
  }

  async function loadSettings() {
    const [feeBps, treasury, grace, paused] = await Promise.all([
      market.methods.feeBps().call(), market.methods.treasury().call(), market.methods.gracePeriod().call(), market.methods.paused().call(),
    ]);
    const graceSeconds = Number(grace);
    const el = document.getElementById('settings');
    el.innerHTML = `
      <form id="fee-form" class="grid">
        <label>Platform fee for new listings (basis points, 500 at most) <input name="fee" type="text" inputmode="numeric" value="${Number(feeBps)}"></label>
        <label>Treasury wallet <input name="treasury" value="${e(treasury)}"></label>
        <label>&nbsp;<button type="submit">Update fee</button></label>
      </form>
      <form id="grace-form" class="grid">
        <label>Grace period before default, for new listings (hours, 720 at most). Now ${duration(graceSeconds)}.
          <input name="hours" type="text" inputmode="decimal" value="${Number((graceSeconds / 3600).toFixed(2))}"></label>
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
        const treasuryWallet = f.treasury.value.trim();
        if (!new Web3().utils.isAddress(treasuryWallet)) throw new Error('Enter a valid treasury wallet address (0x followed by 40 hex characters).');
        await App.send('Update fee', market.methods.setFee(fee, treasuryWallet));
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
      if (!paused && !(await App.confirmAction(
        'Pause the market? Suppliers cannot list invoices and financiers cannot fund them until you unpause it. '
        + 'Delisting, cancelling, repayments and defaults still work.',
        'Pause market',
      ))) return;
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
    pendingRows.innerHTML = pending.length ? pending.map((c, i) => `<tr data-key="${e(c.wallet)}">
        <td>${e(c.name)}<br>${role(c)} <small class="muted">requested</small></td>
        <td class="mono nowrap">${e(c.uen)}${claims[c.uenHash] > 1 ? '<br><span class="badge rejected">claimed by several wallets</span>' : ''}</td>
        <td>${e(c.email)}</td>
        <td class="nowrap">${App.addressLink(c.wallet)}</td><td class="nowrap">${App.date(c.appliedAt)}</td>
        <td><div class="actions"><button data-i="${i}" data-kind="verify">Verify on-chain</button>
          <button class="secondary outline" data-i="${i}" data-kind="reject">Reject</button></div></td></tr>`).join('')
      : '<tr><td colspan="6" class="empty">No pending applications.</td></tr>';
    pendingRows.querySelectorAll('button').forEach((b) => {
      const c = pending[Number(b.dataset.i)];
      b.onclick = () => {
        if (b.dataset.kind === 'reject') {
          rejecting = c;
          rejectDialog.dataset.key = c.wallet; // the row's key: App.action holds this row while the rejection runs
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
    companyRows.innerHTML = others.length ? others.map((c, i) => `<tr data-key="${e(c.wallet)}">
        <td>${e(c.name)}<br>${role(c)}</td><td class="mono nowrap">${e(c.uen || '–')}</td><td class="nowrap">${App.addressLink(c.wallet)}</td><td>${App.badge(c.status)}</td>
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
          // The contracts check the active flag only in createInvoice, listInvoice and fundInvoice. Every other
          // invoice action stays open, and the API still lets the company delete its own drafts.
          if (!active && !(await App.confirmAction(
            `Suspend ${c.name}? Until you restore it, it cannot register, list or fund invoices. Nobody can register `
            + 'an invoice with it as the buyer, or list or fund an invoice where it is the supplier or the buyer. '
            + 'It can still confirm, reject, cancel and delist invoices, repay, mark defaults and delete its drafts.',
            'Suspend'))) return;
          await App.send(active ? 'Restore company' : 'Suspend company', registry.methods.setCompanyActive(c.wallet, active));
        }
        await loadCompanies();
      });
    });

    // Rejected applications, with the reason, so a verifier can see what happened to each one.
    const rejected = companies.filter((c) => c.status === 'rejected');
    document.getElementById('rejected-rows').innerHTML = rejected.length ? rejected.map((c) => `<tr>
        <td>${e(c.name)}</td><td class="mono nowrap">${e(c.uen || '–')}</td><td class="nowrap">${App.addressLink(c.wallet)}</td>
        <td>${e(c.reviewNote || '–')}</td></tr>`).join('')
      : '<tr><td colspan="4" class="empty">No rejected applications.</td></tr>';
  }

  async function loadInvoices() {
    const invoices = await App.api('/invoices?view=all');
    const rows = document.getElementById('invoice-rows');
    App.listLimitNote(rows, invoices);
    rows.innerHTML = invoices.length ? invoices.map((inv) => `<tr>
        <td><a href="${App.invoiceUrl(inv)}">${inv.tokenId ? `#${inv.tokenId}` : 'draft'}</a></td>
        <td>${App.party(inv.supplier)}</td><td>${App.party(inv.buyer)}</td>
        <td class="num">${App.money(inv.faceValue)}</td><td class="nowrap">${App.date(inv.dueAt)}</td><td>${App.badge(inv.status)}</td></tr>`).join('')
      : '<tr><td colspan="6" class="empty">No invoices yet.</td></tr>';
  }

  // The parts that come from the server's index. The checks and the settings are read from the contracts.
  async function loadIndexed() {
    await Promise.all([loadCompanies(), loadInvoices(), loadFailedEvents()]);
  }

  async function loadAll() {
    await Promise.all([loadChain(), loadIndexed()]);
  }

  App.onRefresh(loadIndexed);
  await loadAll();
});
