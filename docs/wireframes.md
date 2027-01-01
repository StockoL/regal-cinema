# Wireframes

This is the brief I drew the wireframes against, with each frame under its screen. It belongs to the skeleton plane of the [UX design strategy](ux_design.md). Each screen lists what has to be on it, taken from the [user journeys](user_stories.md) and the [architecture](architecture.md), the questions only a drawing will answer, and the wording I still need to write.

I'm drawing them in Excalidraw, low fidelity: grey boxes, real labels, a crossed box for each image, and notes in the margin wherever behaviour isn't visible. Every customer screen gets a phone frame (375px). The seat map also has a desktop frame (1280px), and the staff screens are drawn for a tablet. The exports go in `docs/wireframes/`, numbered in drawing order with the width and the state they show, such as `07-phone-reel.png` and `05-desktop.png`.

The order follows when each screen is needed. Screens 1 to 9 are this week's. The membership page comes before 7 December, and the gift voucher page, the TMDb review screen and the private hire form before 21 December. I'm not wireframing the sales dashboard's layout. Screening setup and the venue settings live in the Django admin, for Managers only, with the ticket type prices and closed areas edited on the screening's own page and the overlap check in the model's validation. Screens 16 and 17 show what those admin pages need to hold, not custom pages. The day-to-day staff tools (the till, check-in, the cancellation queue and the food and drink service list) are custom pages.

## Status

| #  | Screen                                            | Due    | Journeys | Phone | Desktop |
| :- | :------------------------------------------------ | :----- | :------- | :---- | :------ |
| 1  | Home: the Reel and the discounted row             | 1 Nov  | 1, 9     | Done  | To do   |
| 2  | Film page and showtimes by date                   | 1 Nov  | 1        | Done  | To do   |
| 3  | Seat map with ticket types and the live summary   | 1 Nov  | 2        | Done  | Done    |
| 4  | Basket and checkout                               | 1 Nov  | 3, 5, 6  | Done  | To do   |
| 5  | Return pages: confirming, not completed, outcomes | 1 Nov  | 6        | Done  | To do   |
| 6  | Customer cancellation request and decline message | 1 Nov  | 7        | Done  | To do   |
| 7  | Log in and register                               | 1 Nov  | 4        | Done  | To do   |
| 8  | Staff: the till                                   | 1 Nov  | 14       | To do | To do   |
| 9  | Staff: the cancellation queue                     | 1 Nov  | 7, 15    | To do | Done    |
| 10 | Membership page                                   | 7 Dec  | 8, 9     | To do | To do   |
| 11 | Gift voucher page                                 | 21 Dec | 18       | To do | To do   |
| 12 | Staff: TMDb review screen                         | 21 Dec | 13       | To do | To do   |
| 13 | Private hire enquiry form                         | 21 Dec | 10       | To do | To do   |
| 14 | Staff: food and drink service list                | 7 Dec  | 3        | To do | Done    |
| 15 | Staff: check-in                                   | 6 Dec  | 14       | Done  | To do   |
| 16 | Staff: screening setup (admin)                    | 21 Dec | 12       | To do | Done    |
| 17 | Staff: venue settings                             | 21 Dec |          | To do | Done    |
| 18 | Staff: reports                                    | 21 Dec | 17       | To do | To do   |
| 19 | Staff: what needs attention                       | 21 Dec | 11       | To do | To do   |
| 20 | Staff: guest list                                 | 21 Dec | 14       | To do | To do   |

## Shared layout

Every customer page uses the same header, menu and footer, so I'll draw these once on the home page and reuse them.

- Header with the site name linking home.
- Main menu. Logged out: What's on, Membership, Private hire, About, Log in, Register. Logged in: What's on, Membership, Private hire, About, My bookings, Account, Log out. It wraps onto a second line on a phone instead of hiding behind a menu button.
- Footer with the venue's phone number and opening hours, the accessibility policy, the membership terms, and the line "Regal Cinema is a fictional venue created for a course project. It isn't connected to any real cinema." There's no address, because the venue is fictional and the real Regal's town would suggest otherwise.
- A "Skip to main content" link, shown when it has keyboard focus.

The staff pages (screens 8, 9 and 12) have their own header and menu, clearly different from the customer site, showing only the items a staff member's permissions allow.

## This week

### 1. Home: the Reel and the discounted row

- Named rows that scroll sideways (the Reel, 3.II): What's On, Coming Soon, and the discounted row, which holds screenings whose ticket class is marked as discounted, such as Silver Screen (4.1).
- Each film card: poster, title, age rating, and the captions and audio description flags, visible without opening the film.
- A priority screening shown greyed out with its text label, linking to the membership page (4.18).
- A showing whose online sales have closed, labelled with the phone number. By default sales close at the listed start time (4.23).
- An empty row.

