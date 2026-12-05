const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const code = fs.readFileSync('static/marketing/source-links.js', 'utf8');
function run(source) {
  const links = ['/pricing/#plans', '/accounts/signup/?offer=test', '/clients/1/', 'https://other.example/'].map(path => ({href: new URL(path, 'https://nuviamy.com/').href}));
  const form = {action: 'https://nuviamy.com/founding-therapists/', children: [], appendChild(x) { this.children.push(x); }};
  const document = {currentScript: {dataset: {source}}, addEventListener(event, callback) {callback();},
    querySelectorAll(selector) { return selector === 'a[href]' ? links : [form]; }, createElement() {return {};}};
  vm.runInNewContext(code, {document, location: {href: 'https://nuviamy.com/', origin: 'https://nuviamy.com'}, URL});
  return {links, form};
}
const {links, form} = run('aws_showcase');
assert.equal(new URL(links[0].href).searchParams.get('utm_source'), 'aws_showcase');
assert.equal(new URL(links[0].href).hash, '#plans');
assert.equal(new URL(links[1].href).searchParams.get('offer'), 'test');
assert.equal(new URL(links[2].href).search, '');
assert.equal(new URL(links[3].href).search, '');
assert.equal(form.children[0].name, 'marketing_source');
assert.equal(form.children[0].value, 'aws_showcase');
assert.equal(run('private@example.test').form.children.length, 0);
console.log('Public channel propagation checks passed.');
function articleRun(article) {
  const links = ['/pricing/#plans', '/accounts/signup/', '/clients/1/', 'https://other.example/'].map(path => ({href: new URL(path, 'https://nuviamy.com/').href}));
  const form = {action: 'https://nuviamy.com/accounts/signup/', children: [], appendChild(x) { this.children.push(x); }};
  const document = {currentScript: {dataset: {source:'search',article}}, addEventListener(event, callback) {callback();},
    querySelectorAll(selector) { return selector === 'a[href]' ? links : [form]; }, createElement() {return {};}};
  vm.runInNewContext(code, {document, location: {href: 'https://nuviamy.com/',origin:'https://nuviamy.com'},URL});
  return {links,form};
}
const articleResult = articleRun('therapy-intake-checklist');
assert.equal(new URL(articleResult.links[0].href).searchParams.get('blog_article'),'therapy-intake-checklist');
assert.equal(new URL(articleResult.links[2].href).search,'');
assert.equal(new URL(articleResult.links[3].href).search,'');
assert.equal(articleResult.form.children.find(x=>x.name==='marketing_article').value,'therapy-intake-checklist');
assert.equal(new URL(articleRun('private@example.test').links[0].href).searchParams.has('blog_article'),false);
console.log('Article attribution remains limited to public links and constant identifiers.');
