/* global App */
App.start(async () => {
  const el = document.getElementById('stats');
  const s = await App.api('/stats');
  const hours = (v) => (v === null ? '–' : `${Number(v).toFixed(1)} h`);
  const days = (v) => (v === null ? '–' : `${Number(v).toFixed(1)} days`);
  const tiles = [
    ['Invoices registered', s.invoicesRegistered],
    ['Invoices financed', s.financedCount],
    ['Volume financed', App.money(s.financedVolume)],
    ['Average discount', App.pct(s.avgDiscountPct)],
    ['Average financier yield (APR)', App.pct(s.avgYieldApr)],
    ['Cash received before due date', days(s.avgDaysPaidEarly)],
    ['Time from listing to funding', hours(s.avgHoursListedToFunded)],
    ['Time for buyer confirmation', hours(s.avgHoursToConfirm)],
    ['Repayment rate', App.pct(s.repaymentRatePct)],
    ['Double-financing attempts blocked', s.duplicateAttemptsBlocked],
    ['Verified companies', s.verifiedCompanies],
  ];
  el.innerHTML = tiles
    .map(([label, value]) => `<div class="stat"><span class="value">${App.escape(value)}</span><span class="label">${label}</span></div>`)
    .join('');
  el.removeAttribute('aria-busy');
});
