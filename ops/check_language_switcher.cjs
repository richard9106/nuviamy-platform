const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/language-switcher.js', 'utf8');
const selectors = [0, 1].map(() => ({
  dataset: {}, listeners: [], submissions: 0,
  addEventListener(event, callback) {
    assert.equal(event, 'change');
    this.listeners.push(callback);
  },
}));
selectors.forEach(select => { select.form = {requestSubmit() { select.submissions++; }}; });
const context = {document: {querySelectorAll() { return selectors; }}};
vm.runInNewContext(source, context);
vm.runInNewContext(source, context); // The shared partial may appear twice on one page.
selectors.forEach(select => assert.equal(select.listeners.length, 1));
selectors[0].listeners[0]();
assert.equal(selectors[0].submissions, 1);
assert.equal(selectors[1].submissions, 0);
selectors[1].listeners[0]();
assert.equal(selectors[1].submissions, 1);
console.log('Language selectors automatically submit only their own form, once per change.');
