# 1. Project purpose and user stories

Regal Cinema gives a boutique independent cinema a booking experience that matches what it offers: two seating areas, tickets for different kinds of customer, food and drink, and a membership scheme. I've worked out the user journeys first and written each one as a set of Given/When/Then scenarios, with a MoSCoW priority on every step. The scenarios are also the checklist for [user story testing](testing.md#journeys-as-checks).

## How I've prioritised

I've used MoSCoW at the level of each step in a journey, not just each feature.

- Must: needed for the project to work and be assessable.
- Should: valuable, and planned once the core is complete.
- Could: wanted if time allows.
- Won't (this time): left out on purpose and recorded as future work.

The same split drives the build order in [section 6](development_log.md). A journey's success measure is that its scenarios hold under manual and automated testing. I'm not measuring live conversion figures, because there's no live audience.

## The journeys

For the cinema-goer:

1. [Browse and discover](#journey-1-browse-and-discover)
2. [Select seats and hold them](#journey-2-select-seats-and-hold-them)
3. [Add food and drink](#journey-3-add-food-and-drink)
4. [Register or log in](#journey-4-register-or-log-in)
5. [Apply a voucher](#journey-5-apply-a-voucher)
6. [Check out and pay](#journey-6-check-out-and-pay)
7. [Manage my bookings and request a cancellation](#journey-7-manage-my-bookings-and-request-a-cancellation)
8. [Buy a membership](#journey-8-buy-a-membership)
9. [Book in a priority window](#journey-9-book-in-a-priority-window)
10. [Send a private-hire enquiry](#journey-10-send-a-private-hire-enquiry)

For staff:

11. [Log in to the staff area](#journey-11-log-in-to-the-staff-area)
12. [Create or edit a screening](#journey-12-create-or-edit-a-screening)
13. [Add a film from TMDb](#journey-13-add-a-film-from-tmdb)
14. [Take an in-venue booking](#journey-14-take-an-in-venue-booking)
15. [Cancel or refund a booking](#journey-15-cancel-or-refund-a-booking)
16. [Cancel a screening](#journey-16-cancel-a-screening)
17. [View the sales dashboard](#journey-17-view-the-sales-dashboard)
18. [Buy a gift voucher](#journey-18-buy-a-gift-voucher) (also for the cinema-goer)

In the staff journeys, "a staff member" means anyone who holds the permission that action needs (see [4.9](architecture.md#49-staff)).

## Journey 1: Browse and discover

Success: a customer can get from the landing page to a specific screening's seat selection without searching elsewhere or asking anyone.

| Step                        | Scenario                                                                                                                                                                               | MoSCoW |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Reel rows                   | Given screenings exist across categories, when the customer lands on the home page, then they are grouped into named rows (What's On, Coming Soon, discounted showings).               | Must   |
| Film detail                 | Given a film has upcoming screenings, when its page loads, then the synopsis, age rating and a click-to-play trailer (never autoplay) are shown.                                       | Must   |
| Access flags                | Given a screening has captions or audio description, when it appears in a listing, then that is visible without opening the detail page.                                               | Must   |
| Date and showtime picker    | Given a film's screenings span several dates, when the customer picks a date, then only that date's showtimes appear in the pill picker.                                               | Should |
| Private screenings hidden   | Given a screening is private, when the public browses, then it never appears.                                                                                                          | Must   |
| Cancelled screening hidden  | Given a screening is cancelled, when the public browses before its date, then it is absent from every listing and can't be booked.                                                     | Must   |
| Priority screenings visible | Given a screening isn't yet open to the public, when it appears in a listing, then it is greyed out with a text label saying who can book it and when, linking to the membership page. | Must   |
| Empty date                  | Given a chosen date has no showings, when it is displayed, then a clear empty state appears.                                                                                           | Could  |

The home page and the film page, drawn for a phone.

<img src="wireframes/07-phone-reel.png" alt="Phone wireframe of the home page: a date strip, a row of discounted showings, and today's films with showtime pills marked sales closed, seats left or Friends first" width="300"> <img src="wireframes/08-phone-film.png" alt="Phone wireframe of a film page: poster, age rating, the photo ID line, a trailer button, synopsis, a date strip and the day's showtimes with Choose seats buttons" width="300">

## Journey 2: Select seats and hold them

Success: no seat is ever double-booked under concurrent access, shown by an automated concurrency test and a manual two-tab check.

| Step                      | Scenario                                                                                                                                                                                                                    | MoSCoW |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Live grid                 | Given a screening page loads, when the seat grid renders, then every seat's live status is shown through `data-seat-status`, never a stale one.                                                                             | Must   |
| Outside section           | Given an area is closed for this screening, when the customer views the map, then its seats show as outside section and can't be selected.                                                                                  | Must   |
| Accessibility note        | Given the seat map is shown, when it loads, then it says the circle is reached by stairs only.                                                                                                                              | Should |
| Selecting                 | Given seats are available, when the customer taps them, then they are selected without a server call.                                                                                                                       | Must   |
| Ticket types              | Given seats are selected, when the customer proceeds, then each seat is given a ticket type (such as adult, student, OAP, young person or child) with its price shown, and infants can be added free without taking a seat. | Must   |
| Infants need an adult     | Given a booking has infants or Child tickets, when it has no ticket that doesn't need an adult, then it can't proceed and the customer is told why.                                                                         | Must   |
| Infants on suitable films | Given a film is rated 15 or 18, when the customer adds infants, then they are refused, since infants are only allowed on U, PG and 12A films.                                                                               | Must   |
| Ticket types by rating    | Given a film's rating, when ticket types are offered, then any type whose maximum age is below the film's minimum age isn't offered.                                                                                        | Must   |
| Proof reminder            | Given a booking includes a ticket type that needs proof, when the customer reaches checkout and the confirmation, then both remind them to bring proof of age or status.                                                    | Should |
| Companion ticket          | Given a Companion ticket is in the basket, when the rules are checked, then it needs a ticket that is neither child nor companion, and companions can't outnumber those.                                                   | Must   |
| Companion seat            | Given the customer picks a wheelchair space, when they choose the next seat, then the seats beside it are offered first, and sitting elsewhere gives a notice but isn't blocked.                                             | Should |
| Hold created              | Given seats are selected, when the customer proceeds, then the server re-validates and creates holds for the venue's hold time.                                                                                             | Must   |
| Conflict                  | Given a seat was taken in the gap, when the hold is attempted, then only the conflicting seats are flagged and the other selections are kept.                                                                               | Must   |
| Sales closed              | Given a screening is about to start, when the venue's online sales cut-off has passed, then it can't be booked online and the customer is told why.                                                                         | Must   |
| Extended at payment       | Given the customer chooses Pay, when the Stripe Checkout Session is created, then the holds are extended to the end of the session so the seats can't be sold to anyone else meanwhile.                                     | Must   |
| Amend                     | Given a customer has moved on to checkout, when they go back and change their seats, then the holds on removed seats are released and holds on the new seats are created in one step, without starting again.               | Must   |
| Seats never stuck         | Given a customer cancels or switches to different seats, when they do, then the previous seats are immediately available to everyone else.                                                                                  | Must   |
| Cancel                    | Given the customer decides not to continue, when they choose Cancel, then the hold is released immediately.                                                                                                                 | Must   |
| Expired mid-checkout      | Given a hold has expired, when payment is attempted, then the customer returns to the seat map with a plain explanation.                                                                                                    | Must   |
| Back button               | Given the browser's back button is used, when the seat grid reappears, then it re-fetches live state.                                                                                                                       | Should |
| Accessible seating        | Given a customer needs a wheelchair space or a companion seat, when they choose Accessible seating, then the map shows only those seats. | Should |
| Best available            | Given a number of tickets, when the customer chooses Best available, then the best free seats are held for them, and it works as a plain form post. | Should |
| Sales paused              | Given online sales are paused, when a customer tries to hold seats, then they are told sales are paused and given the box office number, while pending bookings can still finish. | Should |

The seat map on a phone: the whole room, one circle block, and the room again with the chosen seats badged.

<img src="wireframes/01-phone-whole-room.png" alt="Phone wireframe of the seat map: a seat counter, the stalls seat by seat, and the circle as three block tiles with seats left or Full" width="300"> <img src="wireframes/02-phone-circle-block.png" alt="Phone wireframe of one circle block, rows A to E, with two seats selected and sold seats crossed out" width="300"> <img src="wireframes/03-phone-seats-chosen.png" alt="Phone wireframe of the whole room again, with a 2 chosen badge on the circle left block and the summary bar reading 2 of 2 seats chosen" width="300">

The same seats as a plain form when JavaScript is off, and the desktop map with the live summary beside it.

<img src="wireframes/04-phone-no-javascript.png" alt="Phone wireframe of the seat map without JavaScript: a fieldset of checkboxes per row, with sold seats disabled" width="300">

<img src="wireframes/05-desktop.png" alt="Desktop wireframe of the seat map: stalls and circle on the left, and a Your seats panel on the right with a ticket type per seat, an infant counter, the total and the hold timer">

The seat and block states, each told apart by shape or text, never by colour alone.

<img src="wireframes/06-states-key.png" alt="Key to the seat states: available, selected, sold, outside section, wheelchair space, companion seat and out of use, plus the three block tile states on a phone" width="520">

## Journey 3: Add food and drink

Success: every `OrderItem` belongs to exactly one finalised booking, with the price recorded at the time, and is never orphaned or duplicated.

| Step             | Scenario                                                                                                                                         | MoSCoW |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ------ |
| Browse products  | Given checkout is open, when the customer views items, then drinks and snacks are shown with prices and allergens.                               | Must   |
| Add              | Given an item is added, when it is added, then an `OrderItem` attaches to the in-progress booking.                                               | Must   |
| Adjust           | Given a quantity changes, when it is changed, then the total reflects it, instantly if the live summary is built and on the next step otherwise. | Should |
| Seat or bar      | Given items are in the basket, when the customer continues, then they choose once whether it's brought to their seats or collected from the bar. | Must   |
| Seat delivery off | Given seat delivery is off for the screening, when the customer orders, then only bar collection is offered.                                    | Should |
| Order cutoff     | Given the screening starts within the venue's food cutoff, when the customer reaches the food step, then ordering is closed and they are told.   | Must   |
| Age-restricted   | Given an item has a minimum age, when it is in the basket, then the item, the order check and the confirmation say ID is checked on delivery.    | Should |
| Sold out         | Given an item is marked sold out, when the customer browses the menu, then it isn't offered.                                                     | Should |
| Skip             | Given the customer wants no food, when they skip the step, then checkout continues with tickets only.                                            | Must   |
| No JavaScript    | Given JavaScript is off, when the customer orders, then the food step works as a plain form.                                                     | Should |
| Survives payment | Given payment succeeds, when the booking is finalised, then every item is recorded with its unit price at that moment.                           | Must   |
| Service list     | Given a screening has orders, when staff open its service list, then each item is shown in walking order and moves through ordered, preparing and delivered, with each change logged. | Must   |
| Suggested items  | Given a film's page, when the food step loads, then a short list of popular items is offered first.                                              | Could  |
| Stock ledger     | Given a tracked product, when its movements and orders leave none, then it shows as sold out, and two customers can't both buy the last one. | Should |

Food and drink on a phone, and the service list staff use on a tablet during the screening.

<img src="wireframes/09-phone-food-and-drink.png" alt="Phone wireframe of food and drink: seat delivery or bar collection, items popular with this film, drinks and snacks with plus and minus buttons, and a running total" width="300">

<img src="wireframes/20-tablet-staff-service-list.png" alt="Tablet wireframe of the staff service list: seat delivery orders in walking order, each with Ordered, Preparing and Delivered buttons and a check-ID flag on age-restricted items">

## Journey 4: Register or log in

Success: no customer loses a seat hold by registering or logging in during checkout.

| Step                 | Scenario                                                                                                                        | MoSCoW |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Anonymous browsing   | Given no account, when a customer browses or selects seats, then nothing requires login yet.                                    | Must   |
| Gate at checkout     | Given an anonymous customer reaches online checkout, when they try to pay, then they are asked to register or log in.           | Must   |
| Anonymous-only pages | Given a logged-in customer, when they visit login or registration, then they are redirected away.                               | Must   |
| Email case           | Given an email is registered, when it is reused with different capitals, then it is rejected as a duplicate.                    | Should |
| Duplicate email      | Given an email is already registered, when someone reuses it, then registration is rejected with a clear message.               | Must   |
| Hold survives login  | Given holds exist under an anonymous session, when the customer logs in mid-checkout, then the holds reassign to their account. | Must   |
| Verification         | Given a new account, when registration completes, then a verification email is sent but the account works immediately.          | Should |

Log in during checkout, with the seats still held, and the register form with an inline error.

<img src="wireframes/15-phone-login.png" alt="Phone wireframe of Log in during checkout, with a note that the seats are still held" width="300"> <img src="wireframes/16-phone-register.png" alt="Phone wireframe of Create an account, with an inline error under the email field" width="300">

## Journey 5: Apply a voucher

Success: a voucher's balance never goes negative and only ever decreases when payment is confirmed.

| Step             | Scenario                                                                                                                                                           | MoSCoW            |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------- |
| Valid code       | Given a voucher has balance, when it is entered at checkout, then it is deducted following the order in 4.10.                                                      | Should            |
| Used-up code     | Given a voucher's balance is zero, when it is entered, then it is rejected with that reason.                                                                       | Must              |
| Partial cover    | Given a voucher covers only part of the total, when checkout completes, then the remainder is charged to Stripe and the voucher decreases only after confirmation. | Must              |
| Simultaneous use | Given one code is entered in two checkouts at once, when both pay, then the documented race window applies (see Known Issues).                                     | Won't (this time) |
| Promo code       | Given a valid promo code, when it is entered on check-your-order, then each ticket gets whichever is lower, the membership price or the promo price, rounded per ticket. | Should |
| Promo refused    | Given a code that has expired, been used up or doesn't apply to this booking, when it is entered, then it is refused with a plain reason. | Should |

The order check with a voucher applied and the balance left on it.

<img src="wireframes/10-phone-check-order.png" alt="Phone wireframe of Check your order: seats and ticket types, an infant, food, a voucher applied with the balance left on it, the amount to pay by card and the test-mode warning" width="300">

## Journey 6: Check out and pay

Success: the customer is never told a payment succeeded unless Stripe has confirmed it, and always knows what happened and what to do next.

| Step                       | Scenario                                                                                                                                                                                                                                                                                                               | MoSCoW |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Seats re-validated         | Given a hold exists, when the customer proceeds to checkout, then the server re-checks the seats are still free.                                                                                                                                                                                                       | Must   |
| Going back                 | Given the customer is in checkout, when they use the back button or a Change link, then they return to the previous step with their selections intact and can amend them before paying.                                                                                                                                | Must   |
| Policy shown before paying | Given the customer is about to pay, when the total is displayed, then the cancellation policy is shown beside it.                                                                                                                                                                                                      | Should |
| Live summary               | Given seats, items or a voucher change, when they do, then the displayed total, with a line per ticket type, updates immediately and is recalculated by the server at payment (4.20).                                                                                                                                  | Could  |
| Basket kept                | Given the customer proceeds to checkout, when they go back, then ticket types, infants, food and drink and any voucher entered are still there, because they are stored on the pending booking.                                                                                                                        | Must   |
| Sent to Stripe             | Given a non-zero total, when the customer chooses Pay, then they are taken to Stripe's hosted page, and confirmation comes only from Stripe's webhook (4.13).                                                                                                                                                          | Must   |
| Confirming                 | Given the customer returns before the webhook has arrived, when the page loads, then a "confirming your payment" message updates itself, and success is shown only once the booking is paid.                                                                                                                           | Must   |
| Payment succeeds           | Given the verified success webhook arrives, when it is processed, then the holds convert and are deleted, the voucher decreases, `amount_charged_pence` is stored, and the customer sees a confirmation with a prominent booking reference, the screening details, what to do on arrival, and the cancellation policy. | Must   |
| Payment not completed      | Given the customer returns without paying (the cancel link or a closed tab), when they come back, then the seats are still held, the time left is shown and Try again is offered.                                                                                                                                      | Must   |
| Declined card              | Given a card is declined, when it happens on Stripe's page, then Stripe shows the reason and lets the customer try another card, and the booking stays pending.                                                                                                                                                        | Should |
| Payment after seats lost   | Given a payment succeeds after the holds were lost and the seats resold, when the webhook is processed, then it is refunded automatically and the customer is told.                                                                                                                                                    | Should |
| Zero total                 | Given a voucher covers the full total, when checkout completes, then the booking is marked paid without contacting Stripe, with an identical confirmation screen.                                                                                                                                                      | Must   |
| Dropped connection         | Given the customer returns and the booking is still pending, when they try again, then the Checkout Session's real status is checked with Stripe first, so no one is charged twice.                                                                                                                                    | Should |
| Paid twice                 | Given a booking already paid, when a second payment arrives for it, then the second is refunded automatically and listed for staff. | Must   |
| Lost webhook               | Given a pending booking whose session was paid but no webhook arrived, when staff choose Check with Stripe or the scheduled check runs, then it is confirmed exactly once. | Must   |
| Double submit              | Given the customer presses Pay twice, when the second request arrives, then no second Checkout Session is made. | Must   |
| Confirmed once             | Given a confirmation fails halfway, when the booking is checked, then nothing partial was saved, and confirming a paid booking again changes nothing. | Must   |
| Already booked             | Given a customer already has a paid booking for the screening, when they reach check-your-order, then a notice links to it without stopping them. | Could  |
| Phone ticket               | Given a paid booking, when the confirmation shows, then it has a QR code holding only the reference and an Add to calendar file. | Could  |
| Email sent once            | Given a confirmation is due, when it can't be sent, then the booking still stands, the email is retried, and only one confirmation is ever sent. | Must   |

The order check, then the four pages a customer can land on after Stripe: confirming, not completed, seats lost and refunded, and booking confirmed.

<img src="wireframes/10-phone-check-order.png" alt="Phone wireframe of Check your order: seats and ticket types, an infant, food, a voucher applied with the balance left on it, the amount to pay by card and the test-mode warning" width="300"> <img src="wireframes/11-phone-confirming-payment.png" alt="Phone wireframe of Confirming your payment: a spinner, a note not to pay again, the booking summary and a Check again button" width="300"> <img src="wireframes/12-phone-payment-not-completed.png" alt="Phone wireframe of Payment not completed: the seats still held with the time left, and Try again, Change my seats and Release my seats buttons" width="300">

<img src="wireframes/13-phone-seats-lost-refunded.png" alt="Phone wireframe of We couldn't keep your seats: the payment arrived after the hold ran out and has been refunded" width="300"> <img src="wireframes/14-phone-booking-confirmed.png" alt="Phone wireframe of Booking confirmed: the reference, the itemised booking, what to do on the night and links to My bookings and What's on" width="300">

## Journey 7: Manage my bookings and request a cancellation

Success: a customer can see every booking and request a cancellation without phoning, except inside the cutoff, where they are told clearly how to reach the venue.

| Step                        | Scenario                                                                                                                                                                                                                                                                                                               | MoSCoW |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| List                        | Given a logged-in customer, when they open My Bookings, then all their bookings are shown with status.                                                                                                                                                                                                                 | Must   |
| Detail                      | Given a booking, when it is opened, then the screening, seats, items, amount charged and reference are shown, using stored figures, not recalculated ones.                                                                                                                                                             | Must   |
| Request outside cutoff      | Given an upcoming booking more than the cutoff hours away, when the customer requests cancellation, then the booking becomes `cancellation_requested` and they are told staff will confirm.                                                                                                                            | Should |
| Inside cutoff               | Given a booking inside the cutoff window, when the customer opens the cancellation page, then no request form is offered, and the venue's phone number and opening hours are shown.                                                                                                                                    | Should |
| Staff decision              | Given a staff member approves a request, when they confirm it, then a voucher for the booking's value, food and drink included, minus any cancellation fee is issued, the seats are released immediately, the status updates, and the action is logged with a reason. A card refund instead is a Manager's exception, also logged with a reason. | Should |
| Request declined            | Given Front of House decline a request, when they record a note, then the booking returns to paid, the customer is told, and the action is logged with the staff member's name.                                                                                                                                        | Should |
| Past or cancelled           | Given a booking is past or already cancelled, when it is viewed, then no cancellation option is shown.                                                                                                                                                                                                                 | Should |
| Grace period after purchase | Given a customer cancels within minutes of booking, when inside the cutoff, then the request is still allowed.                                                                                                                                                                                                         | Could  |
| Download my data            | Given a logged-in customer, when they ask for their data, then they get a file of their account details and bookings, and nothing about anyone else. | Should |
| Delete my account           | Given a customer deletes their account, when it is done, then they can't log in, and their bookings stay for the venue's records with no customer attached (4.21). | Should |

My bookings, the cancellation request form, and the three outcomes of a request.

<img src="wireframes/17-phone-my-bookings.png" alt="Phone wireframe of My bookings: Upcoming, Past and Vouchers tabs, each booking with its status, reference and a Request a cancellation button" width="300"> <img src="wireframes/18-phone-request-cancellation.png" alt="Phone wireframe of Request a cancellation: the booking, what happens next with the voucher amount, an optional reason and Send request" width="300"> <img src="wireframes/19-phone-cancellation-outcomes.png" alt="Phone wireframe of the three outcomes of a cancellation request: received, approved with a voucher, and declined with the staff note" width="300">

## Journey 8: Buy a membership

Success: membership validity is always a plain expiry-date check, never a staff judgement.

| Step          | Scenario                                                                                                                                                     | MoSCoW |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------ |
| View tiers    | Given a logged-in customer, when they view membership, then each tier's price and benefits are clear.                                                        | Must   |
| Purchase      | Given a tier is selected, when payment succeeds, then a `MembershipPurchase` is recorded and the tier and an expiry one year ahead are set on their profile. | Must   |
| Lapsed        | Given the expiry has passed, when the customer views their profile, then a renewal prompt appears and nothing is charged automatically.                      | Must   |
| Not completed | Given a purchase isn't completed on Stripe's page, when the customer returns, then the same pattern as journey 6 applies.                                    | Should |
| Paying twice  | Given a customer is already a member, when a second membership payment reaches us (the same purchase again, or another tier bought in a second tab), then it is refunded automatically, their membership is unchanged, and staff see it with the other second payments. | Should |
| Withdrawal    | Given a membership was bought in the last 14 days and no booking has used it, when staff refund it, then the card is refunded and the tier and expiry reset. | Should |
| Free ticket   | Given a member with a free ticket left this year, when they book, then the cheapest eligible ticket is free, counted once paid and given back if the booking is cancelled. | Should |

## Journey 9: Book in a priority window

Success: the boundary (`now >= public_onsale_at - priority_booking_hours`) is enforced to the second, with no off-by-one or timezone error, and has its own test at that exact moment.

| Step            | Scenario                                                                                                                                                                       | MoSCoW |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------ |
| Eligible member | Given a member's priority hours cover the gap, when they book, then it succeeds.                                                                                               | Must   |
| Not eligible    | Given a non-member or lower tier, when they try before the public on-sale, then booking is blocked with an "opens at" message, and the screening stays visible and greyed out. | Must   |
| Public on-sale  | Given the public on-sale time has passed, when anyone books, then it succeeds.                                                                                                 | Must   |
| Friends only    | Given no public on-sale time is set, when a non-member tries at any time, then it remains blocked and is labelled "Friends only".                                              | Must   |

## Journey 10: Send a private-hire enquiry

Success: enquiry capture and the visibility rules for the resulting private screening work. Quoting and invoicing are out of scope.

| Step                 | Scenario                                                                                                                      | MoSCoW |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------ |
| Submit               | Given a prospective hirer fills in the form, when it is submitted, then an `EnquiryRequest` is created.                       | Must   |
| Staff list           | Given enquiries exist, when staff open the venue area, then they appear in one list.                                          | Must   |
| Conversion           | Given terms are agreed, when staff create a private screening, then the enquiry links to it.                                  | Should |
| Hidden               | Given a private screening exists, when the public browses, then it never appears.                                             | Must   |
| Still blocks overlap | Given a private screening occupies a slot, when staff try to schedule a public one over it, then the overlap rule rejects it. | Must   |

## Journey 11: Log in to the staff area

Success: no customer-facing page ever links to staff tooling, checked by crawling every customer template for `/staff/`.

| Step                  | Scenario                                                                                                                                  | MoSCoW |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Separate login        | Given a staff member visits `/staff/` logged out, when the page loads, then a login page distinct from the customer site appears.         | Must   |
| Direct access blocked | Given any staff URL, when it is requested while logged out, then the user is redirected to the staff login.                               | Must   |
| Permission-gated      | Given a logged-in staff member lacking a permission, when they request that action, then it is refused, not just hidden in the interface. | Must   |
| No public link        | Given any customer page, when it is rendered, then nothing links to `/staff/`.                                                            | Must   |
| Rate limits           | Given repeated attempts at logging in, registering, resetting a password, holding seats or entering a promo or voucher code, when a limit is passed, then a plain 429 page explains it in one line. | Should |
| Staff second step     | Given an account with any staff permission, when it logs in, then it is asked for a code from an authenticator app, and customers never are. | Could  |
| Needs attention       | Given pending bookings with an old session or refunded duplicate payments, when staff open the needs-attention page, then each is listed with its action, and the staff menu shows the total. | Should |
| Deactivate an account | Given a customer account, when staff deactivate it with a reason, then it can't log in, its bookings stay, and the action is logged. | Could  |

## Journey 12: Create or edit a screening

Success: the no-overlap rule holds on every save, not only on creation, and edits never change what a past booking shows.

| Step               | Scenario                                                                                                                                                      | MoSCoW |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Overlap rejected   | Given a screening overlaps another on the same screen, including its trailer and turnaround time, when it is saved, then it is rejected with a clear message. | Must   |
| Runtime changed    | Given a film's runtime changes so an upcoming screening would overlap, when staff save, then each clash is listed with a link to move it.                     | Should |
| Valid save         | Given no overlap, when it is saved, then it appears immediately in staff and (if public) customer listings.                                                   | Must   |
| Price table        | Given staff choose a ticket class, when the form loads, then a price for each ticket type is pre-filled from the class default and each line can be edited.   | Must   |
| Price edited later | Given a paid booking exists, when a ticket price on that screening is later edited, then the booking still shows the amount charged at the time.              | Must   |
| Seat delivery off  | Given a screening with no table service, when the Manager turns seat delivery off for it, then customers booking it are offered bar collection only.         | Should |

The screening setup page for a tablet. It's a Django admin page for Managers, drawn to settle the fields and wording ([wireframe brief](wireframes.md), screen 16).

<img src="wireframes/23-tablet-staff-screening-setup.png" alt="Tablet wireframe of a new screening form: film, screen, date and start with the calculated end time, the seating layout, areas to close, a ticket class with a price per ticket type, and seat delivery">

## Journey 13: Add a film from TMDb

Success: nothing from TMDb is saved without a person confirming it, the age rating especially.

| Step             | Scenario                                                                                                                                              | MoSCoW |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Search           | Given staff search by title, when results return, then a list with poster, title and year is shown.                                                   | Must   |
| Review           | Given a result is picked, when it is fetched, then the synopsis, runtime, trailer and UK age rating appear on a review screen and are not auto-saved. | Must   |
| Confirm          | Given staff confirm, when it is saved, then it is stored locally and not re-queried unless refreshed.                                                 | Must   |
| TMDb unreachable | Given TMDb errors or times out, when it does, then a specific message and a retry are shown.                                                          | Must   |
| No TMDb entry    | Given an event with no listing, when staff add it manually, then every field can be filled in by hand with no TMDb ID.                                | Must   |
| Refresh          | Given staff refresh a film, when it runs, then the same review step applies.                                                                          | Should |

## Journey 14: Take an in-venue booking

Success: `stripe_payment_intent_id` stays empty on every in-venue booking, so the two payment paths never cross.

| Step            | Scenario                                                                                                                                                               | MoSCoW |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Shared flow     | Given a walk-up customer, when staff complete the sale, then the same hold, booking and discount order apply, including a ticket type for each seat and any infants.   | Must   |
| Flags set       | Given the customer pays on the venue's card terminal, when staff mark it paid, then channel, payment method and `created_by` are set and no Stripe payment is created. | Must   |
| Member discount | Given the customer wants their discount, when staff look up their account by email, then the booking links to it.                                                      | Should |
| Anonymous sale  | Given the customer gives no details, when the sale completes, then the booking has no user.                                                                            | Must   |
| Check-in        | Given a customer arrives with their reference, when staff find the booking and check the party in, then the booking records who did it and when, and the action is logged. | Must   |
| Guest list      | Given a screening, when staff open its guest list, then every booking is listed with seats, ticket types, proof reminders, food and check-in, ready to print or download. | Should |
| Find a booking  | Given a reference typed in any case, with spaces or without its RGL- prefix, or part of an email address, when staff search, then the booking is found with its status, seats and actions. | Must   |
| Impossible reference | Given a typed reference containing 0, O, 1, I or L, when staff search, then one plain line says references never contain those characters. | Should |
| Till reconciliation | Given a day's in-venue card sales, when staff type in the terminal's total and close the day, then the difference shows, a Manager signs it off, and it can't be edited after. | Could  |
| Complimentary   | Given a ticket to give away, when a permitted staff member issues it with a reason, then the booking is complimentary, nothing is charged and the action is logged. | Could  |

Check-in on a phone: finding a booking by its reference. The till itself isn't drawn yet.

<img src="wireframes/22-phone-staff-check-in.png" alt="Phone wireframe of staff check-in: find a booking by reference or email, see its seats and ticket types, and check in" width="300">

## Journey 15: Cancel or refund a booking

Success: every cancellation or refund has a required reason and a named staff member, and the seats are available to sell again at once.

| Step                 | Scenario                                                                                                                                                                 | MoSCoW |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------ |
| Permission check     | Given a staff member, when they try to cancel, refund or issue a voucher, then each action requires its own permission.                                                  | Must   |
| Voucher route        | Given a booking is cancelled with a voucher, when it is processed, then a voucher for the amount charged is issued and the action is logged with a reason.               | Must   |
| Card refund          | Given a card refund is chosen, when it is processed, then Stripe's refund is called directly, the status becomes `refunded`, and the action is logged with a reason.     | Must   |
| Part-paid by voucher | Given a booking was part-paid with a voucher, when it is refunded, then the card amount goes back to the card and the voucher amount is restored to the voucher.         | Should |
| Seats released       | Given the cancellation is confirmed before the screening, when it completes, then the seats are released immediately (`released_at` is set) and can be booked again.     | Must   |
| After the screening  | Given the screening has already happened, when a goodwill refund is made, then the money is handled and no seat is released.                                             | Could  |
| Any time             | Given a booking inside the customer cutoff, when a staff member cancels it at the customer's request by phone, then it works, since the cutoff only limits self-service. | Must   |
| Move seats           | Given a paid booking, when staff move it to other seats in the same screening with a reason, then the tickets and prices stay the same, the old seats are released and a new confirmation is sent. | Should |
| Part refund          | Given a paid booking, when a Manager refunds some tickets or food lines from the guest list with a reason, then each gets a `Refund` row for its snapshotted amount, to the card first and then the voucher, the customer is emailed, and a failed one is retried and listed for staff. | Should |

The cancellation queue on a tablet, with the manager-only refund and the recent decisions from the audit log.

<img src="wireframes/21-tablet-staff-cancellation-requests.png" alt="Tablet wireframe of the staff cancellation queue: a request with Approve, Decline and a manager-only Refund to card, and the recent decisions from the audit log">

## Journey 16: Cancel a screening

Success: the number of customer outcomes (voucher or refund) always equals the number of bookings that existed, with no one missed or paid twice.

| Step               | Scenario                                                                                                                                                                     | MoSCoW |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Batch              | Given a screening with bookings is cancelled, when it is triggered, then every booking is cancelled and its seats released.                                                  | Must   |
| Customer's choice  | Given the batch has run, when each customer is contacted, then a refund to the original payment is made by default, a voucher is available instead, and the choice is recorded on the `Cancellation`. | Must   |
| One log entry each | Given the batch completes, when it is reviewed, then one audit entry exists per affected booking.                                                                            | Must   |
| No bookings        | Given a screening has none, when it is cancelled, then it simply cancels.                                                                                                    | Should |
| Fee                | Given a customer cancels and the venue sets a fee, when the voucher is issued, then the fee is deducted and recorded.                                                        | Could  |

## Journey 17: View the sales dashboard

Success: figures can never drift from the underlying data, because nothing is stored twice.

| Step              | Scenario                                                                                                                           | MoSCoW |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Live revenue      | Given the dashboard loads, when it renders, then revenue by day, week and month is computed from stored `amount_charged_pence`.    | Must   |
| Occupancy         | Given a booking is cancelled or refunded, when it is, then occupancy counts only unreleased seats.                                 | Must   |
| Paid only         | Given top sellers are shown, when they are computed, then only paid bookings count.                                                | Must   |
| Discounts         | Given discounts and vouchers redeemed are shown, when they are computed, then they match the paid bookings.                        | Should |
| Sold and released | Given a seat was sold then released, when sell-through is analysed, then the original demand can still be seen.                    | Could  |
| Ticket mix        | Given the dashboard loads, when sales are broken down, then tickets sold by type (adult, student, OAP, child, infant) can be seen. | Could  |
| Attendance        | Given screenings with checked-in bookings, when the attendance report loads, then tickets checked in, tickets sold and the no-show rate show per screening, film and day. | Should |
| Occupancy         | Given a screening, when the occupancy report loads, then seats sold show against bookable seats, leaving out closed areas and seats out of use. | Should |
| Excel export      | Given any report, when it is downloaded for a date range, then the `.xlsx` file holds the same rows as the page. | Should |
| Reconciliation    | Given a date range, when the reconciliation report loads, then its totals equal the sum of the bookings it covers, with fees, refunds and disputes shown. | Should |
| Accounting CSV    | Given the reconciliation report, when it is downloaded as CSV, then each ticket, food line and refund is a row with net, VAT and gross that add up to the totals. | Could  |

## Journey 18: Buy a gift voucher

Success: a voucher only becomes usable after Stripe confirms payment, and its balance always matches what was paid.

| Step                  | Scenario                                                                                                                                                                                                                               | MoSCoW            |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------- |
| Choose an amount      | Given a logged-in customer opens the gift voucher page, when they choose a button amount or enter another whole-pound amount, then it must be within the smallest and largest values the venue sets (£10 and £100 to start).           | Must              |
| Pay                   | Given an amount is chosen, when the customer chooses Pay, then an inactive voucher is created and payment follows the same pattern as journey 6.                                                                                       | Must              |
| Activated once        | Given the success webhook arrives, when it is processed, then the voucher is activated, the code is shown and emailed to the purchaser, and a repeated event changes nothing.                                                          | Must              |
| Payment not completed | Given the customer returns from Stripe without paying, when they come back, then no usable voucher exists and they can try again. A declined card is handled on Stripe's page and this site never sees it (same pattern as journey 6). | Must              |
| Spend it              | Given an active purchased voucher, when anyone enters the code at checkout, then it behaves as in journey 5.                                                                                                                           | Must              |
| Gift message          | Given the purchaser is giving it away, when they add a short message, then a printable voucher page shows it.                                                                                                                          | Could             |
| Guest purchase        | Given no account, when someone wants to buy a voucher, then they are asked to register first.                                                                                                                                          | Won't (this time) |

---

[README](../README.md) · [2. Research →](research.md)
