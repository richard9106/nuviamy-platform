(() => {
  'use strict';
  // Navigation stays native (and uses the shared drawer). Counters never contain
  // the link URL, record IDs, names, email addresses or questionnaire content.
  document.addEventListener('click', event => {
    const link = event.target.closest('[data-first-session-open]');
    if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    const form = link.closest('form');
    const token = form?.querySelector('[name="csrfmiddlewaretoken"]')?.value;
    if (!form || !token) return;
    fetch(form.action, {method:'POST', credentials:'same-origin', keepalive:true,
      headers:{'X-CSRFToken':token, 'Content-Type':'application/x-www-form-urlencoded'},
      body:'action=opened'}).catch(() => {});
  });
})();
