(() => {
  'use strict';
  document.querySelectorAll('[data-feature-carousel]').forEach(carousel => {
    const track = carousel.querySelector('[data-feature-track]');
    const controls = carousel.querySelector('[data-feature-controls]');
    const previous = carousel.querySelector('[data-feature-previous]');
    const next = carousel.querySelector('[data-feature-next]');
    const status = carousel.querySelector('[data-feature-status]');
    if (!track || !controls || !previous || !next || !status) return;
    const cards = Array.from(track.querySelectorAll('article'));
    if (!cards.length) return;
    const position = card => card.getBoundingClientRect().left - track.getBoundingClientRect().left + track.scrollLeft;
    const visible = () => {
      const left = track.getBoundingClientRect().left;
      const right = left + track.clientWidth;
      return cards.map((card, index) => ({index, rect: card.getBoundingClientRect()}))
        .filter(item => Math.min(item.rect.right, right) - Math.max(item.rect.left, left) >= Math.min(item.rect.width, track.clientWidth) / 2);
    };
    const update = () => {
      previous.disabled = track.scrollLeft <= 2;
      next.disabled = track.scrollLeft >= track.scrollWidth - track.clientWidth - 2;
      const shown = visible();
      if (shown.length) status.textContent = `Features ${shown[0].index + 1}–${shown[shown.length - 1].index + 1} of ${cards.length}`;
    };
    const move = direction => {
      const shown = visible();
      if (!shown.length) return;
      const first = shown[0].index;
      const target = direction > 0 ? shown[shown.length - 1].index + 1 : first - shown.length;
      const index = Math.max(0, Math.min(cards.length - 1, target));
      track.scrollTo({left: position(cards[index]), behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    };
    previous.addEventListener('click', () => move(-1));
    next.addEventListener('click', () => move(1));
    track.addEventListener('keydown', event => {
      // Leave links and browser shortcuts alone; arrows work on the rail itself.
      if (event.target !== track || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
        event.preventDefault(); move(event.key === 'ArrowRight' ? 1 : -1);
      }
    });
    track.addEventListener('scroll', update, {passive: true});
    window.addEventListener('resize', update);
    carousel.classList.add('is-ready');
    track.setAttribute('tabindex', '0');
    controls.hidden = false;
    status.hidden = false;
    update();
  });
})();
