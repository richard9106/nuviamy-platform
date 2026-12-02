const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const script = fs.readFileSync('static/marketing/features.js','utf8');
function fixture(width=960, reduced=false) {
  const events={}, windowEvents={};
  const previous={events:{},addEventListener(k,f){this.events[k]=f;}}, next={events:{},addEventListener(k,f){this.events[k]=f;}};
  const controls={hidden:true},status={hidden:true,textContent:''};
  const track={clientWidth:width,scrollLeft:0,scrollWidth:3242,attrs:{},events,
    getBoundingClientRect(){return {left:20};},setAttribute(k,v){this.attrs[k]=v;},
    addEventListener(k,f){events[k]=f;},scrollTo(options){this.lastScroll=options;this.scrollLeft=Math.max(0,Math.min(this.scrollWidth-this.clientWidth,options.left));events.scroll();},
    querySelectorAll(){return cards;}};
  const cards=Array.from({length:10},(_,i)=>({getBoundingClientRect(){return {left:20+i*326-track.scrollLeft,right:20+i*326+308-track.scrollLeft,width:308};}}));
  const nodes={'[data-feature-track]':track,'[data-feature-controls]':controls,'[data-feature-previous]':previous,'[data-feature-next]':next,'[data-feature-status]':status};
  let enhanced=false;
  const carousel={querySelector(s){return nodes[s];},classList:{add(){enhanced=true;}}};
  vm.runInNewContext(script,{document:{querySelectorAll(){return [carousel];}},window:{matchMedia(){return {matches:reduced};},addEventListener(k,f){windowEvents[k]=f;}}});
  return {track,cards,previous,next,controls,status,events,windowEvents,enhanced};
}
let s=fixture();assert.equal(s.enhanced,true);assert.equal(s.previous.disabled,true);assert.equal(s.next.disabled,false);assert.equal(s.status.textContent,'Features 1–3 of 10');
s.next.events.click();assert.equal(s.track.lastScroll.left,978);assert.equal(s.status.textContent,'Features 4–6 of 10');
s.next.events.click();s.next.events.click();assert.equal(s.next.disabled,true);assert.equal(s.status.textContent,'Features 8–10 of 10');
s.previous.events.click();assert.equal(s.status.textContent,'Features 5–7 of 10');
s.track.scrollLeft=0;s.events.scroll();assert.equal(s.previous.disabled,true);
s.track.clientWidth=330;s.windowEvents.resize();assert.equal(s.status.textContent,'Features 1–1 of 10');
s.next.events.click();assert.equal(s.track.lastScroll.left,326);assert.equal(s.status.textContent,'Features 2–2 of 10');
let prevented=false;s.events.keydown({target:s.track,key:'ArrowRight',preventDefault(){prevented=true;}});assert.equal(prevented,true);assert.equal(s.status.textContent,'Features 3–3 of 10');
prevented=false;s.events.keydown({target:{},key:'ArrowRight',preventDefault(){prevented=true;}});assert.equal(prevented,false);
s=fixture(330,true);s.next.events.click();assert.equal(s.track.lastScroll.behavior,'auto');
assert.equal(s.controls.hidden,false);assert.equal(s.track.attrs.tabindex,'0');
vm.runInNewContext(script,{document:{querySelectorAll(){return [];}}});
console.log('Feature carousel: desktop/mobile paging, touch-scroll state, boundaries, keyboard and reduced motion passed.');
