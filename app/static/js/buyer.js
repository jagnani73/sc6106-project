/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('buyer'), true)) return;
  const e = App.escape;
  let invoices = [];

  const ACTIONS = {
    pending: [['View document', 'doc', 'secondary outline'], ['Confirm', 'confirm'], ['Reject', 'reject', 'secondary outline']],
    confirmed: [['View document', 'doc', 'secondary outline']],
    listed: [['View document', 'doc', 'secondary outline']],
    funded: [['Repay', 'repay']],
    defaulted: [['Repay', 'repay']],
  };

  async function runAction(kind, inv, button) {
    if (kind === 'doc') {
      window.open(`/api/invoices/${inv.id}/document`, '_blank', 'noopener');
      return;
    }
    await App.action(button, async () => {
      await App.connect();
      const { registry, market } = App.state.contracts;
      if (kind === 'confirm') {
        await App.send('Confirm invoice', registry.methods.confirmInvoice(inv.tokenId));
      } else if (kind === 'reject') {
        const ok = await App.confirmAction(
          `Reject invoice ${inv.invoiceNumber || `#${inv.tokenId}`} from ${inv.supplier.name || 'this supplier'}? `
          + 'It cannot be financed, and the supplier must register a corrected invoice. Tell the supplier why.',
          'Reject invoice',
        );
        if (!ok) return;
        await App.send('Reject invoice', registry.methods.rejectInvoice(inv.tokenId));
      } else if (kind === 'repay') {
        const amount = App.toWei(inv.faceValue);
        await App.ensureAllowance(amount);
        await App.send('Repay invoice', market.methods.repayInvoice(inv.tokenId));
        await App.refreshBalance();
      }
      await load();
    });
  }

  async function load() {
    invoices = await App.api('/invoices?view=buyer');
    // Payables are debts the buyer has confirmed. Pending invoices are claims it has not accepted yet.
    const sum = (list) => list.reduce((total, i) => total + Number(i.faceValue), 0);
    const owed = invoices.filter((i) => ['confirmed', 'listed', 'funded', 'defaulted'].includes(i.status));
    const pending = invoices.filter((i) => i.status === 'pending');
    document.getElementById('summary').innerHTML = `
      <div class="stat"><span class="value">${App.money(sum(owed))}</span><span class="label">Confirmed payables</span></div>
      <div class="stat"><span class="value">${pending.length}</span><span class="label">Waiting for your confirmation (${App.money(sum(pending))})</span></div>`;

    const rows = document.getElementById('rows');
    if (!invoices.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">No invoices billed to you yet.</td></tr>';
      return;
    }
    rows.innerHTML = invoices.map((inv, i) => {
      const overdue = ['funded', 'defaulted'].includes(inv.status) && Date.parse(inv.dueAt) < Date.now();
      // An invoice registered outside the app has no stored number or document to check. The registry only
      // catches exact duplicates, so the buyer's confirmation is the last check against a re-numbered copy.
      const unverifiable = inv.status === 'pending' && !inv.hasDocument;
      const actions = (ACTIONS[inv.status] || []).filter(([, kind]) => !(unverifiable && kind === 'doc'));
      const buttons = actions
        .map(([label, kind, cls]) => {
          const text = unverifiable && kind === 'confirm' ? 'Confirm without a document' : label;
          const style = unverifiable && kind === 'confirm' ? 'secondary' : (cls || '');
          return `<button class="${style}" data-i="${i}" data-kind="${kind}">${text}</button>`;
        }).join('')
        + (unverifiable ? '<small class="muted">No document is stored. Check this debt with the supplier first.</small>' : '');
      const due = ['funded', 'defaulted'].includes(inv.status);
      const payee = inv.financier ? e(inv.financier.name || App.short(inv.financier.wallet)) : '';
      const payTo = !inv.financier ? ''
        : due ? `<small class="muted">pay to ${payee}</small>`
          : inv.status === 'repaid' ? `<small class="muted">paid to ${payee}</small>` : '';
      return `<tr>
        <td><a href="/invoices/${inv.id}">#${inv.tokenId}</a></td>
        <td>${e(inv.invoiceNumber || '–')}</td>
        <td>${App.party(inv.supplier)}</td>
        <td class="num">${App.money(inv.faceValue)}</td>
        <td>${App.date(inv.dueAt)}${overdue ? ' <span class="badge defaulted">overdue</span>' : ''}</td>
        <td>${App.badge(inv.status)}</td>
        <td><div class="actions">${buttons}${payTo}</div></td></tr>`;
    }).join('');
    rows.querySelectorAll('button[data-kind]').forEach((b) => {
      b.onclick = () => runAction(b.dataset.kind, invoices[Number(b.dataset.i)], b);
    });
  }

  await load();
});
