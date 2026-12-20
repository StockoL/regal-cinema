// On a phone the days scroll sideways, and choosing one reloads the page
// with the strip back at its start. This brings the chosen day into view.
// Only the strip moves, never the page.
document.querySelectorAll('.day-strip').forEach((strip) => {
  const chosen = strip.querySelector('[aria-current="date"]');
  if (chosen) {
    strip.scrollLeft = chosen.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2;
  }
});
