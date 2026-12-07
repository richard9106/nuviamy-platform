(() => {
  document.querySelectorAll('[data-practice-budget]').forEach(root => {
    const inputs = [...root.querySelectorAll('[data-budget]')];
    const fields = Object.fromEntries(inputs.map(input => [input.dataset.budget, input]));
    const results = [...root.querySelectorAll('[data-budget-result]')];
    const status = root.querySelector('[data-budget-status]');
    const usd = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
    const cents = value => Math.round(value * 100);
    const update = () => {
      const values = Object.fromEntries(inputs.map(input => [input.dataset.budget, Number(input.value)]));
      const invalid = inputs.some(input => !input.checkValidity() || !Number.isFinite(values[input.dataset.budget]));
      if (invalid || values.months < 1 || values.months > 24) {
        status.textContent = 'Check the input ranges. Use non-negative amounts and 1–24 months.';
        results.forEach(output => { output.textContent = '—'; });
        return;
      }
      status.textContent = 'Illustrative planning totals. Adjust the assumptions to your own practice.';
      const setup = cents(values.equipment) + cents(values.setup);
      const monthly = cents(values.space) + cents(values.software) + cents(values.operations);
      const margin = cents(values.collected) - cents(values.variable);
      const funding = setup + monthly * values.months + cents(values.buffer);
      const attended = values.bookings * values.attendance / 100 * 52 / 12;
      const totals = {
        setup: usd.format(setup / 100),
        monthly: usd.format(monthly / 100),
        funding: usd.format(funding / 100),
        breakEven: margin > 0 ? String(Math.ceil(monthly / margin)) : 'Enter collections above variable cost',
        contribution: usd.format((attended * margin - monthly) / 100),
      };
      results.forEach(output => { output.textContent = totals[output.dataset.budgetResult]; });
    };
    inputs.forEach(input => input.addEventListener('input', update));
    root.querySelector('[data-budget-example]').addEventListener('click', () => {
      const example = {equipment: 500, setup: 0, space: 600, software: 39, operations: 61,
        months: 3, buffer: 0, collected: 100, variable: 20, bookings: 10, attendance: 80};
      Object.entries(example).forEach(([name, value]) => { fields[name].value = String(value); });
      update();
    });
    root.querySelector('[data-budget-reset]').addEventListener('click', () => {
      inputs.forEach(input => { input.value = input.defaultValue; });
      update();
    });
    update();
  });
})();
