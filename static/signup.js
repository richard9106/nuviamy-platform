(() => {
  'use strict';
  const ui = text => typeof gettext === 'function' ? gettext(text) : text;
  const form = document.querySelector('[data-signup-wizard]');
  if (!form) return;
  const steps = Array.from(form.querySelectorAll('[data-signup-step]'));
  const next = form.querySelector('[data-signup-next]');
  const back = form.querySelector('[data-signup-back]');
  const submit = form.querySelector('[data-signup-submit]');
  const progress = form.querySelector('[data-signup-progress]');
  const counter = form.querySelector('[data-signup-counter]');
  const indicators = Array.from(form.querySelectorAll('[data-signup-indicator]'));
  if (!steps.length || !next || !back || !submit || !progress || !counter) return;
  let current = 0;
  const field = name => form.elements.namedItem(name);
  const controls = step => Array.from(step.querySelectorAll('input, select, textarea'));
  const updatePasswordValidity = () => {
    const password = field('password1');
    const confirmation = field('password2');
    if (!password || !confirmation) return;
    const value = password.value;
    const valid = Array.from(value).length >= Number(password.dataset.passwordMinimum || 8) &&
      /\p{Ll}/u.test(value) && /\p{Lu}/u.test(value) && /\p{Nd}/u.test(value) && /[\p{P}\p{S}]/u.test(value);
    password.setCustomValidity(value && !valid ? ui("Meet all five password requirements to continue.") : '');
    confirmation.setCustomValidity(confirmation.value && value !== confirmation.value ? ui("Passwords do not match.") : '');
  };
  const review = () => {
    const panel = form.querySelector('[data-signup-review]');
    if (!panel) return;
    form.querySelector('[data-review-account]').textContent =
      `${field('first_name').value.trim()} ${field('last_name').value.trim()} · ${field('email').value.trim()}`;
    form.querySelector('[data-review-practice]').textContent = field('practice_name').value.trim();
    panel.hidden = false;
  };
  const show = (index, focus = true) => {
    current = index;
    steps.forEach((step, i) => { step.hidden = i !== index; });
    indicators.forEach((indicator, i) => {
      if (i === index) indicator.setAttribute('aria-current', 'step');
      else indicator.removeAttribute('aria-current');
      indicator.classList.toggle('is-complete', i < index);
    });
    counter.textContent = ui('Step %(step)s of %(total)s').replace('%(step)s', index + 1).replace('%(total)s', steps.length);
    back.hidden = index === 0;
    next.hidden = index === steps.length - 1;
    submit.hidden = index !== steps.length - 1;
    if (index === steps.length - 1) review();
    if (focus) steps[index].querySelector('h2').focus();
  };
  const validate = index => {
    updatePasswordValidity();
    const invalid = controls(steps[index]).find(control => !control.checkValidity());
    if (!invalid) return true;
    show(index, false);
    // Optional fields and server errors can live in collapsed details.
    const disclosure = invalid.closest('details');
    if (disclosure) disclosure.open = true;
    invalid.reportValidity();
    invalid.focus();
    return false;
  };
  next.addEventListener('click', () => {
    if (validate(current)) show(Math.min(current + 1, steps.length - 1));
  });
  back.addEventListener('click', () => show(Math.max(0, current - 1)));
  form.addEventListener('input', updatePasswordValidity);
  form.addEventListener('submit', event => {
    if (current < steps.length - 1) {
      event.preventDefault();
      if (validate(current)) show(current + 1);
      return;
    }
    for (let i = 0; i < steps.length; i++) {
      if (!validate(i)) { event.preventDefault(); return; }
    }
    // Only the final, server-validated POST creates an account or accepts agreements.
  });
  const firstError = steps.findIndex(step => step.querySelector('.errorlist'));
  steps.forEach(step => {
    step.querySelectorAll('.errorlist').forEach(error => {
      const disclosure = error.closest('details');
      if (disclosure) disclosure.open = true;
    });
  });
  show(firstError === -1 ? 0 : firstError, firstError !== -1);
  progress.hidden = false;
})();
