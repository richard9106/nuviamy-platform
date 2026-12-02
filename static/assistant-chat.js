(() => {
  'use strict';
  const launcher = document.querySelector('[data-ai-launcher]');
  const floating = document.getElementById('ai-floating-panel');
  const close = (focus = true) => {
    if (!floating) return;
    floating.hidden = true;
    launcher?.setAttribute('aria-expanded', 'false');
    if (focus) launcher?.focus();
  };
  if (launcher && floating) {
    const position = () => {
      const messages = document.querySelector('[data-chat-toggle]');
      if (!messages) { launcher.style.right = window.innerWidth <= 720 ? '12px' : '24px'; return; }
      const rect = messages.getBoundingClientRect();
      if (rect.width && rect.left >= 0) {
        launcher.style.right = `${Math.max(12, window.innerWidth - rect.left + 12)}px`;
        launcher.style.bottom = `${Math.max(12, window.innerHeight - rect.bottom)}px`;
      }
    };
    position();
    window.addEventListener('resize', position);
    const messageButton = document.querySelector('[data-chat-toggle]');
    if (messageButton && window.ResizeObserver) new ResizeObserver(position).observe(messageButton);
    launcher.addEventListener('click', () => {
      if (!floating.hidden) { close(); return; }
      document.querySelector('[data-chat-panel]:not([hidden]) [data-chat-close]')?.click();
      position();
      floating.hidden = false;
      launcher.setAttribute('aria-expanded', 'true');
      floating.querySelector('textarea')?.focus();
    });
    floating.querySelector('[data-ai-close]')?.addEventListener('click', () => close());
    messageButton?.addEventListener('click', () => { close(false); requestAnimationFrame(position); });
    document.querySelector('[data-chat-close]')?.addEventListener('click', () => requestAnimationFrame(position));
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !floating.hidden) { event.preventDefault(); close(); }
    });
  }

  document.querySelectorAll('[data-ai-chat]').forEach(chat => {
    if (chat.dataset.initialized) return;
    chat.dataset.initialized = 'true';
    const form = chat.querySelector('[data-ai-compose]');
    const input = form.elements.message;
    const csrf = form.elements.csrfmiddlewaretoken.value;
    const thread = chat.querySelector('[data-ai-thread]');
    const status = chat.querySelector('[data-ai-status]');
    const reset = chat.querySelector('[data-ai-reset]');
    const initial = thread.firstElementChild.cloneNode(true);
    let state = '', busy = false, retry = null, generation = 0;
    const element = (tag, text, className) => {
      const node = document.createElement(tag);
      if (text !== undefined) node.textContent = text;
      if (className) node.className = className;
      return node;
    };
    const scroll = () => { thread.scrollTop = thread.scrollHeight; };
    const bubble = (text, user = false) => {
      const node = element('article', undefined, `ai-bubble ai-bubble--${user ? 'user' : 'assistant'}`);
      node.append(element('strong', user ? 'You' : 'NuviaMy Assistant'), element('p', text));
      thread.append(node);
      while (thread.children.length > 80) thread.firstElementChild.remove();
      scroll();
      return node;
    };
    const safeLink = (url, label) => {
      try {
        const target = new URL(url, window.location.origin);
        if (target.origin !== window.location.origin || !['http:', 'https:'].includes(target.protocol)) return null;
        const a = element('a', label, 'ai-chat-link');
        a.href = target.pathname + target.search;
        return a;
      } catch { return null; }
    };
    const rows = (parent, items) => {
      if (!Array.isArray(items)) return;
      items.forEach(item => {
        const row = element('div', undefined, 'ai-chat-result');
        row.append(element('strong', item.label));
        if (item.value) row.append(element('p', item.value));
        if (item.url) { const link = safeLink(item.url, item.link_label || 'Open record'); if (link) row.append(link); }
        parent.append(row);
      });
    };
    const pending = active => {
      busy = active;
      form.querySelector('button').disabled = active;
      reset.disabled = active;
      input.disabled = active;
      status.textContent = active ? 'Working on your request…' : '';
      chat.setAttribute('aria-busy', String(active));
    };
    const post = async (url, fields) => {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 35000);
      let response;
      try { response = await fetch(url, {
        method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf },
        body: new URLSearchParams(fields), redirect: 'error', signal: controller.signal,
      }); } finally { clearTimeout(timeout); }
      if (!(response.headers.get('content-type') || '').includes('application/json')) {
        throw new Error(response.status === 429 ? 'Please wait a moment before trying again.' : 'Your session or permissions may have changed. Reload the page and sign in again if needed.');
      }
      return { data: await response.json(), ok: response.ok };
    };
    const proposal = (parent, data) => {
      rows(parent, data.preview);
      parent.append(element('p', 'Nothing is emailed, charged, signed or synced. Form templates remain inactive drafts.', 'ai-chat-note'));
      const controls = element('div', undefined, 'ai-chat-confirm');
      const label = element('label');
      const checkbox = element('input'); checkbox.type = 'checkbox';
      label.append(checkbox, document.createTextNode(' I have reviewed these details and want to save them.'));
      const button = element('button', 'Confirm and save', 'btn btn-primary'); button.type = 'button'; button.disabled = true;
      checkbox.addEventListener('change', () => { button.disabled = !checkbox.checked; });
      const dismiss = element('button', 'Dismiss', 'btn btn-secondary'); dismiss.type = 'button';
      dismiss.addEventListener('click', () => { controls.replaceChildren(element('p', 'Dismissed. Nothing was saved.')); });
      button.addEventListener('click', async () => {
        if (busy || !checkbox.checked) return;
        const epoch = generation;
        pending(true); button.disabled = true; checkbox.disabled = true; dismiss.disabled = true;
        try {
          const result = await post(`${chat.dataset.confirmBase}${data.plan}/`, { confirm: 'yes' });
          if (epoch !== generation) return;
          bubble(result.data.text);
          if (result.data.saved) {
            controls.replaceChildren(element('p', 'Saved. This proposal cannot be applied twice.'));
            const link = safeLink(result.data.url, 'Open workspace'); if (link) controls.append(link);
          } else controls.replaceChildren(element('p', 'Not saved. Prepare a new request to try again.'));
        } catch (error) {
          if (epoch !== generation) return;
          bubble(error.message); checkbox.disabled = false; button.disabled = false; dismiss.disabled = false;
        } finally { if (epoch === generation) { pending(false); scroll(); } }
      });
      controls.append(label, button, dismiss);
      const link = safeLink(data.preview_url, 'Review full proposal'); if (link) controls.append(link);
      parent.append(controls); scroll();
    };
    const send = async (message, choice = '') => {
      if (busy || (!message.trim() && !choice)) return;
      const epoch = generation;
      thread.querySelectorAll('[data-ai-choice]').forEach(button => { button.disabled = true; });
      if (/^(cancel|cancelar|start over|new chat|reiniciar)$/i.test(message.trim())) {
        thread.querySelectorAll('.ai-chat-confirm').forEach(node => node.replaceChildren(element('p', 'Dismissed. Nothing further will be saved from this chat card.')));
      }
      bubble(message, true); input.value = '';
      const signature = JSON.stringify([state, message, choice]);
      const requestId = retry?.signature === signature ? retry.id : crypto.randomUUID();
      retry = { signature, id: requestId };
      let reply = null;
      pending(true);
      try {
        const result = await post(chat.dataset.messageUrl, { message, choice, state, request_id: requestId });
        if (epoch !== generation) return;
        const data = result.data;
        if (data.usage && Number.isInteger(data.usage.used) && Number.isInteger(data.usage.limit)) {
          chat.querySelector('[data-ai-usage]').textContent = `${data.usage.used} / ${data.usage.limit} requests this month. `;
        }
        if (typeof data.state === 'string') state = data.state;
        const node = bubble(data.text);
        reply = node;
        rows(node, data.rows);
        if (data.empty) node.append(element('p', 'No matching records were found with your permissions.'));
        if (Array.isArray(data.choices)) data.choices.forEach(option => {
          const button = element('button', option.label, 'ai-chat-choice');
          button.type = 'button'; button.dataset.aiChoice = '';
          button.addEventListener('click', () => send(option.label, String(option.value)));
          node.append(button);
        });
        if (data.plan) proposal(node, data);
        if (result.ok) retry = null;
      } catch (error) { if (epoch === generation) { bubble(error.message); input.value = message; } }
      finally { if (epoch === generation) {
        pending(false); input.focus({ preventScroll: true });
        if (reply && reply.offsetHeight > thread.clientHeight) {
          thread.scrollTop += reply.getBoundingClientRect().top - thread.getBoundingClientRect().top - 10;
        } else scroll();
      } }
    };
    form.addEventListener('submit', event => { event.preventDefault(); send(input.value); });
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); }
    });
    chat.querySelectorAll('[data-ai-suggestion]').forEach(button => button.addEventListener('click', () => send(button.dataset.aiSuggestion)));
    const clear = () => {
      generation += 1; pending(false);
      state = ''; retry = null; input.value = ''; status.textContent = '';
      thread.replaceChildren(initial.cloneNode(true));
    };
    reset.addEventListener('click', () => { if (!busy) { clear(); input.focus(); } });
    window.addEventListener('pagehide', clear);
    window.addEventListener('pageshow', event => { if (event.persisted) clear(); });
  });
})();
