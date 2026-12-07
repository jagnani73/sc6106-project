/* global App */
App.start(async () => {
  const root = document.getElementById('onboard');
  const { me, config } = App.state;
  const e = App.escape;
  const sentence = (text) => e(String(text || '').trim().replace(/\.+$/, '')) + '.';

  if (!me) {
    root.innerHTML = `<article><h3>Step 1 of 2: connect your wallet</h3>
      <p>Use your wallet on ${e(config.networkName || 'the test network')}. You will sign a message to prove you own the
      wallet. Signing costs no gas.</p><button id="go">Connect and sign in</button></article>`;
    document.getElementById('go').onclick = (ev) => App.action(ev.target, async () => {
      await App.signIn();
      window.location.reload();
    });
    return;
  }

  const c = me.company;
  if (c && c.status === 'verified') {
    root.innerHTML = `<article><h3>${e(c.name)} is verified</h3>
      <p>UEN ${e(c.uen || '–')} is linked to ${App.short(c.wallet)}${c.verifyTx ? ` in transaction ${App.txLink(c.verifyTx)}` : ''}.
      ${c.financier ? 'It is a financier, so it can fund listed invoices.' : 'It can issue and pay invoices. It is not a financier.'}</p>
      <div class="actions"><a role="button" href="/supplier">Supplier</a><a role="button" href="/buyer">Buyer</a>
      <a role="button" href="/financier">Financier</a></div></article>`;
    return;
  }
  if (c && c.status === 'suspended') {
    root.innerHTML = `<article><h3>${e(c.name)} is suspended</h3><p>Contact the platform verifier.</p></article>`;
    return;
  }
  if (!c && me.isAdmin) {
    root.innerHTML = `<article><h3>You are signed in as the platform verifier</h3>
      <p>The verifier does not need a company. <a href="/admin">Open the verifier page</a>.</p></article>`;
    return;
  }

  // A pending application is locked: the verifier registers the details it reviewed, so they must not change
  // during the review. To correct it, the verifier rejects it and the company applies again.
  const locked = c && c.status === 'pending';
  const statusNote = !c ? ''
    : locked
      ? `<p>Status: ${App.badge('pending')}. The verifier is reviewing these details, so they are locked. If something
        is wrong, ask the verifier to reject the application; you can then correct it and apply again.</p>`
      : `<p>Status: ${App.badge('rejected')}. Reason: ${sentence(c.reviewNote)} Correct the details and apply again.</p>`;

  root.innerHTML = `<article>
    <h3>${locked ? 'Application submitted' : 'Step 2 of 2: apply for verification'}</h3>
    ${statusNote}
    <form id="apply">
      <fieldset ${locked ? 'disabled' : ''}>
        <label>Registered company name <input name="name" required maxlength="200" value="${e(c?.name || '')}"></label>
        <label>UEN <input name="uen" required pattern="[0-9]{8,9}[A-Za-z]|[TSRtsr][0-9]{2}[A-Za-z]{2}[0-9]{4}[A-Za-z]"
          placeholder="e.g. 201912345A" value="${e(c?.uen || '')}"
          title="A Singapore Unique Entity Number in one of three formats: 8 digits and a letter (12345678A), 9 digits and a letter (201912345A), or T, S or R, 2 digits, 2 letters, 4 digits and a letter (T09LL0001B)"></label>
        <label>Contact email <input name="email" type="email" required value="${e(c?.email || '')}"></label>
        <label><input type="checkbox" name="financier" ${c?.financier ? 'checked' : ''}>
          We fund invoices (bank or licensed financier). Only financiers can see listed invoices and fund them.</label>
      </fieldset>
      <p class="form-error" id="apply-error" role="alert"></p>
      ${locked ? '' : `<button type="submit">${c ? 'Apply again' : 'Submit application'}</button>`}
    </form></article>`;

  if (locked) return;
  document.getElementById('apply').onsubmit = (ev) => {
    ev.preventDefault();
    const form = new FormData(ev.target);
    const body = { name: form.get('name'), uen: form.get('uen'), email: form.get('email'), financier: form.get('financier') === 'on' };
    App.action(ev.submitter, async () => {
      await App.api('/companies', { method: 'POST', body });
      App.toast('Application submitted.', 'ok');
      setTimeout(() => window.location.reload(), 800);
    }, document.getElementById('apply-error'));
  };
});
