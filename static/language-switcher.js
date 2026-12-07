(() => {
  document.querySelectorAll('.language-switcher select[name="language"]').forEach(select => {
    if (select.dataset.languageAutoSubmit) return;
    select.dataset.languageAutoSubmit = 'true';
    select.addEventListener('change', () => select.form.requestSubmit());
  });
})();
