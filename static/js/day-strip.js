// On a phone the days on What's on and the staff menu scroll sideways, and
// choosing one loads a page with the row back at its start. This brings
// the current one into view. Only the row moves, never the page.
document.querySelectorAll('.day-strip, .staff-menu__list').forEach((strip) => {
  const chosen = strip.querySelector('[aria-current]');
  if (chosen) {
    strip.scrollLeft = chosen.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2;
  }
});