Cancelled screenings don't appear at all (4.11), so there's nothing to draw for them here.

Questions to answer: does a card stand for a film or a single screening? Where do the priority and sales-closed labels sit on a card? How does a row show that it scrolls?

Wording to write: the priority label with dates, the "Friends only" label, the sales-closed label and the empty-row message.

<img src="wireframes/07-phone-reel.png" alt="Phone wireframe of the home page: a date strip, a row of discounted showings, and today's films with showtime pills marked sales closed, seats left or Friends first" width="300">

### 2. Film page and showtimes by date

- Poster, title, the age rating shown prominently, runtime and synopsis.
- The line asking customers to bring photo ID showing their date of birth (4.1).
- The trailer, played only when clicked and never automatically. With no trailer, the space isn't shown at all.
- A date strip, and that date's showtimes as pill buttons. Each pill shows the time, the ticket class, the captions and audio description flags, and its state: available, priority or sales closed. Cancelled and private screenings never appear.
- "The circle is reached by stairs only. The stalls are step-free." (4.17)
- A date with nothing showing.
- The separate page for an old link to a cancelled screening: "This screening has been cancelled", with a link back to the listings.

Question to answer: on a phone, does the synopsis come before or after the showtimes?

Wording to write: the photo ID line, the message for a date with nothing showing, and the cancelled screening page.

<img src="wireframes/08-phone-film.png" alt="Phone wireframe of a film page: poster, age rating, the photo ID line, a trailer button, synopsis, a date strip and the day's showtimes with Choose seats buttons" width="300">

### 3. Seat map with ticket types and the live summary

- Stalls and circle, labelled, with the screen's position marked. Rows and seats sit on a grid, with empty columns for aisles and gaps (4.1).
- The key has four states: available, selected, sold (crossed out) and outside section, for an area closed for this screening. Wheelchair spaces and seats out of use have their own marks. No state relies on colour alone (4.17).
- A sofa drawn as one shape holding two separately numbered seats, and the circle boxes labelled "Box C" and "Box D".
- The stairs line from screen 2, next to the key.
- After choosing seats, a ticket type and its price for each seat. Only the types the film's rating allows are offered, and each shows its age band from its description.
- The infant counter, with "Under 2s sit on a lap. If they need their own seat, add a Child ticket." It isn't offered on 15 and 18 films.
- The message for a booking that has infants or Child tickets but no ticket that doesn't need an adult.
- A seat taken by someone else in the meantime: that seat marked, the other selections kept.
- Once seats are held, the hold timer and a Cancel button.
- The sales-closed state, with the phone number instead of a seat map.
- The live summary (4.20): kept in view, with a line per ticket type, the infants and the total, updating the moment anything changes.

The map is one tab stop with arrow keys between seats (4.17), which doesn't need drawing, but the frame should show where focus would start.

Questions to answer: how do long rows fit a phone, by scrolling sideways or by shrinking? Where does the live summary sit on a phone, and what changes in it?

Wording to write: the seat-taken message, the hold timer text, the screen reader name for each seat state, the accompanying-ticket message and the sales-closed message.

The whole room, one circle block, and the room again with the chosen seats badged.

<img src="wireframes/01-phone-whole-room.png" alt="Phone wireframe of the seat map: a seat counter, the stalls seat by seat, and the circle as three block tiles with seats left or Full" width="300"> <img src="wireframes/02-phone-circle-block.png" alt="Phone wireframe of one circle block, rows A to E, with two seats selected and sold seats crossed out" width="300"> <img src="wireframes/03-phone-seats-chosen.png" alt="Phone wireframe of the whole room again, with a 2 chosen badge on the circle left block and the summary bar reading 2 of 2 seats chosen" width="300">

The same seats as a plain form when JavaScript is off, and the desktop map with the live summary beside it.

<img src="wireframes/04-phone-no-javascript.png" alt="Phone wireframe of the seat map without JavaScript: a fieldset of checkboxes per row, with sold seats disabled" width="300">

<img src="wireframes/05-desktop.png" alt="Desktop wireframe of the seat map: stalls and circle on the left, and a Your seats panel on the right with a ticket type per seat, an infant counter, the total and the hold timer">

The seat and block states.

<img src="wireframes/06-states-key.png" alt="Key to the seat states: available, selected, sold, outside section, wheelchair space, companion seat and out of use, plus the three block tile states on a phone" width="520">

### 4. Basket and checkout

Payment happens on Stripe's hosted Checkout page (4.13), so there's no card field on this site.

- The basket from the pending booking: seats and ticket types, infants, food and drink with plus and minus buttons, the voucher field, and the membership discounts.
- The total, with the cancellation policy next to it.
- "Bring proof of age or status", for any ticket type that needs it.
- The test-mode warning: never enter a real card, use Stripe's test cards.
- Back and Change links, the hold timer, and a button that goes to Stripe.
- A box in the flow standing for Stripe's page, where card entry and declined cards are handled.

