const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/marketing/practice-budget.js', 'utf8');
const defaults = {equipment: 0, setup: 0, space: 0, software: 0, operations: 0,
  months: 3, buffer: 0, collected: 0, variable: 0, bookings: 0, attendance: 100};
const fields = Object.fromEntries(Object.entries(defaults).map(([name,value]) => [name, {
  dataset: {budget: name}, value: String(value), defaultValue: String(value), valid: true,
  checkValidity() { return this.valid; }, addEventListener(event, callback) { this.update = callback; },
}]));
const outputs = Object.fromEntries(['setup','monthly','funding','breakEven','contribution'].map(name =>
  [name,{dataset:{budgetResult:name},textContent:''}]));
const buttons = Object.fromEntries(['example','reset'].map(name => [name,{addEventListener(event,callback) { this.click = callback; }}]));
const status = {textContent:''};
const root = {
  querySelectorAll(selector) { return selector === '[data-budget]' ? Object.values(fields) : Object.values(outputs); },
  querySelector(selector) {
    if (selector === '[data-budget-status]') return status;
    return selector === '[data-budget-example]' ? buttons.example : buttons.reset;
  },
};
vm.runInNewContext(source, {document:{querySelectorAll() { return [root]; }}, Intl,
  fetch() { throw new Error('Public budget amounts must not leave the browser.'); },
  localStorage:{setItem() { throw new Error('Amounts must not be stored.'); }},
});
assert.equal(outputs.funding.textContent, '$0.00');
assert.equal(outputs.breakEven.textContent, 'Enter collections above variable cost');
buttons.example.click();
assert.equal(outputs.setup.textContent, '$500.00');
assert.equal(outputs.monthly.textContent, '$700.00');
assert.equal(outputs.funding.textContent, '$2,600.00');
assert.equal(outputs.breakEven.textContent, '9');
assert.equal(outputs.contribution.textContent, '$2,073.33');
fields.months.value = '1'; fields.buffer.value = '100'; fields.months.update();
assert.equal(outputs.funding.textContent, '$1,300.00');
fields.attendance.value = '0'; fields.attendance.update();
assert.equal(outputs.contribution.textContent, '-$700.00');
fields.collected.value = '20'; fields.collected.update();
assert.equal(outputs.breakEven.textContent, 'Enter collections above variable cost');
fields.collected.value = '-1'; fields.collected.valid = false; fields.collected.update();
assert.equal(outputs.funding.textContent, '—');
assert.match(status.textContent, /Check/);
fields.collected.valid = true; fields.collected.value = 'Infinity'; fields.collected.update();
assert.equal(outputs.funding.textContent, '—');
buttons.reset.click();
assert.equal(outputs.funding.textContent, '$0.00');
assert.equal(fields.months.value, '3');
assert.equal(fields.attendance.value, '100');
console.log('Budget calculator: startup funding, attendance, zero margin, rounding, invalid input and reset passed.');
