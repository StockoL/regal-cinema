// Keeps the staff service list current (architecture 4.3). Every 20
// seconds it asks for the lists, sending the version it has, and the
// server answers "not modified" when nothing has changed. Only the
// lists are replaced, the scroll position and focus are kept, and a
// change in how many items there are is announced politely. It waits
// while the tab is hidden, and a Pause updates button stops it, as
// WCAG 2.2.2 asks of anything that updates itself. Without JavaScript
// the Refresh the list link does the same by hand.
const lists = document.querySelector('[data-service-lists]');

if (lists) {
  const EVERY = 20000;
  let version = `"${lists.dataset.serviceVersion}"`;
  const itemCount = () => lists.querySelectorAll('li[id^="item-"]').length;
  let count = itemCount();

  const status = document.createElement('p');
  status.className = 'visually-hidden';
  status.setAttribute('role', 'status');
  document.body.append(status);

  const pause = document.createElement('button');
  pause.type = 'button';
  pause.className = 'button';
  pause.dataset.variant = 'secondary';
  pause.textContent = 'Pause updates';
  pause.setAttribute('aria-pressed', 'false');
  const note = document.createElement('p');
  note.textContent = 'The list updates itself every 20 seconds.';
  document.querySelector('[data-service-controls]').append(pause, note);

  const paused = () => pause.getAttribute('aria-pressed') === 'true';

  // What had focus, as a selector that finds it again once the lists
  // are replaced: a status button by its item and value, or a table's
  // scrolling area by the heading that names it.
  const focusKey = () => {
    const active = document.activeElement;
    if (!lists.contains(active)) return null;
    if (active.matches('[role="region"]')) {
      return `[aria-labelledby="${active.getAttribute('aria-labelledby')}"]`;
    }
    const item = active.closest('li[id]');
    return item && active.value ? `#${item.id} button[value="${active.value}"]` : null;
  };
  const refocus = (key) => {
    const target = key && lists.querySelector(key);
    if (target) target.focus({ preventScroll: true });
  };

  const update = async () => {
    if (paused() || document.hidden) return;
    let response;
    try {
      response = await fetch(lists.dataset.serviceLists, {
        cache: 'no-store',
        headers: { 'If-None-Match': version },
      });
    } catch {
      return;
    }
    if (response.status !== 200) return;
    version = response.headers.get('ETag') || version;
    const html = await response.text();
    const key = focusKey();
    const { scrollX, scrollY } = window;
    lists.innerHTML = html;
    refocus(key);
    window.scrollTo(scrollX, scrollY);
    const now = itemCount();
    if (now !== count) {
      status.textContent = `The service list has changed. ${now} item${now === 1 ? '' : 's'} on it.`;
      count = now;
    }
  };

  pause.addEventListener('click', () => {
    const stopping = !paused();
    pause.setAttribute('aria-pressed', String(stopping));
    note.textContent = stopping
      ? 'Updates are paused.'
      : 'The list updates itself every 20 seconds.';
    if (!stopping) update();
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) update();
  });
  setInterval(update, EVERY);
}