Wording to write: the test card warning and the proof reminder.

Food and drink is its own step before the order check (4.3): seat delivery or bar collection, the allergen link, items that need ID, and a sold-out item.

<img src="wireframes/09-phone-food-and-drink.png" alt="Phone wireframe of food and drink: seat delivery or bar collection, items popular with this film, drinks and snacks with plus and minus buttons, and a running total" width="300"> <img src="wireframes/10-phone-check-order.png" alt="Phone wireframe of Check your order: seats and ticket types, an infant, food, a voucher applied with the balance left on it, the amount to pay by card and the test-mode warning" width="300">

### 5. Return pages: confirming, not completed, outcomes

- Confirming: the customer is back before Stripe's webhook has arrived. The page says the payment is being confirmed and updates itself.
- Success: a prominent booking reference that works as a ticket on a phone, the film, date, time and screen, the seats and ticket types, the infant count, the amount paid by card and any voucher amount applied, the proof reminder if it applies, what to do on arrival, the cancellation policy, and links to My bookings and What's on.
- Not completed: the customer backed out of Stripe's page, no payment was taken, the seats are still held with the time left, and they can try again.
- Hold expired: back to the seat map with a plain explanation.
- Refunded: a payment landed after the seats had gone, and it's been refunded automatically.

Wording to write: all five messages.

<img src="wireframes/11-phone-confirming-payment.png" alt="Phone wireframe of Confirming your payment: a spinner, a note not to pay again, the booking summary and a Check again button" width="300"> <img src="wireframes/12-phone-payment-not-completed.png" alt="Phone wireframe of Payment not completed: the seats still held with the time left, and Try again, Change my seats and Release my seats buttons" width="300"> <img src="wireframes/13-phone-seats-lost-refunded.png" alt="Phone wireframe of We couldn't keep your seats: the payment arrived after the hold ran out and has been refunded" width="300">

<img src="wireframes/14-phone-booking-confirmed.png" alt="Phone wireframe of Booking confirmed: the reference, the itemised booking, what to do on the night and links to My bookings and What's on" width="300">

### 6. Customer cancellation request and decline message

