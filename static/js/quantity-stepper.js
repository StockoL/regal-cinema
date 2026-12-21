// The quantity stepper on the food step (architecture 4.3). Without
// JavaScript each item is a plain number box. This puts a button either
// side to take one away or add one, keeps the count between the box's
// min and max, and tells screen readers the new count. The box can
// still be typed in.
const steppers = document.querySelectorAll('[data-quantity-stepper]');

if (steppers.length) {
  const status = document.createElement('p');
  status.className = 'visually-hidden';
  status.setAttribute('role', 'status');
  document.body.append(status);

  steppers.forEach((stepper) => {
    const input = stepper.querySelector('input');
    const name = document.querySelector(`label[for="${input.id}"]`).textContent.trim();
    const button = (mark, action, step) => {
      const press = document.createElement('button');
      press.type = 'button';
      press.className = 'button quantity-stepper__button';
      press.textContent = mark;
      press.setAttribute('aria-label', `${action} ${name}`);
      press.addEventListener('click', () => {
        const count = (parseInt(input.value, 10) || 0) + step;
        input.value = Math.min(Math.max(count, Number(input.min)), Number(input.max));
        input.dispatchEvent(new Event('change', { bubbles: true }));
        status.textContent = `${name}, ${input.value}`;
      });
      return press;
    };
    input.before(button('−', 'One fewer', -1));
    input.after(button('+', 'One more', 1));
    stepper.dataset.ready = '';
  });
}
