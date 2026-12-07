/* global App */
App.start(async () => {
  if (!App.requireVerified(document.getElementById('buyer'), true)) return;
  const e = App.escape;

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
      await App.wallet();
      const { registry, market } = App.state.contracts;
      // Exact amounts: an invoice registered outside the app can have up to 18 decimals.
      const faceValue = App.exactMoney(App.toWei(inv.faceValue));
      if (kind === 'confirm') {
        const ok = await App.confirmAction(
          `Confirm invoice ${inv.invoiceNumber || `#${inv.tokenId}`} from ${inv.supplier.name || 'this supplier'}? `
          + `This records on-chain that you owe ${faceValue}, due ${App.dateTime(inv.dueAt)}. It cannot be undone.`
          + (inv.hasDocument ? '' : ' No document is stored, so check this debt with the supplier first.'),
          'Confirm invoice',
        );
        if (!ok) return;
        await App.send('Confirm invoice', registry.methods.confirmInvoice(inv.tokenId));
      } else if (kind === 'reject') {
        const ok = await App.confirmAction(
          `Reject invoice ${inv.invoiceNumber || `#${inv.tokenId}`} from ${inv.supplier.name || 'this supplier'}? `
          + 'It cannot be financed. The supplier sees it as rejected and must register a corrected invoice.',
          'Reject invoice',
        );
        if (!ok) return;
        await App.send('Reject invoice', registry.methods.rejectInvoice(inv.tokenId));
      } else if (kind === 'repay') {
        const holder = inv.financier ? inv.financier.name || App.short(inv.financier.wallet) : 'the holder of the invoice token';
        const review = `Repay invoice #${inv.tokenId}? You pay ${faceValue} to ${holder}. There is no fee.`;
        if (!(await App.sendPayment('Repay invoice', market.methods.repayInvoice(inv.tokenId), App.toWei(inv.faceValue), review))) return;
        await App.refreshBalance();
      }
      await load();
    });
  }

  async function load() {
    const invoices = await App.api('/invoices?view=buyer');
    // The contract marks a repayment late against chain time, which can differ from the browser clock.
    const now = await App.chainNow();
    // Payables are debts the buyer has confirmed. Pending invoices are claims it has not accepted yet.
    const sum = (list) => list.reduce((total, i) => total + Number(i.faceValue), 0);
    const owed = invoices.filter((i) => ['confirmed', 'listed', 'funded', 'defaulted'].includes(i.status));
    const pending = invoices.filter((i) => i.status === 'pending');
    document.getElementById('summary').innerHTML = `
      <div class="stat"><span class="value">${App.money(sum(owed))}</span><span class="label">Confirmed payables</span></div>
      <div class="stat"><span class="value">${pending.length}</span><span class="label">Waiting for your confirmation (${App.money(sum(pending))})</span></div>`;

    const rows = document.getElementById('rows');
    App.listLimitNote(rows, invoices);
    if (!invoices.length) {
      rows.innerHTML = '<tr><td colspan="7" class="empty">No invoices billed to you yet.</td></tr>';
      return;
    }
    rows.innerHTML = invoices.map((inv, i) => {
      const overdue = App.overdue(inv, now);
      // An invoice registered outside the app has no stored number or document to check. The registry only
      // catches exact duplicates, so the buyer's confirmation is the last check against a re-numbered copy.
      const unverifiable = inv.status === 'pending' && !inv.hasDocument;
      // The registry lets the buyer confirm after the due date, but the market never lists a past-due invoice.
      const lateConfirm = inv.status === 'pending' && App.pastDue(inv, now);
      // Without a stored document, "View document" would open an error page.
      const actions = (ACTIONS[inv.status] || []).filter(([, kind]) => !(kind === 'doc' && !inv.hasDocument));
      const buttons = actions
        .map(([label, kind, cls]) => {
          const text = unverifiable && kind === 'confirm' ? 'Confirm without a document' : label;
          const style = unverifiable && kind === 'confirm' ? 'secondary' : (cls || '');
          return `<button class="${style}" data-i="${i}" data-kind="${kind}">${text}</button>`;
        }).join('')
        + (unverifiable ? '<small class="muted">No document is stored. Check this debt with the supplier first.</small>' : '')
        + (lateConfirm ? '<small class="muted">Past due: confirming still records the debt, but the invoice can no longer be financed.</small>' : '');
      const due = ['funded', 'defaulted'].includes(inv.status);
      const payee = inv.financier ? e(inv.financier.name || App.short(inv.financier.wallet)) : '';
      const payTo = !inv.financier ? ''
        : due ? `<small class="muted">pay to ${payee}</small>`
          : inv.status === 'repaid' ? `<small class="muted">paid to ${payee}</small>` : '';
      return `<tr data-key="${inv.id}">
        <td><a href="${App.invoiceUrl(inv)}">#${inv.tokenId}</a></td>
        <td class="nowrap">${e(inv.invoiceNumber || '–')}</td>
        <td>${App.party(inv.supplier)}</td>
        <td class="num">${App.money(inv.faceValue)}</td>
        <td class="nowrap">${App.date(inv.dueAt)}${overdue ? '<br><span class="badge defaulted">overdue</span>' : ''}</td>
        <td>${App.badge(inv.status)}</td>
        <td><div class="actions">${buttons}${payTo}</div></td></tr>`;
    }).join('');
    // Each button keeps the invoice it was drawn for, so a later reload of the list cannot point it at another one.
    rows.querySelectorAll('button[data-kind]').forEach((b) => {
      const inv = invoices[Number(b.dataset.i)];
      b.onclick = () => runAction(b.dataset.kind, inv, b);
    });
  }

  App.onRefresh(load);
  await load();
});