- My bookings, with each booking's status and reference, upcoming and past separated, and a booking's detail.
- Outside the cutoff: the request form, with an optional reason, and what the customer will get back (a voucher for the booking's value minus any cancellation fee, 4.22).
- Inside the cutoff: no form, and the venue's phone number and opening hours instead.
- The confirmation after a request, saying staff will look at it.
- The decline message, with the staff member's note, and the booking back to paid.
- A booking for a cancelled screening, showing as cancelled with its voucher or refund.

Wording to write: the request confirmation, the inside-the-cutoff text and the decline message.

<img src="wireframes/17-phone-my-bookings.png" alt="Phone wireframe of My bookings: Upcoming, Past and Vouchers tabs, each booking with its status, reference and a Request a cancellation button" width="300"> <img src="wireframes/18-phone-request-cancellation.png" alt="Phone wireframe of Request a cancellation: the booking, what happens next with the voucher amount, an optional reason and Send request" width="300"> <img src="wireframes/19-phone-cancellation-outcomes.png" alt="Phone wireframe of the three outcomes of a cancellation request: received, approved with a voucher, and declined with the staff note" width="300">

### 7. Log in and register

- Email and password only. Register asks for the password twice.
- Errors written out next to the field they belong to.
- The mid-checkout version, with a note that the seats are held while the customer logs in, and the hold timer.
- The verification banner after registering. The account works straight away, so this is a reminder, not a block.
- Links between the two pages, and a forgotten password link.

Wording to write: the duplicate email error (which also covers the same address with different capitals), the mid-checkout note and the verification banner.

<img src="wireframes/15-phone-login.png" alt="Phone wireframe of Log in during checkout, with a note that the seats are still held" width="300"> <img src="wireframes/16-phone-register.png" alt="Phone wireframe of Create an account, with an inline error under the email field" width="300">

### 8. Staff: the till

- Choosing a screening, then the same seat map and ticket type choices as screen 3.
- Looking up a member by email to apply their discount, or carrying on as an anonymous sale.
- Food and drink, and the total.
- Marking the booking paid once the venue's card machine has taken payment (4.14).
- The proof reminder for concessionary tickets, and the booking reference to give the customer.
- Finding an existing booking by its reference.

### 9. Staff: the cancellation queue

- The queue of customer cancellation requests, oldest first, with each booking's details.
- Approving with a voucher (the booking's value minus any fee) or declining, with a note required either way (4.22).
- The Manager's version, which also offers a card refund as an exception, with a reason.

Wording to write: the headings and the confirmation messages for approving and declining.

<img src="wireframes/21-tablet-staff-cancellation-requests.png" alt="Tablet wireframe of the staff cancellation queue: a request with Approve, Decline and a manager-only Refund to card, and the recent decisions from the audit log">

## Before 7 December

### 10. Membership page

- The tiers, each with its price and benefits: priority booking hours, ticket discount, and the food and drink discount for the higher tier (4.4, 4.18).
- Buying a tier, through the same Stripe hand-off as a booking.
- The 14-day refund rule in one sentence (4.22).
- A lapsed member's renewal prompt.

## Before 21 December

### 11. Gift voucher page

- Buttons for £10, £20, £50 and £100, and an "other amount" field for whole pounds within the venue's limits (4.26).
- The 14-day refund rule in one sentence (4.22).
- The note that buying needs an account.
- The code shown on screen after payment, and the optional gift message (a Could).
- The remaining balance after a part-covered booking, and a used-up code's message.

### 12. Staff: TMDb review screen

- Search results as a list with poster, title and year.
- The review screen: synopsis, poster, the suggested trailer with alternatives, and the suggested UK age rating, nothing saved until staff confirm (4.15).
- The message and retry button for when TMDb can't be reached.
- Adding a film by hand, for events with no TMDb entry.

### 13. Private hire enquiry form

- The enquiry form: name, email, event type, preferred date, party size and message (4.6).
- The confirmation after sending.

## Added on 4 November

Four staff screens the first brief didn't list. The service list and check-in are custom pages. Screening setup is an admin page, drawn so the admin form gets the right fields and wording. Venue settings started as an admin page too, and became a custom page so every change is logged with a reason.

### 14. Staff: food and drink service list

- One screening at a time, with seat deliveries and bar collections as two tabs.
- Seat deliveries in walking order: stalls front to back, then the circle. Each row has the seat, the items, the booking reference and its status.
- Ordered, preparing and delivered as buttons on each row, and a count of each.
- A check-ID flag on any age-restricted item.
- A note that every status change is logged with the staff member's name and the time (4.9).

<img src="wireframes/20-tablet-staff-service-list.png" alt="Tablet wireframe of the staff service list: seat delivery orders in walking order, each with Ordered, Preparing and Delivered buttons and a check-ID flag on age-restricted items">

### 15. Staff: check-in

- Find a booking by reference or customer email.
- The booking's film, time, screen, customer and reference, and each seat with its ticket type and any condition (with an adult, under 2).
- What staff need on the night: the food order and where it's going, and any ticket that needs proof or an adult.
- One button to check the whole party in, and a Something's wrong link.
- A note that checking in is recorded with the staff member's name and the time.

<img src="wireframes/22-phone-staff-check-in.png" alt="Phone wireframe of staff check-in: find a booking by reference or email, see its seats and ticket types, and check in" width="300">

### 16. Staff: screening setup (admin)

- Film, screen, date and start, with the calculated end time and whether it clashes (4.1).
- The seating layout, locked once a seat is booked, and the areas to close for this screening.
- A ticket class that fills in a starting price for each ticket type, each editable.
- The seat delivery override (4.3).
- A note that online sales open on save and close at the start time by default, and that saving is logged.

<img src="wireframes/23-tablet-staff-screening-setup.png" alt="Tablet wireframe of a new screening form: film, screen, date and start with the calculated end time, the seating layout, areas to close, a ticket class with a price per ticket type, and seat delivery">

### 17. Staff: venue settings

- Every setting in 4.23 with its default and a one-line explanation: hold length, sales close, trailer and cleaning times, cancellation cutoff and fee, withdrawal period, voucher limits, the food order cutoff, bar collection lead time and seat delivery default, and the phone number and opening hours.
- A note that changes apply to new bookings only, and that every change is recorded with the old and new value (4.9).
- As built, the page also asks for a reason, has the address and the ticket limit, shows seat delivery as a checkbox, and describes online sales as closing before the start, which the drawing had the wrong way round.

<img src="wireframes/24-tablet-staff-venue-settings.png" alt="Tablet wireframe of venue settings: seat hold length, sales close, cancellation cutoff and fee, voucher limits, food and drink timings, and the box office phone and hours">

## Still to draw

### 18. Staff: reports

- Attendance and occupancy, each a table per screening, film or day, with a date range above it (4.28).
- A download button for the Excel file of the same rows.
- Until it's drawn, it's built plain from LooseLeaf's table, form and card blocks.

### 19. Staff: what needs attention

- A count at the top, and one row per item with its action beside it: an old pending booking with Check with Stripe, and a refunded duplicate payment (4.32).
- The staff menu's badge links here.

### 20. Staff: guest list

- One screening's bookings: reference, email, seats, ticket types, proof reminders, food and how it's handed over, and checked in or not.
- A print stylesheet and a download, so the door works without the site.

---

[← 3. UX design strategy (the five planes)](ux_design.md) · [README](../README.md)
