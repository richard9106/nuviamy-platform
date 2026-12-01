/* Carry only an allowlisted channel between public pages; no browser storage. */
(() => {
  const source = document.currentScript.dataset.source;
  if (!['aws_showcase', 'linkedin', 'tiktok', 'instagram', 'youtube', 'search'].includes(source)) return;
  const pages = new Set(['/', '/features/', '/pricing/', '/help/', '/help/contact/', '/privacy/', '/cookie-policy/', '/terms/', '/legal/', '/therapy-practice-management-software/', '/therapy-scheduling-software/', '/clinical-notes-software-for-therapists/', '/client-portal-software-for-therapists/', '/mental-health-billing-software/', '/founding-therapists/', '/support-nuviamy/', '/accounts/signup/']);
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('a[href]').forEach(link => {
      const target = new URL(link.href, location.href);
      if (target.origin !== location.origin || (!pages.has(target.pathname) && !target.pathname.startsWith('/blog/'))) return;
      if (!target.searchParams.has('utm_source')) target.searchParams.set('utm_source', source);
      link.href = target.href;
    });
    document.querySelectorAll('form[method="post"]').forEach(form => {
      if (new URL(form.action, location.href).origin !== location.origin) return;
      const input = document.createElement('input');
      input.type = 'hidden'; input.name = 'marketing_source'; input.value = source;
      form.appendChild(input);
    });
  });
})();
