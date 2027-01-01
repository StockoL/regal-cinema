# 5. Core features

Each app's customer-facing and staff-facing features, following from the [data model](architecture.md) and the [user journeys](user_stories.md).

## Permission model

There are two kinds of user: registered customers and staff. A superuser grants staff status (`is_staff`), and there's no public way to become staff. What staff can do is set by individual permissions, bundled into groups (see [4.9](architecture.md#49-staff)). Below, "Front of House" and "Manager" mean who holds the permission by default. A venue can move any permission between groups in the admin.

Staff don't use Django's built-in `/admin` for day-to-day work. It exposes every field on every model, which is more power, and more room for accidental mistakes, than daily duties need, and it doesn't match the rest of the site or guide someone unfamiliar with Django through their tasks. The day-to-day tools are custom pages instead, built with the same templates and design system as the public site and gated by permission checks: the till for in-venue bookings, check-in, the cancellation queue, the food and drink service list and screening occupancy, along with the venue settings, which have their own page so every change is logged with a reason. The admin is for back-office configuration that changes rarely: the catalogue, ticket types and classes, seating layouts, and users and groups. Anything done there that's sensitive goes through the same service functions as the custom pages, so the audit log is written either way.

Anything financial or sensitive (a refund, a cancellation, a voucher issued) is recorded in the audit log with who did it and why. See [4.9](architecture.md#49-staff).

Staff accounts sign in with a second step, a code from an authenticator app, and repeated attempts at signing in are rate limited for everyone ([4.29](architecture.md#429-abuse-controls-and-staff-sign-in)).

## 5.1 `screenings`

Customer-facing:

- Browse current and upcoming screenings, filterable by date, each showing its ticket class (for example Silver Screen or Family Super Saver) and prices by ticket type
- Film detail page (synopsis, trailer, age rating, captioned and audio-described indicators)
- Seat selection on an interactive seating plan of stalls and circle, with a ticket type for each seat
- An "Accessible seating" filter for wheelchair spaces and companion seats, and "Best available" for a number of tickets, which works as a plain form ([4.17](architecture.md#417-accessibility-implementation))
- Priority screenings shown greyed out with who can book them and when
- Cancelled screenings left out of every listing, with a plain "This screening has been cancelled" page for anyone following an old link ([4.11](architecture.md#411-business-rule-screening-cancellation))

Staff-facing:

- Front of House: see a screening's current seat occupancy at a glance
- Manager: search TMDb and add a film to the local catalogue, reviewing and confirming the fetched details (including age rating) before saving. See [4.15](architecture.md#415-tmdb-integration)
- Manager: add a film by hand for anything without a TMDb entry, or refresh an existing film's cached details
- Manager, in the admin: create, edit or cancel a screening (film, screen, date and time, prices by ticket type, ticket class, priority booking window, private or public). The prices and any closed areas are edited on the screening's own page. The model's validation prevents overlapping screenings on a screen, and shows the clash as an error on the form. Cancelling one goes through the same service as a staff page would, so it starts the [screening cancellation flow](architecture.md#411-business-rule-screening-cancellation)
- Manager, in the admin: mark a screening private for a confirmed private hire, which hides it from public listings and blocks public online booking ([4.19](architecture.md#419-private-hire-and-screening-visibility))
- Manager, in the admin: choose a screening's seating layout, and close an area such as the circle for a quiet screening ([4.1](architecture.md#41-screenings))
- Manager, in the admin: manage ticket classes, their default prices, the ticket types and the seating layouts ([4.18](architecture.md#418-ticket-classes-membership-tiers-and-priority-booking))

## 5.2 `bookings`

Customer-facing:

- Seat selection with a short-lived hold (see [4.8](architecture.md#48-core-flow-seat-selection-and-holds))
- Going back to amend seats, ticket types, infants or food and drink before paying
- Checkout: seats, concessions and voucher or discount, then Stripe payment
- A promo code on check-your-order, for tickets only, which never stacks with membership: each ticket gets the lower price ([4.10](architecture.md#410-business-rule-discount-and-voucher-order))
- Resending their own booking confirmation, limited to a few times
- Order confirmation showing the booking reference, which works as a ticket on a phone, and booking history with cancellation requests on their profile
- As a stretch, a QR code on the confirmation holding only the reference, and an "Add to calendar" file

Staff-facing:

- Front of House: create a booking for a walk-up customer by card, with no email or account needed, using the same seat map, ticket types, concessions and discount rules as the online flow ([4.14](architecture.md#414-payment-methods-and-till-reconciliation))
- Front of House: view the bookings for a screening, for door and headcount purposes
- Front of House: view a single booking in full (seats, ticket types, concessions, payment status), to resolve a customer query at the door or by phone
- Front of House: find a booking by its reference or the customer's email, and check the party in, which records who did it and when ([4.2](architecture.md#42-bookings))
- Front of House: review customer cancellation requests, and approve them with a voucher or decline them, with a note required either way. Both are logged ([4.22](architecture.md#422-customer-cancellations-and-refunds))
- Manager: refund to the original card, including the exception for a cancellation the customer started, and cancel or refund any booking. Seats are released immediately and the action is logged
- Front of House: "Check with Stripe" on a pending booking whose Checkout Session is more than five minutes old ([4.32](architecture.md#432-when-things-go-wrong))
- Front of House: a guest list for each screening, to print or download for the door
- Front of House: deactivate a customer account with a reason, and see every booking under one email address
- Front of House: one search box for a reference, whatever its case or spacing and with or without its `RGL-` prefix, or part of an email address, and a timeline on each booking
- Manager: move a paid booking to other seats in the same screening, with a reason
- Manager: refund individual tickets or food lines, with a reason ([4.32](architecture.md#432-when-things-go-wrong))
- Manager: issue complimentary tickets through in-venue booking, with a required reason ([4.14](architecture.md#414-payment-methods-and-till-reconciliation))
- Front of House: close the day's till reconciliation against the card terminal's total, for a Manager to sign off
- Front of House: see a dispute flag on a booking, and resend any email

## 5.3 `concessions`

Customer-facing:

- Order food and drink ahead for any booking, in the same checkout as the tickets, up to the venue's cutoff before the start ([4.3](architecture.md#43-concessions))
- Choose once per booking whether it's brought to the seats during the adverts or collected from the bar
- See each item's allergens, and which items need ID on delivery or collection
- The food step is optional, can be skipped, and works without JavaScript

Staff-facing:

- Front of House: the service list for each screening, seat deliveries in walking order and bar collections by reference, moving each item from ordered to preparing to delivered, with every change logged. It refreshes itself every 20 seconds, keeping the place on the page ([4.3](architecture.md#43-concessions))
- Front of House: mark an item sold out for today, which takes it off the online menu until it's switched back on
- Manager: manage the product catalogue (add, edit or retire items, prices, allergens and age limits)
- Front of House: stock on the Food and drink page, with a low-stock flag and a form to record deliveries, waste and counts, every movement logged ([4.3](architecture.md#43-concessions))
- Manager: turn seat delivery off for one screening, such as a live event ([4.1](architecture.md#41-screenings))

## 5.4 `membership`

Customer-facing:

- Buy or renew a Friend membership tier, with the discount and priority booking window applying immediately ([4.18](architecture.md#418-ticket-classes-membership-tiers-and-priority-booking))
- Book a screening during its priority window, if their tier covers it
- Buy a gift voucher, for a preset or whole-pound amount within the venue's limits ([4.26](architecture.md#426-gift-vouchers))
- Enter a gift voucher code at checkout

Staff-facing:

- Front of House: view a member's tier and expiry if a query comes up
- Front of House: view a gift voucher's status and remaining balance, but not issue or refund it
- Manager: issue a voucher by hand
- Manager: create and manage promo codes and their eligibility rules, every change logged ([4.4](architecture.md#44-membership))
- Manager: refund a membership or an unspent gift voucher within 14 days of purchase, under the rule in [4.22](architecture.md#422-customer-cancellations-and-refunds). A refunded membership resets the member's tier and expiry

## 5.5 `venue`

Customer-facing:

- Static pages: About, an accessibility statement with its known issues and the box office number, Membership terms
- Private hire and event enquiry form
- A privacy page in plain English, and from the account page, downloading your data or deleting your account ([4.30](architecture.md#430-personal-data))

Staff-facing:

- Front of House: view and update the status of enquiries (new, contacted, booked, declined), and see which `Screening` an enquiry became ([4.19](architecture.md#419-private-hire-and-screening-visibility))
- Manager, on the venue settings page: edit the venue settings with a reason, each change logged with its old and new values (cancellation cutoff and fee, withdrawal period, hold length, online sales cut-off, trailer and turnaround times, gift voucher limits, food order cutoff, bar collection lead time, seat delivery default, most tickets per booking, phone number, address and opening hours). Pausing online sales has its own page ([4.23](architecture.md#423-venue-settings-and-what-is-law-versus-policy))

## 5.6 `staff`

- Manager: sales overview with revenue by day, week and month, revenue and occupancy by screening, tickets sold by type, top-selling concessions, and total vouchers redeemed
- Manager: audit log, a searchable and filterable list of refunds, cancellations and vouchers issued, with who did it and why
- Manager: attendance, occupancy, reconciliation and payment cost reports, each filtered by date and downloadable as an Excel file, with reconciliation also as an accounting CSV ([4.28](architecture.md#428-reports-and-exports))
- Front of House and Manager: the needs-attention page, with its count in the staff menu ([4.32](architecture.md#432-when-things-go-wrong))
- This app has nothing customer-facing. It exists to support the other apps.

---

[← 4. System architecture and data model](architecture.md) · [README](../README.md) · [6. Development log and engineering phases →](development_log.md)
