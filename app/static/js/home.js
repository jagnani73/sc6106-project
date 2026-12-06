/* global App */
App.start(async () => {
  const el = document.getElementById('stats');
  // Short durations read better in minutes: 0.04 h would otherwise show as "0.0 h".
  const hours = (v) => (v === null ? '–' : Number(v) < 1 ? `${Math.round(Number(v) * 60)} min` : `${Number(v).toFixed(1)} h`);
  const days = (v) => (v === null ? '–' : `${Number(v).toFixed(1)} days`);

  async function load() {
    const s = await App.api('/stats');
    const tiles = [
      ['Invoices registered', s.invoicesRegistered],
      ['Invoices financed', s.financedCount],
      ['Volume financed', App.money(s.financedVolume)],
      ['Average discount', App.pct(s.avgDiscountPct)],
      ['Average financier yield (APR)', App.apr(s.avgYieldApr)],
      ['Cash received before due date', days(s.avgDaysPaidEarly)],
      ['Time from listing to funding', hours(s.avgHoursListedToFunded)],
      ['Time for buyer confirmation', hours(s.avgHoursToConfirm)],
      ['Repayment rate', App.pct(s.repaymentRatePct)],
      ['Duplicate invoices blocked (distinct)', s.duplicateAttemptsBlocked],
      ['Verified companies', s.verifiedCompanies],
    ];
    el.innerHTML = tiles
      .map(([label, value]) => `<div class="stat"><span class="value">${App.escape(value)}</span><span class="label">${label}</span></div>`)
      .join('');
    el.removeAttribute('aria-busy');
  }

  App.onRefresh(load); // the page-load sync may index new events after the first draw
  await load();
});
