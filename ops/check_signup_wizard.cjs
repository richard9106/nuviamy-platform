const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/signup.js', 'utf8');
function element(extra = {}) {
  return {hidden: false, textContent: '', attrs: {}, events: {}, focused: false,
    classList: {toggle() {}}, addEventListener(name, fn) { this.events[name] = fn; },
    setAttribute(k,v) {this.attrs[k]=v;}, removeAttribute(k) {delete this.attrs[k];},
    focus() {this.focused = true;}, ...extra};
}
function setup(serverError = -1) {
  const fields = {};
  function input(name, value = '', required = true) {
    return fields[name] = element({name, value, required, dataset: {}, message: '', nativeValid: true,
      setCustomValidity(message) {this.message = message;},
      checkValidity() {return this.nativeValid && (!this.required || !!this.value) && !this.message;},
      closest() {return this.disclosure || null;}, reportValidity() {this.reported = true;}});
  }
  const groups = [
    [input('first_name','Jane'), input('last_name','Smith'), input('email','jane@example.com'), input('password1','UniquePassword9!'), input('password2','UniquePassword9!')],
    [input('practice_name','Test Practice'), input('practice_type','solo'), input('practice_email','',false)],
    [input('license_number','ABC'), input('license_state','CA')],
    [input('legal_name','Test Practice'), input('registered_address','Test address'), input('accept_terms','yes')],
  ];
  fields.password1.dataset.passwordMinimum = '8';
  const headings = groups.map(() => element());
  const errorDetails = {open: false};
  const error = {closest() {return errorDetails;}};
  const steps = groups.map((controls,i) => element({
    querySelector(s) {return s === 'h2' ? headings[i] : s === '.errorlist' && i === serverError ? error : null;},
    querySelectorAll(s) {return s === '.errorlist' ? i === serverError ? [error] : [] : controls;},
  }));
  const next=element({hidden:true}), back=element({hidden:true}), submit=element(), progress=element({hidden:true}), counter=element(), review=element({hidden:true});
  const account=element(), practice=element(), indicators=steps.map(()=>element());
  const nodes={'[data-signup-next]':next,'[data-signup-back]':back,'[data-signup-submit]':submit,
    '[data-signup-progress]':progress,'[data-signup-counter]':counter,'[data-signup-review]':review,
    '[data-review-account]':account,'[data-review-practice]':practice};
  const form=element({elements:{namedItem(name){return fields[name];}},
    querySelector(s){return nodes[s];},querySelectorAll(s){return s==='[data-signup-step]'?steps:indicators;}});
  const forbidden = new Proxy({}, {get(){throw Error('Signup must not persist personal data');}});
  vm.runInNewContext(source,{document:{querySelector(){return form;}},localStorage:forbidden,sessionStorage:forbidden,
    fetch(){throw Error('No requests before final submission');}});
  return {fields,steps,headings,next,back,submit,progress,counter,review,account,practice,form,errorDetails,indicators};
}
let s=setup();
assert.deepEqual(s.steps.map(x=>x.hidden),[false,true,true,true]);
assert.equal(s.progress.hidden,false);assert.equal(s.back.hidden,true);assert.equal(s.submit.hidden,true);
s.fields.password2.value='different';s.next.events.click();assert.equal(s.steps[0].hidden,false);assert.equal(s.fields.password2.reported,true);
s.fields.password2.value=s.fields.password1.value;s.next.events.click();assert.equal(s.counter.textContent,'Step 2 of 4');
assert.equal(s.headings[1].focused,true);assert.equal(s.indicators[1].attrs['aria-current'],'step');
s.back.events.click();assert.equal(s.fields.password1.value,'UniquePassword9!');assert.equal(s.steps[0].hidden,false);
s.fields.password1.value='alllower9!';s.fields.password2.value='alllower9!';s.next.events.click();assert.match(s.fields.password1.message,/requirements/);
s.fields.password1.value='UniquePassword9!';s.fields.password2.value='UniquePassword9!';s.next.events.click();
s.fields.practice_email.nativeValid=false;s.fields.practice_email.disclosure={open:false};s.next.events.click();
assert.equal(s.fields.practice_email.disclosure.open,true);assert.equal(s.steps[1].hidden,false);
s.fields.practice_email.nativeValid=true;s.next.events.click();s.next.events.click();
assert.equal(s.submit.hidden,false);assert.equal(s.next.hidden,true);assert.equal(s.review.hidden,false);
assert.equal(s.account.textContent,'Jane Smith · jane@example.com');assert.equal(s.practice.textContent,'Test Practice');
assert.ok(!s.account.textContent.includes('UniquePassword'));
let prevented=false;const event={preventDefault(){prevented=true;}};
s.fields.email.nativeValid=false;s.form.events.submit(event);assert.equal(prevented,true);assert.equal(s.steps[0].hidden,false);
s.fields.email.nativeValid=true;prevented=false;s.form.events.submit(event);assert.equal(prevented,true);assert.equal(s.steps[1].hidden,false);
s.next.events.click();s.next.events.click();prevented=false;s.form.events.submit(event);assert.equal(prevented,false);
s.fields.accept_terms.value='';prevented=false;s.form.events.submit(event);assert.equal(prevented,true);assert.equal(s.steps[3].hidden,false);
s=setup(2);assert.equal(s.steps[2].hidden,false);assert.equal(s.errorDetails.open,true);
vm.runInNewContext(source,{document:{querySelector(){return null;}}});
console.log('Signup wizard: step validation, password checks, back navigation, review, errors and final-only POST passed.');
