# 4. System architecture and data model

I've split the project into seven Django apps, each covering one area of the domain. That keeps each app's models and logic focused on one job, and means some of them (`concessions`, `membership`) could be reused on another project with little change.

Within each app, logic goes in one place per kind. Models hold the data rules and validation that must always be true, such as the no-overlap check on a screening or the unique seat constraint. A `services.py` module holds business logic that touches more than one model or app, such as creating holds, pricing a booking in the order from 4.10, or finalising a booking from a Stripe webhook. Views handle the request, call a service and choose a response, and templates only present what they're given. That makes a rule like the discount order something I can test directly, without going through a page.

| App           | Responsibility                                                                                                     |
| :------------ | :----------------------------------------------------------------------------------------------------------------- |
| `accounts`    | The email-login user model, and profile data: membership tier and expiry                                           |
| `screenings`  | The venue's catalogue: films, screens, seats, ticket classes and types, and scheduled screenings with their prices |
| `bookings`    | The transactional core: bookings, the seats attached to them, and seat holds                                       |
| `concessions` | Bar and snack products, and the items attached to a booking                                                        |
| `membership`  | Membership tiers and gift vouchers                                                                                 |
| `venue`       | Static site content, private hire enquiries, and the venue's settings                                              |
| `staff`       | Staff-only tooling that cuts across the other apps: audit log and sales reporting                                  |

## Contents

- [4.1 `screenings`](#41-screenings)
- [4.2 `bookings`](#42-bookings)
- [4.3 `concessions`](#43-concessions)
- [4.4 `membership`](#44-membership)
- [4.5 `accounts`](#45-accounts)
- [4.6 `venue`](#46-venue)
- [4.7 Relationship overview](#47-relationship-overview)
- [4.8 Core flow: seat selection and holds](#48-core-flow-seat-selection-and-holds)
- [4.9 `staff`](#49-staff)
- [4.10 Business rule: discount and voucher order](#410-business-rule-discount-and-voucher-order)
- [4.11 Business rule: screening cancellation](#411-business-rule-screening-cancellation)
- [4.12 Note: staff system separation beyond this submission](#412-note-staff-system-separation-beyond-this-submission)
- [4.13 Business rule: payment lifecycle (online)](#413-business-rule-payment-lifecycle-online)
- [4.14 Payment methods and till reconciliation](#414-payment-methods-and-till-reconciliation)
- [4.15 TMDb integration](#415-tmdb-integration)
- [4.16 Authentication and registration flow](#416-authentication-and-registration-flow)
- [4.17 Accessibility implementation](#417-accessibility-implementation)
- [4.18 Ticket classes, membership tiers and priority booking](#418-ticket-classes-membership-tiers-and-priority-booking)
- [4.19 Private hire and screening visibility](#419-private-hire-and-screening-visibility)
- [4.20 Live booking summary ("Ledger")](#420-live-booking-summary-ledger)
- [4.21 Data integrity and deletion policy](#421-data-integrity-and-deletion-policy)
- [4.22 Customer cancellations and refunds](#422-customer-cancellations-and-refunds)
- [4.23 Venue settings, and what is law versus policy](#423-venue-settings-and-what-is-law-versus-policy)
- [4.24 Project structure](#424-project-structure)
- [4.25 URL conventions](#425-url-conventions)
- [4.26 Gift vouchers](#426-gift-vouchers)
- [4.27 Payments behind one interface](#427-payments-behind-one-interface)
- [4.28 Reports and exports](#428-reports-and-exports)
- [4.29 Abuse controls and staff sign-in](#429-abuse-controls-and-staff-sign-in)
- [4.30 Personal data](#430-personal-data)
- [4.31 Backups and restoring](#431-backups-and-restoring)
- [4.32 When things go wrong](#432-when-things-go-wrong)
- [4.33 Performance](#433-performance)
- [4.34 Scaling notes](#434-scaling-notes)
- [4.35 Choices I didn't make](#435-choices-i-didnt-make)

## 4.1 `screenings`

- `Film`: `tmdb_id` (nullable, see 4.15), `title`, `slug` (unique, for the film's public URL, see 4.25), `synopsis`, `poster_path`, `trailer_key`, `age_rating` (blank until staff confirm it, and only left blank for a film the BBFC hasn't classified), `age_rating_source` (checked against the BBFC, from TMDb only, or not classified by the BBFC), `content_advice` (optional, a short line shown with the rating, such as "Includes themes of abuse"), `duration_minutes`, `is_active`, `tmdb_fetched_at` and `tmdb_fields` (when TMDb was asked and which fields hold its content). It's filled from the TMDb API and cached locally instead of being queried on every page load. See [4.15](#415-tmdb-integration).
- `Screen`: `name`, `is_active`. A screen has no capacity of its own. A screening's capacity is the set of seats it uses, below.
- `SeatingLayout`: `screen` (FK), `name`, `is_default`. One arrangement of the stalls, such as standard rows or tables. Layouts are made in the Django admin or loaded by the `seed_seats` command. I'm not building a visual layout editor. Two are seeded: standard stalls and tables.
- `Seat`: `screen` (FK), `layout` (nullable FK to `SeatingLayout`), `area` (stalls or circle), `row_label` (blank in the stalls), `number`, `table_number` (nullable, an optional grouping in the stalls), `row_index` and `column_index`, `is_wheelchair_space`, `is_companion_seat` (a seat beside a wheelchair space, see 4.17), `is_active` (false for a seat out of use), `label_override` (optional, for the few seats whose name isn't a row and number). A seat with no layout is fixed and appears in every layout, which is how the whole circle works. A seat with a layout belongs to that stalls arrangement only. Area says where a seat is, for the seat map and for a screen reader's description of it. It doesn't affect price: the real venue charges the same wherever you sit, and so does this project. If a venue did price areas differently, `ScreeningPrice` could take an area column later without disturbing anything else.
- `TicketClass`: `name` (for example Standard, Silver Screen, Summer Saver, Family Super Saver, Subtitled, Live Event), `description`, `default_price_pence` (nullable, a suggestion and not an enforced price), `is_discounted` (puts the class's screenings in the discounted row on the home page), `is_active`. This is modelled on how the real Regal prices things: a discounted showing such as a Silver Screen screening is a property of that showing, not a discount worked out from who is booking. See [4.18](#418-ticket-classes-membership-tiers-and-priority-booking).
- `TicketType`: `name`, `description`, `requires_adult`, `requires_proof`, `is_companion`, `max_age` (nullable), `vat_rate_percent` (default 20), `is_active`. The kind of person a seated ticket is for. Ticket types are data in the admin, and nothing about age is written into the code. The description carries the age band and is shown on the booking page. Five are seeded, following the Regal's own terms: Adult; Student (over 18, with a student card, `requires_proof`); OAP (`requires_proof`); Young person, aged 12 to 17 (`max_age` 17); and Child, aged 2 to 11 (`requires_adult`, `max_age` 11). Children and teenagers don't carry ID, so neither of those sets `requires_proof`, and the flag is only ever a reminder shown at checkout and to Front of House. It never blocks a booking. A sixth type, Companion, is free (priced £0.00 on every screening through `ScreeningPrice`) and carries `is_companion` and `requires_proof`. It's for the person accompanying a disabled customer, which UK cinemas handle through the CEA Card, so the reminder reads "Bring your CEA Card". It's ordinary admin data, so a cinema that doesn't take part in the scheme switches it off with `is_active`. Whether the real Regal accepts the CEA Card is unchecked. Infants aren't a ticket type, see `Booking.infant_count` in 4.2.
- `Screening`: `film` (FK), `screen` (FK), `ticket_class` (FK), `layout` (FK to `SeatingLayout`), `date_time`, `ends_at` (worked out on save, see below), `cancelled_at` (nullable, see [4.11](#411-business-rule-screening-cancellation)), `public_onsale_at` (nullable, see 4.18), `is_private` (default `False`, see [4.19](#419-private-hire-and-screening-visibility)), `has_captions`, `has_audio_description`, `table_service_enabled` (nullable: empty means use the venue default, see 4.3).
- `ScreeningClosedArea`: `screening` (FK), `area`. A manager can close an area for one screening, such as the circle for a quiet showing.
- `ScreeningPrice`: `screening` (FK), `ticket_type` (FK), `price_pence`. One row per ticket type per screening, unique together on `(screening, ticket_type)`. When staff create a screening, the form pre-fills a price for each ticket type from the chosen class's default, and staff adjust any line. A flat-priced showing such as a Silver Screen screening carries the same price on every row.

Live events, a screening with its own title and description instead of a film and prices by area, are a stretch item. They aren't part of this model yet.

The seats for a screening are the screen's fixed seats plus the seats in the screening's layout, leaving out any area closed for that screening and any seat out of use. That set is the screening's capacity, worked out when needed rather than stored, so it can't disagree with the seat plan. Seats in a closed area show on the map as "Outside section", can't be selected or held, and don't count towards capacity or occupancy. A screening's layout can't change once it has a live booking, because the booked seats might not exist in the new arrangement.

A seat's position on the map comes from `row_index` and `column_index`, with empty columns for aisles and gaps, so there are no x and y coordinates to keep in step. Its label is built from its fields rather than stored: "Stalls, seat 20", "Circle, row B, seat 14", or "Box C" for the circle boxes, which are circle seats, not a separate area. Built from the fields, a box would read "Circle, row Box, seat 1", so the boxes carry `label_override` and it's used instead. Each stalls number is one seat. A sofa is two seats drawn side by side, each with its own number (18 and 19), and either half can be booked on its own. Seats are unique on `(screen, layout, area, row_label, number)`. PostgreSQL treats empty values as different from each other, so a second constraint covers fixed seats, which have no layout.

The circle is reached by stairs only. A wheelchair space can only be in the stalls, and every stalls layout needs at least one. Both rules are checked when a seat or layout is saved, and the seat map and film page say so (4.17).

There are two layers of pricing. `TicketClass` describes the showing and sets its starting prices. `TicketType` describes the person each seated ticket is for. A family booking two adults and two children has four seats at two different prices, which a single price per screening couldn't represent. The site applies one age rule itself: a ticket type isn't offered when its `max_age` is below the film's minimum age. U, PG and 12A count as 0, since 12A admits under-12s with an adult, 15 as 15 and 18 as 18. So Child drops out of 15 and 18 films, and Young person out of 18 films. Everything else about age and status is checked at the door, as at a box office. The booking page shows the film's rating prominently with a line asking customers to bring photo ID showing their date of birth, and the rules for infants and accompanying adults are in 4.2. That is why the `date_of_birth` and `membership_verified` fields from an earlier draft stay removed (see 4.5).

A screening cannot overlap another on the same screen. That is enforced when a screening is saved, not just when it is created, and by the database itself, so two members of staff saving at the same moment can't both get through. A screening occupies its screen from `date_time` until `ends_at`, which is `date_time` plus the trailer time, the film's runtime and the turnaround time for clearing the room. The trailer and turnaround times are the venue's to set (4.23), and either can be zero. A PostgreSQL exclusion constraint on the screen and that time range rejects any overlap, including with a private screening (4.19). A cancelled screening no longer holds its screen, so the constraint ignores it (4.11). A change to the venue's times applies to screenings saved after it.

A film's runtime can change after it's been scheduled, for example when staff correct a figure that came from TMDb. Its upcoming screenings then need a new `ends_at`, and one of them might now run into the next showing on that screen. Saving a new runtime recalculates every upcoming, uncancelled screening of the film in one transaction. If any would overlap, nothing is saved yet. Films are edited in the Django admin, so the clashes appear as a validation error on the film's page: which screenings clash and what they clash with, each linking to that screening's own admin page to move it. The new runtime stays filled in on the form, so staff can sort out the listings and save again. They're never just told no for a reason they can't see. Past screenings are left as they were.

## 4.2 `bookings`

- `Booking`: `user` (nullable FK, see the note below), `screening` (FK), `reference` (a short unique code shown to the customer and read out over the phone), `status` (pending, paid, cancellation_requested, cancelled, refunded), `channel` (online or in_venue), `payment_method` (`card_online`, `card_in_person` or `complimentary`), `stripe_checkout_session_id` (nullable and unique) and `stripe_payment_intent_id` (nullable), both only set for `card_online` (see 4.13), `checkout_started_at` (nullable, when the current Checkout Session was created, so a session's age can be queried, see 4.32), `checkout_amount_pence` (nullable, what the current Checkout Session asks the card for) and `checkout_fingerprint` (a hash of the basket that amount was for), both set when Pay is chosen so a payment can be checked against them (4.32), `created_by` (nullable FK to `User`, the staff member who took an in-venue booking), `voucher_used` (nullable FK to `Voucher`), `voucher_applied_pence` (how much of the voucher this booking reserved when Pay was chosen, and then used, see 4.13), `promo_code` (nullable FK to `PromoCode`) and `promo_discount_pence` (a snapshot of what it took off), `membership_tier_at_booking` (nullable FK to `MembershipTier`, a snapshot), `ticket_discount_percent` and `food_drink_discount_percent` (snapshots, 0 by default and never over 100), `free_ticket_used` (whether one ticket came free from the member's yearly allowance, see 4.4), `amount_charged_pence` (the card total, set once when payment is confirmed), `paid_at` (nullable, when payment was confirmed), `stripe_fee_pence` and `stripe_net_pence` (both nullable, what Stripe kept and what the venue received), `disputed_at` (nullable, when the customer's bank opened a dispute), `dispute_closed_at` (nullable, when it was settled, so a dispute is open while the first is set and this isn't), `infant_count` (free infant tickets with no seat, default 0), `seat_count` (how many seats the customer chose, set when the booking starts and on each amendment), `food_fulfilment` (`seat` or `bar`, how any food and drink is handed over, see 4.3), `checked_in_at` (nullable) and `checked_in_by` (nullable FK to `User`, the staff member who checked the party in), `created_at`.
- `SeatBooking`: `booking` (FK), `seat` (FK), `ticket_type` (FK), `price_pence` (a snapshot of what this seat's ticket cost when sold), `vat_rate_percent` (a snapshot of its ticket type's rate), `released_at` (nullable), and `screening` (FK, copied from `booking.screening` so the database can enforce uniqueness on `(screening, seat)`). That constraint is what stops two people booking the same seat for the same screening.
- `Cancellation`: `booking` (FK), `kind` (customer_request or screening_cancelled), `reason` (optional), `requested_at`, `status` (requested, approved, declined), `outcome` (voucher or refund, empty until decided), `decided_by` (nullable FK to `User`), `decided_at` (nullable), `decision_note`, `fee_pence` (default 0, the cancellation fee taken off the voucher, see 4.22). There's one row for each cancellation, whoever started it, so a declined request and a customer choosing a refund over a voucher both have somewhere to be recorded.
- `StripeEvent`: `event_id` (unique), `event_type`, `processed_at`. Every Stripe event that's been handled is recorded here, so a redelivered one is recognised and ignored (4.13).
- `Refund`: `booking` (nullable FK) and `membership_purchase` (nullable FK to `MembershipPurchase`), exactly one of them set, which a check constraint enforces, so a membership is refunded through the same rows, sending, retries and staff lists as a booking; `seat_booking` and `order_item` (nullable FKs to `SeatBooking` and `OrderItem`), set when the refund is for one ticket or one food line (4.32), with a unique constraint that allows each ticket or food line only one refund that hasn't failed; `amount_pence`, `reason`, `stripe_payment_intent_id` (the payment it refunds, usually the booking's own, but a second payment for a booking already paid, or a payment that doesn't match the booking, is refunded against itself, 4.32), `stripe_refund_id` (nullable), `status` (pending, succeeded or failed), `error` (the payment provider's message when one fails), `created_by` (FK to `User`: the staff member, or the system user for an automatic refund, see 4.9), `created_at`. There's one row per refund, so a booking can be refunded in parts, and a refund that fails is kept, retried and shown to staff (4.32). What is left to refund on a booking is worked out from what was paid and these rows, a failed one included since it's sent again rather than made again, never from a stored figure (4.32).
- `OutboundEmail`: `kind` (confirmation, reminder, cancellation, cancellation declined, refund issued, screening cancelled, voucher issued, membership confirmation or membership renewal), `booking` (nullable FK), `recipient`, `subject`, `text_body` and `html_body`, `status` (queued, sent or failed), `attempts`, `last_error`, `created_at`, `sent_at`. A booking can have only one confirmation, one reminder and one cancellation email, enforced by a constraint. A declined request isn't limited, since a customer can ask again and be declined again.

A booking starts as `pending` when the customer proceeds to checkout, not when they pay. It holds everything that isn't a seat: the infant count, food and drink, any voucher entered, and the Stripe Checkout Session ID. The seats stay as `SeatHold` rows (4.8), each with its ticket type, linked to the pending booking until payment is confirmed. That gives the back button and the amend flow one place to read the customer's choices from, and it's why an `OrderItem` can attach to a booking before payment. A pending booking that never reaches payment is ignored once its holds expire, and the same cleanup step deletes it. That's safe, because nothing was charged.

A booking can have several `SeatBooking` rows. A party booking four seats is four rows against one `Booking`, which is why seats live on their own linking table and not in a single field on `Booking`.

Every email about a booking, a voucher or a membership goes through the outbox. The two account emails, verifying an address and resetting a password, are sent straight away instead: each is a link that lasts three days, a failure is logged without stopping anything, and a customer who doesn't receive one can simply ask again, so retrying them would add nothing. An outbox email is written in the same transaction as the change it reports and sent once that transaction has committed, so a failed send never undoes a booking, and the result is recorded. The scheduled job (4.32) retries a failed email up to five times, after which it stays failed and appears on the needs-attention page. Staff can resend any email, and a customer can resend their own confirmation, which is rate limited. Reminders go a day before a screening, and a membership renewal reminder 14 days before it expires. The templates live in one folder, plain text first with an HTML part. No marketing email is sent.

Releasing a seat without deleting the record. When a booking is cancelled or refunded before the screening, its seats go back on sale immediately. The `SeatBooking` rows are not deleted. `released_at` is set instead, and the rule that stops a seat being sold twice becomes a partial unique constraint: `(screening, seat)` must be unique only among rows where `released_at` is empty. The seat can be sold again at once, and the record that it was sold and later released stays. That matters for reporting. A refunded seat was still real demand for that showing, and deleting the row would quietly remove it from any analysis of which screenings and times sell best. Live occupancy counts only unreleased rows.

Snapshots. A booking records what actually happened at the moment of purchase instead of looking things up again later. `ticket_discount_percent` and `food_drink_discount_percent` store the two discount rates that applied, since a higher tier can discount food and drink differently from tickets (4.4). `membership_tier_at_booking` stores which tier it came from, because a percentage alone can't be matched back to a tier once tier terms change, and a question like "how many Friend-tier members booked in March?" would become unanswerable. `amount_charged_pence` stores what was charged to the card, `voucher_applied_pence` what came off a voucher, and each `SeatBooking` stores the price of its own ticket. Without these, a booking's total would be recalculated from the screening's current prices, so editing a price next month would silently change last month's receipts. The same reasoning applies to `OrderItem` in 4.3.

Infants. An infant is under 2, is free and takes no seat. At the real venue a baby sits on a lap or stays in a pushchair. So infants aren't seated tickets: `infant_count` is a plain headcount with no `SeatBooking` row and no price, and it tells the venue how many infants to expect. If a baby needs a seat of its own, the customer buys a Child ticket. The booking page says so: "Under 2s sit on a lap. If they need their own seat, add a Child ticket."

The basket is checked against three rules before checkout, taken from the Regal's own terms:

- A booking with infants, or with any ticket whose type has `requires_adult`, needs at least one ticket whose type doesn't. A booking can't be made of Child tickets alone. There's no cap on the number of infants.
- Infants are only allowed on U, PG and 12A films.
- A Companion ticket needs at least one ticket in the same booking that is neither `requires_adult` nor `is_companion`, and companions can't outnumber those tickets. A companion can sit in any seat, because a blind or autistic cardholder has no wheelchair space for their companion to sit beside.
- A booking needs at least one seated ticket.

Ticket types with `requires_proof` show "Bring proof of age or status" at checkout and on the confirmation, and Front of House see the same note on the booking. The confirmation shows the booking reference and works as a ticket on a phone. A reference is made from letters and digits without 0, O, 1, I or L, which are easy to mishear when it's read out. As a stretch, the confirmation also shows a QR code, drawn on the server as an SVG (`segno`) and holding only the reference, with no personal data, and offers an "Add to calendar" file. Front of House can find a booking by its reference or the customer's email, as the real venue accepts either the card or the reference at the door. Checking the party in sets `checked_in_at` and `checked_in_by` and writes an audit entry (4.9), so the venue knows who has arrived and who let them in. The check-in page also shows what staff need on the night: the food order and where it's going, and any ticket that needs proof or an adult with it.

`user` is nullable. A walk-up customer paying by card at the venue doesn't need an account, in the same way buying a ticket at a real box office doesn't. If they want their membership discount, staff look their account up (by email, for example) and link the booking to it. Otherwise it is a guest sale with no discount. See 4.14.

## 4.3 `concessions`

- `Product`: `name`, `price_pence`, `category` (drink or snack), `vat_rate_percent` (default 20), `min_age` (nullable, 18 for alcohol), `allergens` (text), `is_available` (default true, switched off when an item has sold out for the day), `low_stock_threshold` (nullable), `is_active` (false once a product is retired).
- `OrderItem`: `booking` (FK), `product` (FK), `quantity`, `unit_price_pence` (a snapshot of the product's price when the order was placed), `vat_rate_percent` (a snapshot of the product's rate), `status` (ordered, preparing or delivered).
- `StockMovement`: `product` (FK), `quantity` (signed: positive for a delivery, negative for waste, either for a count), `reason` (restock, waste or count), `created_by` (FK to `User`), `created_at`.

Food and drink is the venue's selling point, not an add-on: order ahead, sit down, and have it brought to you during the adverts. An order belongs to a `Booking`, so to one screening on any future date, and is paid in the same Checkout Session as the tickets (4.13). The food step comes after the ticket types and before the order check. It's optional and can be skipped, and it works as a plain form with no JavaScript. When nothing is on sale it has nothing to offer, so the ticket types lead straight to the order check, and the step returns as soon as anything is. Orders close a set number of minutes before the start (`food_order_cutoff_minutes`, 90 by default, 4.23).

The customer chooses once per booking how to get it, stored as `Booking.food_fulfilment` (4.2): `seat`, brought to their seats during the adverts, or `bar`, collected from the bar from a set time before the start (`bar_collection_minutes_before`, 30 by default). Seat delivery covers the stalls and the circle, since most seats are in the circle and delivery is the point. It can still be switched off, through `table_service_default` in the venue settings, and `Screening.table_service_enabled` (4.1) overrides that for one screening, such as a live event with no table service. When it's off, the `seat` choice isn't shown.

An age-restricted product can go in the basket whatever the film's rating. ID is checked on delivery or collection, and the product, the order check and the confirmation all say so. Each product's allergens are shown on the order screen behind a visible link. Front of House can mark an item sold out for today, which takes it off the online menu until it's switched back on. Retiring a product for good is `is_active`, a Manager's job.

Staff work from a service list for each screening: seat deliveries in the order staff walk the room, stalls front to back and then the circle, and bar collections by booking reference. Each item moves from ordered to preparing to delivered, and every change is logged with the staff member's name and the time (4.9). Cancelling a booking cancels its food, and the voucher covers the whole booking total (4.22). Food the venue has started on, preparing or delivered, can't be cancelled without a note from someone holding `cancel_started_food`, a Manager by default. Items still at ordered just go with the seats. The note is logged as its own audit entry, apart from the note to the customer, which is emailed. A food line refunded on its own (4.32) counts as cancelled without a change to its status: it leaves the service list and can't be moved on, and if it wasn't delivered it goes back into stock. Delivered food stays counted as gone, since it was eaten. Either way the line and its refund stay in the booking's history.

Stock is a ledger, never a counter. A product's available quantity is worked out each time, in the same query as the product: its movements added up, less the quantities in paid bookings that aren't cancelled, less those in pending bookings whose holds haven't expired. A customer's own pending booking isn't counted against them, so the last one in their basket stays theirs through to payment. A tracked product comes off the online menu at zero or below, which replaces the manual switch for it, though one marked sold out by hand before its first count can still be put back. A product with no movements isn't tracked, and keeps the manual sold-out switch. A basket locks the products it wants before counting what's left, so two customers can't both buy the last one, and a quantity above what's left is refused with how many there are.

Staff record stock on the Food and drink page, behind `serve_orders`: a delivery or waste as how many, or a count of what's on the shelf. A count records the difference from what should be there: the movements, less food that has left the shelf, delivered or for a screening that has finished. Paid food not yet served is still on the shelf. A count that matches records nothing, since a movement is never zero, and the product is locked while the count is worked out, so two counts at once can't both correct the same gap. The page shows what's left of each tracked product, with "running low" in words at or below its `low_stock_threshold`, and those products are listed on the needs-attention page too (4.32). Every movement writes an audit entry (4.9). A Manager can read the ledger in the admin but not change it there: a mistake is put right by another movement.

The service list keeps itself current. It asks for its list every 20 seconds and the server answers "not modified" when nothing has changed, using an ETag built from one cheap query: how many items are on the list, the sum of their ids, which moves whenever an item joins or leaves even if another leaves at the same moment, and the latest status change in the audit log (4.9), which every change writes. That needs no extra column on `OrderItem`. The answer is marked private and checked every time, since it's staff data. Only the list itself is replaced, scroll position and focus are kept, it pauses while the tab is hidden, and a changed count is announced politely to screen readers. A Pause updates button stops it, since WCAG 2.2.2 asks for a way to pause anything that updates itself, and pressing it again updates the list at once. Without JavaScript there's a Refresh the list link instead of a timed reload, which would fail WCAG 2.2.1 (failure F41).

## 4.4 `membership`

- `MembershipTier`: `name` (for example Friend, Premium Friend), `annual_fee_pence`, `priority_booking_hours` (how far ahead of general on-sale a member of this tier can book), `ticket_discount_percent`, `food_drink_discount_percent` (nullable, a higher-tier perk), `free_tickets_per_year` (default 0), `description`, `is_active` (a tier taken off sale stays on record for the members who hold it). It's modelled on real theatre Friends schemes, such as Chelmsford Theatre's two tiers of priority booking plus escalating discounts, instead of the demographic self-select approach in my first draft. See [4.18](#418-ticket-classes-membership-tiers-and-priority-booking).
- `Voucher`: `code`, `initial_value_pence`, `remaining_value_pence`, `expires_at`, `source` (purchased, screening_cancelled or booking_cancelled), `purchased_by` (nullable FK to `User`), `stripe_checkout_session_id` and `stripe_payment_intent_id` (both nullable, for purchased vouchers), `source_booking` (nullable FK to `Booking`, for a voucher issued in place of a cancelled booking), `is_active`, `created_at`. A voucher isn't tied to a user for spending, in the same way a physical gift card isn't: whoever has the code can redeem it. `purchased_by` only records who bought it. Its balance is drawn down at checkout and can be spread across more than one booking until it reaches zero. A purchased voucher is created inactive and switched on when Stripe confirms payment (4.26). Every voucher, whether bought or issued in place of a cancelled booking, expires one year after it was bought or issued.
- `MembershipPurchase`: `user` (nullable FK, see 4.21), `tier` (FK to `MembershipTier`), `amount_paid_pence`, `stripe_checkout_session_id` (nullable and unique), `stripe_payment_intent_id`, `status` (pending, paid, refunded), `purchased_at`, `expires_at`. One row for each membership bought. When Stripe confirms payment, the profile's tier and expiry (4.5) are set from this row, so the profile always says what's current and the purchases say how it got there, including any refund. Renewing early carries on from the current expiry, so nothing is lost by renewing before it ends. A current member can only renew their own tier: changing tier waits until the membership ends, so there's never a part-year to work out. A membership payment that can't be granted is refunded automatically and changes nothing: a second payment for a purchase already settled, one for another tier from a customer who became a member in another tab meanwhile (they're emailed to say why), and one for an account deleted while its owner was on Stripe's page. See 4.32.
- `PromoCode`: `code` (unique, matched in any case), `kind` (percent, or a fixed amount off each ticket), `amount` (a percentage or pence), `valid_from` and `valid_until`, `max_uses` and `max_uses_per_user` (both nullable), `film` and `screening` (both nullable FKs, to limit a code to one), `ticket_types` (optional, to limit it to some types), `weekdays` (optional, the days of the week a showing must fall on), `members_only`, `is_active`. A code applies to tickets only, never to food and drink, and a booking takes one code. A fixed amount comes off each ticket the code covers and never takes a ticket below £0. A code limited to some ticket types is refused only when none of the booking's tickets is one of them, and then takes money off just those. How many times a code has been used is worked out from paid bookings, bookings waiting on a cancellation request, and pending ones that reached Pay and still hold their seats, never kept as a counter that could drift. Entering a code reserves nothing, so two customers who both enter the last use don't block each other: the first to press Pay takes it, and the second is told and charged in full. One validation function decides whether a code applies and gives a plain reason when it doesn't, such as "That code has expired" or "You've already used this code". It runs again when the order check is shown and at Pay, so a code that stopped applying comes off with its reason. Staff with the permission to add or change codes manage them on their own screen, and every change writes an audit entry with a reason. Codes aren't in the Django admin, so no change can skip the log. A 100% code is allowed, and each booking it makes free is logged against the booking.

A tier can include free tickets each year. When the order is shown, and again when Pay is chosen, a booking takes one if the member has any left. It goes on the cheapest ticket that isn't a Companion ticket, since those are free already, and the other tickets keep the percentage discount. What's left is worked out, never stored: the tier's yearly number less the member's paid bookings with `free_ticket_used`, paid within the year of the purchase that covers today. A pending booking uses none until Pay is chosen. From then, while its seats are held, it holds its free ticket, so the member's other checkouts see one fewer. The member's profile row is locked while Pay decides and prices the seats, so two tabs can't both take the last one: the second to press Pay is charged in full. A cancelled or refunded booking stops counting, which gives its ticket back. A flat amount off every ticket isn't part of the design yet.

## 4.5 `accounts`

- `User`: the custom email-login user (4.16): `email` (unique, stored in lower case), the password and permission fields Django provides, and `email_verified_at` (nullable, when the customer followed the link in the verification email).
- `Profile`: `user` (1:1 with the custom `User`, see 4.16), `membership_tier` (nullable FK to `MembershipTier`), `membership_expires_at` (nullable, see 4.18).

An earlier draft had `date_of_birth` and `membership_verified` to support demographic discounts, such as confirming someone really was a senior or a student. Discounted showings are now priced per screening through `TicketClass`, and ticket types are checked at the door, so neither field has a purpose. Instead of leaving dead columns in the schema I removed them. A paid membership is valid if `membership_expires_at` is in the future, which is a database check and not a staff judgement.

## 4.6 `venue`

- `EnquiryRequest`: `name`, `email`, `event_type`, `preferred_date`, `party_size`, `message`, `status`, `resulting_screening` (nullable FK to `Screening`, see [4.19](#419-private-hire-and-screening-visibility)). It handles private hire and event enquiries without a full booking and payment flow.
- `VenueSettings`: a single record holding the values a venue is most likely to want to change. See [4.23](#423-venue-settings-and-what-is-law-versus-policy).
- Static content (About, Accessibility policy, Membership terms) is plain templates, not models, unless there's a reason later to make it editable by staff.

## 4.7 Relationship overview

```text
User ──1:1── Profile ──FK (nullable)── MembershipTier

User ──FK (nullable, as customer)── Booking
User ──FK (nullable, as staff)──── Booking.created_by
User ──FK (nullable, as staff)──── Booking.checked_in_by
User ──FK (nullable)────────────── SeatHold.user
User ──FK──────────────────────── AuditLogEntry.actor
User ──FK (nullable)────────────── Cancellation.decided_by
User ──FK (nullable)────────────── Voucher.purchased_by
User ──1:N── MembershipPurchase ──FK── MembershipTier

Booking ──FK── Screening ──FK── Film
   │              │          └──FK── TicketClass
   │              ├──FK── SeatingLayout
   │              ├──1:N── ScreeningClosedArea
   │              └──FK── Screen ──1:N── Seat ──FK (nullable)── SeatingLayout
   │                      └──1:N── SeatingLayout
   │
   ├──1:N── SeatBooking ──FK── Seat, TicketType, Screening (duplicated, partial unique constraint)
   ├──1:N── SeatHold                      [while the booking is pending, see 4.8]
   ├──1:N── OrderItem ──FK── Product    [status moves along the service list, see 4.3]
   ├──1:N── Cancellation                  [one row per cancellation, see 4.2]
   ├──1:N── Refund                        [one row per refund, see 4.2]
   ├──1:N── OutboundEmail                 [booking is nullable: not every email is about one]
   ├──FK (nullable)── PromoCode          [the code used, with its discount snapshotted]
   ├──FK (nullable)── Voucher            [1 Voucher : N Bookings, balance drawn down over time]
   └──FK (nullable)── MembershipTier     [snapshot at time of booking, see 4.2]

Voucher ──FK (nullable)── Booking   (source_booking, the cancelled booking it replaced)

Screening ──1:N── ScreeningPrice ──FK── TicketType   (unique on screening + ticket type)

SeatHold ──FK── Screening, Seat (unique_together), TicketType
         ──FK (nullable)── Booking   (the pending booking)

AuditLogEntry ──FK (nullable)── Booking   (related_booking)
              ──FK (nullable)── Voucher   (related_voucher)

EnquiryRequest ──FK (nullable)── Screening  (resulting_screening)

StripeEvent   (stands alone: the IDs of Stripe events already handled)

Product ──1:N── StockMovement ──FK── User   (created_by)

PromoCode ──FK (nullable)── Film, Screening

TillReconciliation ──FK── User   (closed_by, signed_off_by)
```

This is the one place every relationship in the schema appears together.

## 4.8 Core flow: seat selection and holds

There's a gap between a customer selecting seats and completing payment. Without handling it, someone could pick seats, spend time in checkout, and be told at the payment step that somebody else got there first. So seat selection uses a short-lived hold, separate from a confirmed booking.

`SeatHold`: `screening` (FK), `seat` (FK), `ticket_type` (FK), `booking` (nullable FK to the pending `Booking`, see 4.2), `session_key`, `user` (nullable FK, see 4.16), `expires_at`, `price_pence` (nullable, the seat's price fixed when Pay is chosen, see 4.13). `unique_together = ('screening', 'seat')`.

`SeatHold` is a separate model from `SeatBooking` (4.2) because a hold is provisional and expires if unused, whereas a `SeatBooking` means the seat has been paid for. Keeping them apart means an abandoned checkout can never permanently block a seat.

A hold lasts 10 minutes, and each amendment restarts it, up to 30 minutes in total. The 10 minutes is the venue's to change (4.23). The 30-minute cap is fixed, because it matches the shortest session Stripe Checkout allows, so the one extension at Pay (step 5) can always cover a whole session.

1. Page load. The seat grid is rendered on the server with each seat's live status (available, held or booked), so the customer is never looking at stale information. Each status is a single `data-seat-status` attribute, styled through the CSS exception layer (see [section 3](ux_design.md)). Seats in an area closed for this screening show as "Outside section", and seats out of use can't be chosen (4.1). Neither can be selected or held.
2. Selecting seats. This is client-side toggling while browsing the grid, with no server call yet.
3. Proceeding to checkout. One request sends the chosen seat IDs and a ticket type for each, and the infant count. The server first refuses if online sales for the screening have closed (4.23), and checks the basket rules in 4.2. Then, in a single transaction, it clears any expired holds for that screening, checks the requested seats are still free against both live holds and confirmed bookings, and if they are, creates the pending `Booking` and a `SeatHold` for each seat linked to it.
4. Conflict. If a seat was taken between page load and this request, the server returns exactly which seats failed. The page marks only those as taken, deselects them, and shows an inline message. The customer's other selections are kept.
5. Paying on Stripe's page. The customer leaves the site for Stripe's hosted Checkout page to pay (4.13). Card entry, declined cards and retries with another card all happen there, so this application never sees a decline and has nothing to handle for one. When the customer chooses Pay, the holds are extended once, to the end of the Checkout Session (4.13), so their seats can't go to anyone else while they're paying.
6. Explicit cancellation. A Cancel button releases the hold immediately instead of waiting out the timer.
7. Successful payment. In the same transaction that marks the pending `Booking` paid and creates its `SeatBooking` rows, the originating `SeatHold` rows are deleted instead of being left to expire (4.13 covers exactly when this happens relative to Stripe's confirmation). That keeps `SeatHold` meaning one thing at all times, a seat still in progress, with no stale rows for seats that were paid for long ago.
8. True abandonment (tab closed, no cancel, never reaches Stripe). Nothing needs to release the seat. The hold expires when its time runs out, and the next hold attempt's cleanup step (step 3) removes it, along with any pending booking left without holds. Nothing was charged, so nothing is lost.
9. Hold expires before paying. Before sending the customer to Stripe, the server checks the hold still exists. If it has expired, the customer returns to the seat map with a plain explanation. What happens if the hold runs out while they're on Stripe's page is in 4.13.
10. Back and forward navigation. The seat grid re-fetches live state when the page is shown, so the back button can never display an out-of-date "your seats" view.
11. Going back and amending. Until the customer chooses Pay, they can go back and change anything without starting again: add or remove seats, change a seat's ticket type, change the infant count, or edit food and drink. The holds and the pending booking, not the browser, are the source of truth for what the customer has selected, and each step is an ordinary server-rendered page reachable with the back button. Changing seats releases the holds on the seats removed and creates holds on the seats added in one transaction, so the customer never ends up holding nothing, or holding both. Each change restarts the hold timer, within the hard cap.
12. Cancelling releases seats at once. Choosing Cancel, or switching to a different set of seats, releases the old holds immediately. A seat is never left unavailable to other customers because someone changed their mind.

## 4.9 `staff`

This app has no customer-facing models. It owns the one new cross-cutting concern, accountability for staff actions, and otherwise only reads data that lives in the other apps, for reporting. Keeping it separate avoids scattering staff-only concerns across every domain app, and avoids copying booking and sales data into a second model just to report on it.

`AuditLogEntry`: `actor` (FK to `User`), `action_type` (refund, screening_cancelled, booking_cancelled, voucher_issued, cancellation_declined, voucher_deactivated, setting_changed, order_status_changed, checked_in, dispute_opened, dispute_closed, payment_confirmed, account_deactivated, account_reactivated, stock_moved), `related_booking` (nullable FK), `related_voucher` (nullable FK), `related_user` (nullable FK, the customer account an action was about), `reason` (text, required), `created_at`.

Some entries aren't made by a person, such as the scheduled job confirming a payment or the site refunding a late one. Those name a seeded `system` user as the actor. It's inactive and has no usable password, so nobody can log in as it, and the log still always names an account.

Logging is automatic. An `AuditLogEntry` is created by the same server-side action that performs the sensitive operation, not filled in by staff afterwards on a separate form. It can't be forgotten or skipped, so the who and why exist for anything sensitive that happened. Refunding a membership or a gift voucher is logged as `refund`, with its reason. Moving a food and drink item along the service list (4.3) is logged as `order_status_changed`, and checking a party in as `checked_in`. For those two the reason is the status reached, so the entry still says what happened without asking staff to type anything at the door or mid-service. Cancelling food already started (4.3) is logged as `order_status_changed` too, with the items and the Manager's note as the reason. Recording a stock movement (4.3) is logged as `stock_moved`, with the product and the change as the reason, and for a count, what was on the shelf and what was expected. Staff can also do some of these things in the Django admin, so the admin's actions call the same service functions as the staff pages, and the log is written whichever way the change was made.

Permissions, not fixed roles. What a staff member can do is controlled by Django's permission system. Each sensitive action has its own small permission, for example `cancel_booking`, `issue_voucher`, `refund_booking`, `refund_membership`, `cancel_screening`, `create_in_venue_booking`, `check_in_booking`, `serve_orders`, `cancel_started_food`, `manage_screenings`, `manage_films`, `manage_enquiries`, `manage_venue_settings`, `pause_online_sales`, `deactivate_account` and `view_sales_dashboard`. Groups are named bundles of these permissions. Application code never asks whether someone is a Manager. It asks whether the user holds the specific permission the action needs.

I ship two groups as starting points, `FrontOfHouse` and `Manager`. By default Front of House can take in-venue bookings, check a party in, work the service list and mark an item sold out, manage enquiries, approve or decline customer cancellation requests, where approving issues the voucher, look up a gift voucher's status and balance, and pause or resume online sales when something goes wrong. Manager holds every permission, including issuing a voucher by hand, card refunds (among them the 14-day refunds in 4.22), editing the venue settings, cancelling a screening, cancelling food already started, and the sales dashboard. These are defaults, not rules. A venue that wants front of house to refund on their own judgement, or wants every refund to go through one person, changes the group's permissions in the admin without touching the code.

Discretion is accountable. Whoever holds a permission, using it records who did it and a required reason in an `AuditLogEntry`. The system doesn't decide who is trusted with a refund, but it does decide that nobody refunds invisibly.

Business overview. This is the top of the reports page (4.28), available to holders of `view_sales_dashboard`, built on Django's aggregate queries over existing data: takings by day, week and month, tickets sold by type, top-selling food and drink, and the discounts and vouchers redeemed. Takings go by the day each booking was paid, including bookings cancelled or refunded since, as the money was taken that day and refunds have their own dates. Tickets and food count only bookings still sold. Discounts come from the figures each booking stored: what promo codes and members' food and drink discounts took off, how many free tickets members used, and what vouchers paid. A ticket keeps only the price it sold for, so a member's ticket discount has no stored amount and those bookings are counted instead. Because it's computed live from `Booking`, `SeatBooking` and `OrderItem`, the numbers can't drift out of sync with the bookings.

Access. The staff views (and the staff-only views in other apps) sit under their own `/staff/` path with their own login page, separate from the customer site. No customer-facing template links to it. Everything stays reachable in one deployment, which matters for assessment, while staff tooling still has a separate identity from the public site. See [4.12](#412-note-staff-system-separation-beyond-this-submission) for how this would develop for a real venue.

## 4.10 Business rule: discount and voucher order

Ticket prices, membership discounts and vouchers can all touch the same booking, so the order they're applied in has to be fixed and documented. Otherwise the same logic is easy to implement two different ways in two places.

Ticket-class pricing isn't part of this stack. A screening's `ScreeningPrice` rows already reflect its class (4.1) before any of the following runs, so a Silver Screen showing is simply priced lower from the start. There's nothing to apply.

The order is:

1. Start from the sum of each seated ticket's own price (the `ScreeningPrice` for its ticket type, stored on its `SeatBooking`) and any concessions. Infant tickets are free and add nothing.
2. Apply the discounts, per ticket and per item, never on the total. Each ticket gets whichever is lower: its price with the customer's membership discount (or free, if it takes a free ticket from the allowance, 4.4), or its price with the promo code's discount. Promo codes and membership don't stack. Food and drink takes only the membership's food and drink discount, since promo codes are for tickets. Each discount is rounded to the nearest penny with halves going up, using Python's `Decimal` with `ROUND_HALF_UP`, so each `SeatBooking` stores exactly what its ticket cost and a refund for one seat matches what was paid for it. Snapshot both membership percentages onto the booking as `ticket_discount_percent` and `food_drink_discount_percent`, and the promo code with `promo_discount_pence` (4.2).
3. Deduct what's left from the customer's voucher balance, if a code was entered, up to the voucher's remaining balance. The amount taken is stored on the booking as `voucher_applied_pence`.
4. Charge the remainder to Stripe. If the voucher covers the whole total, no Stripe charge is needed, but the `Booking` is still marked paid. The same goes for a booking with nothing to pay for another reason, such as two free tickets from a membership. Stripe won't take a card payment under 30p, so where a voucher would leave between 1p and 29p to pay, it takes a little less, the card pays 30p, and the difference stays on the voucher.

A voucher can never take a booking below £0. Any unused balance stays on the voucher for a future booking and isn't paid out as cash.

Prices include VAT. Reports and exports show net, VAT and gross, worked out per ticket and per food line from the snapshotted rate with `Decimal` and `ROUND_HALF_UP`, then added up, so the totals always match the lines. Rates are data, never written into the code. I haven't checked which rate applies to which food and drink, so the rates are a starting point and the docs make no claim to be VAT advice.

An earlier version of this design also had a staff discretionary discount, which I've moved to [Marketing development thoughts](future_ideas.md) as a future idea. Promo codes are back in scope, with the rule that they don't stack with membership. There's no booking fee (8.4).

## 4.11 Business rule: screening cancellation

If a screening has to be cancelled (a technical fault, for example), a staff member holding the `cancel_screening` permission triggers the following for every existing `Booking` against it. The booking is marked `cancelled` and its seats are released immediately (`released_at` is set, see 4.2). Each affected booking also gets a `Cancellation` record (`kind='screening_cancelled'`, see 4.2). The customer gets their money back in one of two ways: a refund of everything they paid, food included, to their original payment, which is the default, or a `Voucher` for the same amount (`source='screening_cancelled'`) if they'd rather. There's no cancellation fee, and the cancellation cutoff doesn't apply (4.22). The cancellation email links to a page where the customer chooses. A voucher is issued as soon as they ask for one. A refund, a `Refund` row per booking, is made as soon as they ask for it, or automatically if they haven't chosen within seven days, which is what makes it the default. The choice is recorded on the `Cancellation`. A booking paid partly by voucher follows the split in 4.13. Each booking is handled in its own transaction, so one failure doesn't block the rest, and running the action again only picks up what's left. A summary page lists what was refunded, what failed and the emails queued. Bookings paid by card at the venue went through the venue's own card terminal, which the site can't refund, so they're listed for staff to refund by hand. Complimentary bookings had nothing to refund, so they're listed for staff to contact.

I make the refund the default because the venue has failed to provide what was paid for, and general guidance on UK consumer rights is that the customer is then entitled to their money back, not just credit. I haven't checked that against official guidance myself, so the legal position is unchecked, as it is for the other questions in 4.22. The voucher stays as an option for anyone who'd rather rebook. Each affected booking produces one `AuditLogEntry`, with the staff member as actor and "screening cancelled" as the reason, so there is a single reviewable batch of entries and not an invisible change.

The screening itself isn't deleted. It gets `cancelled_at` set, and from then on it's hidden from every public listing, the Reel, the film page and the discounted row, and it can't be booked. Staff still see it in the staff views. I'd first planned to leave it listed, greyed out and labelled "Cancelled", so nobody who'd seen it would find it quietly gone. Three other things already make sure of that, so it doesn't need to stay listed: everyone with a booking gets the cancellation email, the booking shows as cancelled in My bookings with its voucher or refund, and an old link to the screening's page shows a plain "This screening has been cancelled" message with a link back to the listings. A cancelled screening no longer holds its screen, so staff can schedule a replacement in the same slot.

## 4.12 Note: staff system separation beyond this submission

This section describes a possible future direction and is out of scope for the submitted project. For assessment, the staff tooling runs in the same Django deployment as the public site, at its own `/staff/` URL with its own login page and no link to it anywhere in the customer templates. That shows the intended separation of concerns and keeps the whole project testable through one deployment.

If this were taken further for a real venue, the same split between customer-facing and staff-only would be worth making an actual infrastructure boundary and not just a routing one:

- Network isolation: the staff area restricted to the venue's own network or a VPN, so only the public booking site faces the internet.
- Separate staff authentication: a proper provisioning and offboarding process instead of ad hoc `User` rows created by a superuser, so a leaver's access is reliably revoked, plus two-factor authentication for anyone who can process refunds.
- Device controls: the venue's tablets and terminals in a locked-down kiosk browser profile pointed only at the staff URL, with passcodes and remote wipe, since they sit in a publicly accessible building.
- Shift-appropriate sessions: a short auto-logout, so one person's session isn't still active for the next person on a shared tablet. This matters for the audit log's attribution to stay meaningful.
- Reporting load: if volume made the dashboard queries heavy, running them against a read replica so a sales report can never slow down a customer mid-checkout.
- Dual authorisation: a second manager's sign-off for refunds above a set amount. The audit log already records who did what, so this would extend it naturally.

None of this is needed to meet the assessment criteria, and building it now would add complexity for no credit. I've recorded it because the reasoning is worth keeping if this becomes more than coursework.

## 4.13 Business rule: payment lifecycle (online)

The main principle is that a Stripe webhook, not the customer's browser, is the source of truth for whether payment succeeded. If the connection drops or the customer closes the tab mid-payment, the app can't rely on them ever reaching a success page. The booking only becomes real when Stripe tells the server it has been paid.

Payment uses Stripe Checkout, Stripe's hosted payment page, rather than a card field built into this site. Card details, declined cards, retries and any extra card checks all happen on Stripe's page, so there's much less payment code here to get wrong, and card details never reach this application at all.

1. Checkout starts. The customer's seats are already held and their pending booking already exists (4.8), holding everything else in the basket. The server calculates the final total using the order in 4.10. The breakdown (each ticket type, concessions, the membership discounts and any voucher) is shown on this site's checkout page, and Stripe receives the total as a single line for the booking. Stripe runs in test mode throughout.
2. If the total is £0 (a voucher covers it), there's no Stripe interaction. The booking is marked paid on the server straight away.
3. Otherwise, when the customer chooses Pay, the server creates a Checkout Session for the total, set to expire after 30 minutes, the shortest session Stripe allows. In practice it asks for 31, because Stripe measures the 30 minutes from when the request arrives, and a request asking for exactly 30 would be refused. Choosing Pay fixes the agreed transaction: each seat's price is written on its hold, the voucher's share and any free ticket are reserved (below, and 4.4), and the session's ID is stored on the pending booking with the amount it charges and a hash of the basket (4.32). The holds are extended once to the session's expiry, so the seats can't go to anyone else while the customer pays. The card statement shows "REGAL CINEMA". Then the customer is sent to Stripe's page.
4. When the customer finishes on Stripe's page, Stripe sends them back to a success page on this site. Arriving there doesn't confirm anything. Until the webhook in step 5 has been processed, the page says the payment is being confirmed, and it updates itself once the booking is paid.
5. Stripe sends a `checkout.session.completed` webhook, and this is what finalises everything. The webhook looks the session ID up to find what was being paid for: a pending booking, a membership purchase (4.4) or a gift voucher (4.26). For a booking, the payment must be for its current session, for the amount agreed at Pay and for the same basket, or it's refunded (4.32). Then it's marked paid, its holds become `SeatBooking` rows at the prices fixed at Pay, so a price changed in the admin while the customer is on Stripe's page doesn't change the sale, the payment ID is stored, the voucher balance is reduced (not before, see below), and a confirmation is sent.
6. If the customer backs out of Stripe's page or closes the tab, nothing is charged and the booking stays pending. When they come back, they're told no payment was taken, their seats are still held with the time left shown, and they can try again. A declined card is handled on Stripe's page, which shows the reason and lets the customer try another card. When a session expires unpaid, Stripe sends `checkout.session.expired`, and nothing is booked.
7. Uncertain outcomes, such as the connection dropping after paying but before the customer got back, are resolved by asking Stripe for the session's real status, never by assuming failure because the browser didn't return. If the customer comes back while their booking is still pending and its session still open, they're sent back to that same session instead of a new one, so a card can't be charged twice for the same seats.

Paying after the seats have gone. The extension in step 3 means the holds last as long as the session, so this should only happen right at the boundary, for example when Stripe's confirmation arrives a moment after the holds expire. If the seats are still free, the booking goes through as normal. If they've already been sold to someone else, the payment is refunded automatically, the booking is marked refunded, and the customer is told on the success page and by email. They're never left charged for seats they don't have.

Two implementation details are easy to get subtly wrong:

- Webhook signature verification. Stripe signs every webhook payload. The endpoint must verify the signature before trusting it, or anyone could post a fake "payment succeeded" event.
- Idempotency. Stripe can deliver the same webhook event more than once. Two safeguards stop a repeat doing anything. Every event's ID is recorded in `StripeEvent` (4.2) once it's been handled, and an event already recorded is ignored. And `Booking.stripe_checkout_session_id` is unique, so two bookings can never share a session, and the finalising logic checks the booking is still pending before acting. Between them, a redelivered webhook can't confirm a booking or reduce a voucher twice.

A voucher's balance is only reduced once the webhook confirms payment, not at checkout. Otherwise an abandoned or failed payment would have spent someone's voucher for nothing. It's the same provisional-then-committed pattern as the seat hold, applied again. The code entered is kept on the pending booking as `voucher_used`, and looked up again when Pay is chosen, so a voucher that has expired or been used up since then comes off the booking with the reason before anything is charged. When Pay is chosen the voucher row is locked and the booking's share is reserved as `voucher_applied_pence`: the balance less what other checkouts still holding seats have reserved, up to the total. A reservation lapses with its holds, so nothing has to clear it, and entering, changing or removing the voucher clears it until the next Pay. At confirmation the voucher is locked again and exactly the reserved share comes off, never taking the balance below zero. A voucher that expired during the 30 minutes on Stripe's page is still taken, because it was good when Pay was chosen and the card paid only the rest.

Refunds (4.22) call Stripe's refund API directly and get an immediate response, unlike the original payment, so they don't wait on a webhook. When a booking was part-paid with a voucher, only the card amount goes back to the card, and the voucher amount is restored to the voucher, or to a new voucher if the original has expired. A Manager's card refund of a cancellation request (4.22) works this way. A booking the voucher paid in full sends nothing to Stripe, and a voucher staff have deactivated still gets its share back but stays deactivated. The automatic refunds, for a payment after the seats had gone and for a second payment, never involve a spent voucher. Each refund is a `Refund` row (4.2), created as pending, sent to Stripe once the transaction has committed, and then marked succeeded or failed. A failed refund keeps its idempotency key, so retrying it can't pay out twice.

Once a booking is confirmed, the payments module looks up Stripe's balance transaction for the payment and stores `stripe_fee_pence` and `stripe_net_pence`. That happens after the commit, so if the lookup fails the booking still stands, and a later retry fills the fields. A dispute arrives as `charge.dispute.created`, and later `charge.dispute.closed`, through the same `StripeEvent` path as any other event. The opening sets `disputed_at` and the closing sets `dispute_closed_at`, each with an audit entry under the system user, `dispute_opened` or `dispute_closed`, whose reason says the bank's reason or whether the venue won or lost. Staff see a flag on the booking while it's open. Nothing is cancelled automatically.

Two checkouts on one voucher. A code can be copied or shared, so I don't treat having to type it as protection. The first checkout to choose Pay reserves its share, and the second sees only what's left and pays the rest by card. Two gaps are left, both listed under [Known issues](testing.md#known-issues). A payment that arrives after its reservation lapsed, because its holds ran out, takes only what's left if someone else spent the voucher meanwhile, and the venue absorbs the difference, the same boundary case as paying after the seats have gone. And a code fully reserved by another checkout is still accepted when it's entered, and shows as £0.00 off.

## 4.14 Payment methods and till reconciliation

A walk-up customer should be able to book much the same way an online customer does, with the same seat map, concessions and discounts, while a member of staff completes it for them. The real Regal is cashless, so this project is card only, in the venue as well as online.

Channel (online or in venue) is a separate decision from payment method. A customer at the venue pays by card without that counting as online, and without needing to give an email address or create an account. That matters to customers who'd rather not hand over an email just to pay at the counter.

This reuses the booking system behind the online flow, though not its pages (see below). The same `SeatHold` to `SeatBooking` mechanics, the same ticket types (including any infants) and the same discount order (4.10) apply unchanged. The differences are who starts it and how payment is recorded:

- `Booking.channel = 'in_venue'`, `Booking.payment_method = 'card_in_person'`, and `Booking.created_by` is the staff member completing the sale.
- `card_in_person` means the customer paid on the venue's own card machine, not through Stripe. That terminal sits outside this application, like a till would, and staff mark the booking paid once payment is confirmed. No PaymentIntent is created, so `stripe_payment_intent_id` stays empty.
- `complimentary` is for a ticket given away. Only a staff member holding its own permission can issue one, through in-venue booking, with a required reason and an audit entry. Nothing is charged, and the venue stays cashless.
- `Booking.user` is blank for a walk-up sale. No account or email is required, as at a real box office. If the customer wants their membership discount, staff look up their account (by email, for example) and attach it. Otherwise it's an anonymous guest sale.
- A same-day in-person purchase needs no email confirmation, though staff can send one if the customer gives an address. The booking screen serves as the receipt.

This is available to anyone holding `create_in_venue_booking`, which Front of House has by default. It is a routine box-office sale, not a discretionary override.

### One booking system, two interfaces

I first planned to take walk-up sales through the customer's own pages, with staff using the same seat, ticket and checkout screens. I've built separate staff pages instead, under `/staff/`, on top of the same booking services. The rules live in one place and the screens are made for the person using them.

What's shared is everything that decides whether a sale is valid and what it costs. Both interfaces call the same service functions to hold seats (4.8), check the basket (ticket types, infants, companions and the ticket limit), start the pending booking, work out each ticket's price in the discount order (4.10), and confirm the booking in one transaction, turning holds into `SeatBooking` rows behind the same database constraint. Both use the same seat map. A seat can't be sold twice, and a ticket costs the same, whichever screen sold it.

What differs is who is using the screen and what they need from it:

- The customer pages are public and self-service, and are usually used on a phone. They close at the online sales cut-off, stop while online sales are paused, need an account to finish, and hand payment to Stripe Checkout, with the webhook deciding when a booking is paid (4.13).
- The till is used by trained staff serving someone standing in front of them, so it's built for speed: a screening list for today first, fewer steps and no account needed. It carries on while online sales are paused and after the online cut-off, until the advertised start plus the venue's trailer time (20 minutes by default, `trailer_minutes`), so someone arriving during the adverts can still buy. Payment is taken on the venue's own card terminal, outside this application, and a member of staff confirms it.
- The two sit behind different doors. The customer pages are open to anyone. The till needs the staff login and the `create_in_venue_booking` permission, records who took each sale in `created_by`, and is the only way to make a `card_in_person` or `complimentary` booking.

Putting both on one set of pages would have meant a staff branch in every customer view: skip the cut-off here, skip the pause there, swap Pay for a card-terminal button. Each branch would be a place where a customer could reach something only staff should do, and every change to the customer flow would have to be checked against the till as well. Keeping the pages apart lets each one stay simple for its user, and keeping the services shared means the two can't drift apart on the rules that matter: availability, price and confirmation.

The till takes a sale in these steps: choose the screening, choose seats on the same seat map, choose a ticket type for each seat and any infants, add food and drink if wanted, attach a member's account by email if they want their discount, take a promo code or voucher, then confirm once the card terminal has approved the payment.

Food and drink at the till closes at the same cut-off as online, 90 minutes before the start by default (4.3), so the bar has time to prepare. After that the till says food orders have closed and staff sell food over the bar. Until the card is taken, staff can go back and change the seats, tickets or infants, which changes the same pending booking as online (4.8 step 11), or cancel the sale, which lets the seats go at once. A voucher that covers the whole total leaves nothing to take on the card, so staff confirm the sale without the terminal. A walk-up sale sends no email, and when a member's account is attached, their confirmation goes to that address.

The till's screening list is the one staff table that changes shape on a phone. The other staff tables, such as the guest lists and the reports, are for comparing rows, so on a narrow screen they keep every column and scroll sideways inside their own box. Choosing a screening at the till is a different kind of task. Staff are starting a sale for someone in front of them, they want one row and then the next step, and scrolling sideways to find the seats left or whether it's sold out gets in the way. So below 40rem the table gives way to a list grouped by day, where each screening is a single link with the time, film and screen, the seats left and the state of online sales. Each link is one tab stop at least the minimum target height, and its name gives the date, time, screen and film, so two showings of one film can be told apart. The table and the list are built from the same rows and only one is shown at a time, so there are no extra tab stops and no repeated IDs. I measured four layouts at 320, 390, 768 and 1280 pixels before choosing this one, and the figures are in the [development log](development_log.md#31-december-2026-taking-a-booking-at-the-till).

The shared rules were written for customers, so some of their messages read wrongly to staff, such as calling the box office about a large group or being asked to collect food from the bar. Each refusal from the basket, food and promo code rules carries a short reason code beside its message, and the till uses its own words for the few that need them, such as "Split a larger group into more than one booking" for the ticket limit. The rule is still checked in one place, and anything without its own staff wording shows the customer message. The food form is one function shared by the online step and the till, and each keeps its own permission, page and next step.

`TillReconciliation`: `terminal` (short text, default "Box office"), `business_date`, unique together, `expected_card_pence` (worked out from that day's `card_in_person` bookings on that terminal, tickets and food), `terminal_total_pence` (the card terminal's end-of-day total, typed in), `note`, `closed_by` and `signed_off_by` (FKs to `User`), `closed_at` and `signed_off_at`. There's one record per card terminal per day. The difference is worked out, not stored. A member of staff closes the day and a Manager signs it off. Closing writes an audit entry, and a closed day can't be edited. The venue stays cashless, so there's no cash to count, and this isn't a till replacement: it only checks that the site and the card terminal agree.

## 4.15 TMDb integration

Building on the `Film` model (4.1) and the hybrid approach I settled on, with real film data from TMDb and scheduling of my own, this section sets out when TMDb is called, what's kept from it and for how long, and what happens when it isn't available.

TMDb is only called when staff add a film or refresh one. The public site never calls it. Customers see the `Film` rows already saved locally, so if TMDb is slow or down, the only effect is on a member of staff adding or refreshing a film that day. Customers browsing or booking aren't affected. There's no background sync.

Adding a film:

1. Staff search by title from the Films page. Titles aren't unique (sequels, remakes, foreign-language titles), so up to ten matches appear with a poster thumbnail, title and year, and staff pick the right one instead of the system guessing. A match that's already been added links to that film instead of offering it again.
2. Picking a match fetches the film from TMDb in one request, using `append_to_response=videos,release_dates`: the title, synopsis, runtime, poster, its videos and its UK certificates from the GB release dates. I left genres out, because nothing on the site uses them.
3. Nothing is saved yet. A review screen shows what TMDb sent, filled in for staff to check and change. A rating is only filled in when TMDb lists exactly one UK certificate the site recognises. With none, two that disagree, or one the site doesn't use, the rating is left for staff to choose, and a note says what TMDb listed. Staff also choose where the rating comes from: checked against the BBFC, from TMDb only, or not classified by the BBFC. Nothing is chosen for them, because confirming a rating shows it was reviewed, not that it was checked. A rating said to be from TMDb has to be one TMDb lists, and only a film the BBFC hasn't classified can be added without a rating.
4. Adding it saves a local `Film` row. What TMDb sent is kept in the session between steps 2 and 4, so saving doesn't call TMDb again. If that copy has expired, the film is fetched again for staff to check before adding. Two people adding the same film at once get one film: the unique `tmdb_id` stops the second, who is taken to the film the first one added.

Films with no TMDb entry. Not everything a venue shows is a commercial release with a TMDb page. Event cinema (a National Theatre Live broadcast), a Q&A screening or a private hire's own content wouldn't have one. The Films page links to adding a film by hand in the admin, with `tmdb_id` left empty and every field typed in. That stays available when TMDb isn't set up or can't be reached. A `Screening` doesn't need to know which path a film came from.

Images. I don't download and re-host posters. `Film.poster_path` stores TMDb's relative image path and the display URL is built from TMDb's image address at render time. TMDb serves these images for exactly this kind of use.

Trailers. A film can have several videos on TMDb (teasers, clips, trailers in different languages). The film page only embeds YouTube, so only YouTube videos TMDb marks as a trailer or teaser are offered. Clips and featurettes are left out, because a recent film can have dozens. The suggestion is an official English trailer, then any official trailer, then any trailer, and staff can choose another from TMDb's list or no trailer at all.

Failure handling. Two problems get two different messages, because they need different things done about them. If no token is set, or TMDb refuses it, the site isn't set up: staff are told "The film database isn't set up on this site. Films can still be added by hand", with a link to do that. If TMDb can't be reached, times out, returns an error or sends an answer with no title, it's a passing problem: staff see "Couldn't reach the film database, try again in a moment" with a Try again link. Neither is a crash. It's staff-only and not time-critical, so a clear message and a retry is proportionate, and a queued background retry would be overbuilt.

Rate limits and the token. Calls only happen when staff search, add or refresh, never on a customer page view. Searches are limited to 30 in ten minutes from one address, so a stuck button or a script can't run through TMDb's limits for everyone. The read access token is a server-side environment variable, `TMDB_API_TOKEN`, like the Stripe keys, and the browser never sees it. TMDb sits behind a small interface of its own (4.27), and the tests use a fake one, so they never call TMDb.

Refresh. Saved film data won't pick up a poster or synopsis that TMDb later corrects. Each film from TMDb has a "Refresh from TMDb" link on the Films page. It fetches the film again and shows what's saved beside what TMDb has now, field by field, as Same, Changed or TMDb has none. Nothing changes unless staff choose it:

- Each field TMDb's answer doesn't match offers three choices: "Use TMDb's new version", "Keep the existing TMDb text" or "Keep ours: written by our staff". Each starts on how the field is recorded now, so saving without touching anything changes nothing. A field whose source nobody knows has no starting choice and has to be chosen. A field TMDb no longer has can only be kept, and an empty one can take TMDb's or stay empty.
- A saved trailer TMDb still lists is kept as it is. One TMDb no longer lists is kept either as TMDb's or as ours, and staff can choose one of TMDb's instead.
- The confirmed rating stays unless staff choose another. Its source can be kept while the rating stays the same, but a new rating needs its source chosen again, so a BBFC check of the old rating can't carry over.
- A new runtime goes through the runtime rule in 4.1: upcoming screenings move with it, or nothing is saved and the clashes are listed.
- Content advice, whether it's on sale, the film's identity, its page address and its screenings are never touched.

The same rating rule applies in the admin. Changing a film's rating there without touching its source is refused and the source is cleared, so staff choose it again for the new rating.

### What's kept from TMDb, and for how long

TMDb's terms let its data be kept for up to six months. A film added by hand isn't cached TMDb data, and neither is anything staff wrote themselves, so the limit only applies to what actually came from TMDb. Three fields on `Film` keep track of that:

- `tmdb_fetched_at` is when TMDb's answer was fetched, not when staff saved it. Editing the film never changes it.
- `tmdb_fields` lists which of the title, synopsis, runtime, poster and trailer hold TMDb's content. Empty means none of them do. Null means nobody knows, which is the case for films imported before this was kept. A field TMDb sent stays TMDb's even if staff tidied it on the review screen, but a field TMDb left empty that staff filled in is ours. The admin shows both fields but nobody can type in them, and editing a film there never changes them. The database only accepts the five field names, each once.
- `age_rating_source` is where the rating comes from (checked against the BBFC, from TMDb only, or not classified by the BBFC), or blank if nobody knows. The database refuses a rating said to be checked or from TMDb when there's no rating.

Refreshing a film updates `tmdb_fields` from staff's choices. A field that matches TMDb's new answer stays TMDb's, or becomes TMDb's if nobody knew, but a field of ours stays ours. `tmdb_fetched_at` only moves to the new fetch if every field still recorded as TMDb's matches TMDb's new answer. Keeping any TMDb text or trailer from an older answer keeps the older date, so the six months keep counting from it. A rating from TMDb only counts as TMDb content, and it always matches, because the forms only take one TMDb lists.

The Films page shows each film's status, counted in calendar months from `tmdb_fetched_at`. When the day doesn't exist in the later month, the month's last day is used (31 August plus six months is 28 February).

| Status | When |
| --- | --- |
| Up to date | Fetched less than five months ago |
| Refresh due | Fetched five to six months ago |
| Refresh overdue | Fetched six months ago or more |
| Refresh required | From TMDb, but nobody knows what came from it or when it was fetched |
| No TMDb content | From TMDb, but none of its fields or its rating are TMDb's any more |
| Not applicable | Added by hand |

A rating that's from TMDb only, or whose source nobody knows, also shows "Not checked with the BBFC" under the rating.

Staff have to refresh a film, or replace or remove its TMDb content, before it's six months old. The status is a reminder and doesn't enforce anything: nothing deletes a film or hides its content, and nothing syncs in the background. That's enough for this project, but before any commercial use I'd make the limit enforce itself.

### Attribution and the terms of use

Every page's footer shows TMDb's logo with the notice "This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB." The logo is TMDb's own approved file, unchanged.

This is an assessment project, not a commercial site, and Stripe only runs in test mode, so no real money changes hands. TMDb's free API is for non-commercial use. Running the site as a real business would need TMDb's permission for commercial use first.

## 4.16 Authentication and registration flow

Signup asks for an email and password only. `Profile` (4.5) is created automatically by a signal when a `User` is created, so there's no second form. A membership tier is added later, on the profile page, if the customer chooses to become a Friend (see 4.18).

I'm using a custom user model, `accounts.User`, with email as the login field and no username. It subclasses Django's `AbstractUser`, removes `username`, sets `USERNAME_FIELD = 'email'`, and has its own manager so `createsuperuser` asks for an email. A custom user model has to exist before the first migration runs, because swapping one in later means rebuilding every table that points at `User`. So it goes in at the very start of the `accounts` app, before anything else is migrated. Django's own documentation recommends this for any new project, and doing it now costs almost nothing.

Email is unique in the database. Django's default `User` doesn't enforce unique email addresses, which is easy to forget because it feels like it should. Here the email field has `unique=True`, so one address can't create two accounts, and with no username there's nothing generated behind the scenes that could collide.

Emails are lowercased before they're saved or looked up, so `J.Smith@example.com` and `j.smith@example.com` are the same account. Strictly, the part before `@` can be case-sensitive, but mainstream providers don't treat it that way, and keeping them separate would let one person register twice by accident.

`Profile` stays separate from `User`. The user model holds only what's needed to log in, and membership data lives on the profile, so the auth model stays small.

Login and registration pages are for anonymous users only. A logged-in user who visits them is redirected away. This is a pass-level requirement, not a nicety.

Email verification is sent but doesn't block. A verification email goes out on registration, but the account works immediately. Someone registering to book a seat in the next five minutes shouldn't be stuck waiting for an email. Verification is a gentle reminder, such as a banner, not a gate. `User.email_verified_at` records when the customer followed the link. It sits on `User`, beside the address it describes, rather than on `Profile`, and a date says when as well as whether. Password reset uses the signed-token approach Django already provides, so I don't need a second token-storage model for verification.

Registration is required to complete an online checkout, but not to browse or select seats, and not for an in-venue card sale. These are two rules for two real-world contexts, not an inconsistency. Browsing and picking seats works anonymously, but finishing an online purchase needs an account, which gives the clear reason to register that the assessment criteria ask for, since booking history and the membership discount both depend on having one. In-venue sales stay guest-friendly (4.14) because a walk-up customer at a box office was never going to be asked to create an account first.

Seat holds surviving a mid-checkout login. Django rotates a user's session ID when they log in, as a defence against session fixation. `SeatHold` (4.8) is tied to `session_key`, so a customer who selects seats anonymously and then registers or logs in mid-checkout (exactly what "continue to checkout" prompts) would silently lose their hold the moment login succeeded. To prevent that, `SeatHold` carries a nullable `user` FK alongside `session_key`, and on a successful login any holds under the current session are reassigned to that user. It's a small addition, but without it the failure would be confusing and hard to reproduce, at exactly the moment a customer is trying to buy.

Staff logins are entirely separate: a different URL and a different login template (4.9, 4.12), unrelated to whether a staff member also has a personal customer account.

## 4.17 Accessibility implementation

The captioned and audio-described flags on `Screening` (4.1) are about the film experience. This section is about the website: making it usable by someone on a keyboard alone, with a screen reader, or with low vision.

The target is WCAG 2.1 AA, the practical, widely used baseline, which makes the "meets accessibility guidelines" pass criterion checkable instead of aspirational.

Structure and semantics. One `<h1>` per page, a logical heading order, and semantic landmarks (`<nav>`, `<main>`, `<footer>`) so a screen reader user can jump to a section instead of reading the page from the top. Anything clickable is a real `<button>` or `<a>`, never a `<div>` with a click handler, which gives keyboard and screen reader support without extra work.

Colour and contrast. The dark palette from [section 3 (Surface)](ux_design.md#v-surface) gets checked against WCAG's contrast ratios before I finalise it, not judged by eye. Text needs 4.5:1 against its background, and the gold accent needs checking wherever it's used for anything beyond large or decorative text, since a colour chosen for mood isn't automatically legible. Nothing is conveyed by colour alone. The seat map's key has four states: available, selected, sold, and outside section (an area closed for this screening, 4.1). A seat held by someone else shows as sold, since to anyone else it's simply unavailable. Wheelchair spaces and seats out of use have their own marks too. Each state gets a second signal as well as its colour, an icon or pattern plus a text label for screen readers, and sold seats are crossed out. A greyed-out priority screening (4.18) is conveyed by its text label and an accessible description, not just its dimmed colour.

The seat map is the most complex interactive component, so it gets specific treatment:

- Every seat is a real `<button>`, activated with Enter or Space. Nothing is hover-only or click-only.
- Each seat button meets the WCAG 2.2 minimum target size, at least 24 by 24 CSS pixels on desktop and about 30 on the phone's block view, with a gap between seats so a tap doesn't land on the neighbour. The 2.1 AA target doesn't ask for this, but a seat grid is exactly where small targets hurt.
- The whole map is a single tab stop. Arrow keys move between seats along the grid from 4.1, skipping aisles and gaps, using a roving `tabindex`: only the seat that has focus is in the tab order. Tabbing through every seat in a full auditorium would take hundreds of key presses, and Tab leaves the map in one press instead.
- Each seat's accessible name says what a screen reader user needs ("Circle, row C, seat 4, available"), built from the same fields as its label (4.1), not just a grid coordinate.
- The key and the film page both say "The circle is reached by stairs only. The stalls are step-free."
- Seats beside a wheelchair space carry `is_companion_seat` (4.1). When a customer picks a wheelchair space, the map prompts "Choose a seat for your companion" and offers those seats first. If the companion ends up elsewhere, a one-line notice says so and nothing is blocked. To everyone else they're ordinary seats, never held back.
- When a seat-hold conflict happens (4.8) and the page updates inline, the change is announced through an ARIA live region. A sighted user sees the seat change. A screen reader user has to be told it became unavailable, or the inline-update design from 4.8 fails for them.
- An "Accessible seating" filter shows only wheelchair spaces and the companion seats beside them.
- A "Best available" button holds the best free seats for the number of tickets chosen. It's a plain form post, so it works without the map at all.

An accessibility statement page gives the conformance target, the known issues and the box office phone number for anyone the site doesn't work for.

Forms (registration, checkout, enquiries, staff tools). Every input has a real, associated `<label>`. Validation errors are stated in text, not colour alone, and tied to their field so a screen reader announces which field the error belongs to.

Focus and motion. I'm defining a visible, high-contrast focus style for the dark theme instead of relying on the browser default, which can be hard to see on a very dark background, or removing it because it looks cleaner. Transitions and layout shifts respect `prefers-reduced-motion`, and trailers never autoplay, which is as much an accessibility decision as a stylistic one.

The fluid layout approach from _Every Layout_, chosen for its own reasons, also makes the site more resilient to text zoom and large-text browser settings than a pixel-fixed layout would be. Two separate decisions help each other here.

Verification. I won't assume accessible markup is accessible in practice. An automated pass (Lighthouse or axe) catches the mechanical issues: contrast, missing labels, landmark structure. A manual keyboard-only pass through the booking flow, the highest-risk journey, catches what tools can't, such as whether the arrow keys move around the seat map sensibly and whether the live region announces a lost seat. See [Testing](testing.md).

## 4.18 Ticket classes, membership tiers and priority booking

This replaces an earlier draft of the membership design, after I checked it against how the real Regal in Evesham structures things. Two changes came out of that: discounted showings belong to the screening, not the customer, and membership is a paid Friends scheme instead of a free, self-selected discount category.

Ticket classes. The real venue's site lists named categories (Silver Screen, Summer Saver, Family Super Saver, Subtitled, Live Event and others). A customer review confirms what one of these is: a specifically discounted showing (Silver Screen, priced around £8 against a higher standard price), not a discount worked out from who is booking. I model that directly. `TicketClass` (4.1) is a label with an optional default price, assigned to a `Screening` when it's created. Staff pick the class, the system suggests prices, and staff can override any of them. There is no age or identity check, because there isn't meant to be one. Anyone can book a Silver Screen showing. It's priced for that audience.

Membership as a paid Friends scheme. `MembershipTier` (4.4) replaces the free, self-selected OAP/Family/Student category from the earlier draft with a paid, tiered scheme of the kind UK theatres commonly use, such as Chelmsford Theatre's entry tier with priority booking and a higher tier adding discounts. A customer buys a tier with a one-off Stripe charge (the same `card_online` pattern as a booking, not a new payment mechanism), which sets `Profile.membership_tier` and `membership_expires_at` to one year from purchase.

No auto-renewal. Membership doesn't renew or charge a saved card when it lapses. That would mean recurring billing, a much bigger feature involving Stripe subscriptions and their own webhook events, and out of proportion to this project. A lapsed member sees a "renew your membership" prompt and repeats the same one-off purchase. This is a scope boundary, like the other "beyond this submission" notes in 4.12.

Priority booking. `Screening.public_onsale_at` (4.1) is when a screening opens to the general public. Before that, only a member whose tier's `priority_booking_hours` covers the gap can book it, that is, when `now >= public_onsale_at - tier.priority_booking_hours`. If `public_onsale_at` is blank, the screening is members-only permanently, instead of counting down to a public date. That's the same mechanism as something like a members' Q&A event, with no eventual public on-sale. One field serves both purposes, with no pair of booleans that could contradict each other. Because blank means Friends only, a new screening's `public_onsale_at` defaults to the moment it's made, so it's on general sale unless staff set a later time, and making one Friends only means clearing the field. Screenings made before priority booking existed were put on general sale by the migration that added the default.

Priority screenings stay visible. A screening that isn't yet open to the public still appears in listings to everyone, greyed out with a short text label, "Friends from Thu 31 Dec 09:00", "Open to all Sat 2 Jan 09:00" once Friends can book, or "Friends only" where `public_onsale_at` is blank, and the label links to the membership page. The seat page gives the full sentence, "Friends can book from Thursday 31 December at 09:00, open to all from Saturday 2 January at 09:00", in place of the seat map, and holding seats is refused at every step, not only hidden. For a visitor or a non-member, "Friends can book from" uses the shortest priority of any tier on sale, so it's true for every member. A member still waiting is given their own tier's time, so a Premium Friend isn't told the later Friend time. A non-member can see a showing they want and exactly what would let them book it, which gives the membership scheme a concrete reason to exist at the moment it matters.

Ticket and food and drink discounts from a member's tier apply through the order in 4.10, taken off each ticket and item on its own. The two demo tiers, Friend (£30 a year, 48 hours' priority) and Premium Friend (£60, 72 hours, 10% off tickets and food and drink, two free tickets), come from the `seed_tiers` command, run by hand like `seed_seats`, never from a migration.

What this removes from the earlier design: the old self-declared membership category and the staff "verify a member's ID" action. A paid membership's validity is a `membership_expires_at` check, not a judgement staff make in person. That's one less thing for Front of House to manage and one less field in the schema without a clear purpose.

## 4.19 Private hire and screening visibility

`EnquiryRequest` (4.6) handles the first private hire or event conversation, but nothing so far connected it to an actual bookable (or unbookable) `Screening`. I had to settle how an agreed hire becomes a real screening, and whether the public should see or book it.

There's no automatic conversion. Once terms are agreed with a hirer, staff create a `Screening` the same way as any other: pick a film (or, for a non-film event, a manually added `Film` per 4.15), a screen and a date and time, and tick `is_private`. Automating enquiry to screening would also mean handling quoting and invoicing, a different and larger feature area than a booking system. A manual step here is a scope boundary. For traceability, `EnquiryRequest.resulting_screening` links back to the `Screening` that came out of the conversation.

What `is_private = True` changes:

- The screening doesn't appear in public "what's on" listings.
- Online booking by customers is blocked for it entirely, since there's no public seat map to book against.
- It still takes part in the overlap check (4.1). A private hire occupies the screen for that slot, so it has to block public screenings from clashing with it like any other.
- If the hirer wants individual seats tracked instead of a single flat-fee block, staff create those bookings through the in-venue flow (4.14). A private hire's seats are no different from a staff-assisted walk-up sale arranged in advance.

Payment for the hire itself stays outside this system. The fee is negotiated and settled through the enquiry conversation (an invoice, a bank transfer, whatever the venue already does) and not through Stripe. A quoting and invoicing flow is out of scope, and private hire agreements are usually too bespoke (catering add-ons, differing durations, negotiated rates) for a fixed per-seat checkout. `is_private` reserves the slot and controls visibility. It doesn't process the hire's payment.

## 4.20 Live booking summary ("Ledger")

A booking involves several things that change independently as a customer moves through it: seats selected, ticket types, concessions added, a voucher entered, a membership discount applied. A summary that only updates on the next page turn is a common weak point in booking flows, so I'm designing it out from the start.

The pattern is a sticky summary panel, visible throughout seat selection and checkout, that updates the moment something changes, with a line for each ticket type. Two things make it correct as well as responsive:

- Optimistic client-side updates, reconciled on the server. The displayed total recalculates in the browser the moment something changes, using prices already on the page, so it feels instant. At each real step (moving from seat selection to checkout, for example) the server recalculates the total from scratch using the order in 4.10, and that figure is what's charged. The client-side number is a responsive preview and the server-side number is the source of truth. A customer should never see a total that later turns out to be wrong, and since both use the same logic they shouldn't disagree in practice.
- It's a block, not a composition pattern, in CUBE CSS terms (3.II). `.booking-summary` is a specific, scoped component with its own behaviour, using a stack internally for its vertical rhythm, not a general layout primitive reused elsewhere.

This supports the principle in the design scope (3.II) that the customer is shown progress and feedback on transactions.

## 4.21 Data integrity and deletion policy

Every foreign key in Django needs an explicit `on_delete` behaviour, and the tempting default of `CASCADE` everywhere is dangerous here. Deleting a `Film` must never be able to wipe every `Screening`, and through it every `Booking`, ever made against it. A manager tidying old film entries is exactly the kind of action that could destroy sales history the business would want: which screenings sold well, at what times, and when.

I've stated the policy once instead of deciding model by model.

`PROTECT` applies to any foreign key pointing at something with financial or historical value: `Booking.screening`, `SeatBooking.booking`, `SeatBooking.seat`, `SeatBooking.screening`, `SeatBooking.ticket_type`, `OrderItem.booking`, `OrderItem.product`, `Cancellation.booking`, `Refund.booking`, `Refund.membership_purchase`, `Refund.seat_booking`, `Refund.order_item`, `Refund.created_by`, `Booking.promo_code`, `PromoCode.film`, `PromoCode.screening`, `StockMovement.product`, `StockMovement.created_by`, `TillReconciliation.closed_by`, `TillReconciliation.signed_off_by`, `MembershipPurchase.tier`, `Profile.membership_tier`, `AuditLogEntry.actor`, `AuditLogEntry.related_booking`, `AuditLogEntry.related_voucher`, `Screening.film`, `Screening.screen`, `Screening.ticket_class`, `Screening.layout` and `ScreeningPrice.ticket_type`. The database refuses the delete. A film, screen, product, ticket class, ticket type or layout that needs retiring is marked inactive instead, so the record stays intact and queryable. Staff accounts are deactivated rather than deleted, which is what `PROTECT` on `AuditLogEntry.actor` relies on: the log always names a real person.

`SET_NULL` applies only where losing the reference is harmless: `Booking.created_by` and `Booking.checked_in_by` (if a staff account is later removed, the sale and its figures stand, and the audit log still names who checked the party in), `Booking.voucher_used` and `Booking.membership_tier_at_booking`, since the snapshot fields on `Booking` already capture what mattered at the time, and also `Voucher.purchased_by`, `Voucher.source_booking`, `Cancellation.decided_by`, `EnquiryRequest.resulting_screening` and `OutboundEmail.booking`. `Booking.user`, `MembershipPurchase.user` and `AuditLogEntry.related_user` are `SET_NULL` for a different reason. A customer can ask for their account to be deleted under UK GDPR, and the account can then be removed while the bookings and sales figures stay, with no user attached. An audit entry about the account keeps what was done and why, without naming whose account it was.

`CASCADE` is for true parent and child ownership, where the child has no meaning without its parent: `Profile` on `User`, `SeatHold` on `User`, `Screening`, `Seat`, `TicketType` and its pending `Booking`, `ScreeningPrice` and `ScreeningClosedArea` on `Screening`, `Seat` and `SeatingLayout` on `Screen`, and `Seat` on `SeatingLayout`. Deleting a screening created in error, before it had any bookings, takes its holds, prices and closed areas with it. A hold is never worth keeping once anything it points at has gone, since it's only a seat still in progress.

## 4.22 Customer cancellations and refunds

What the law says, and what it doesn't. Tickets for a specific date and time fall under an exemption in Regulation 28(1)(h) of the Consumer Contracts Regulations 2013, which removes the 14-day change-of-mind right for services related to leisure activities where the contract sets a specific date or period. A customer therefore has no statutory right to cancel a cinema booking because they chose the wrong showing, and any cancellation window is the venue's own goodwill policy. The opposite case is different. When the venue cancels a showing, the customer generally has a right to their money back, which is why 4.11 offers a card refund alongside the voucher.

Memberships and gift vouchers may be different. Neither has a fixed performance date, so the 14-day right may apply to them. I haven't checked this against official guidance (Citizens Advice, GOV.UK), so the rule below is a design choice, not a statement of the legal position. An unspent gift voucher can be refunded in full to the card within 14 days of purchase. The real Regal says its gift cards are non-refundable, so mine is deliberately more generous. A membership can be refunded in full within 14 days if no booking has used its discount or priority access. If one has, the refund is declined or reduced by hand, with the reason logged. After 14 days there's no refund for either, apart from cancellations the venue makes. The 14 days is a venue setting, `withdrawal_days` (4.23), read through `get_settings()` wherever this rule applies, so if the legal position turns out to be different it's a one-field change. For a membership, staff do this from the customer's account page, which lists their memberships, behind its own `refund_membership` permission and with a required reason that goes in the audit log, and there's no self-service button. A booking has used a membership if it's live, paid in that membership's year since it was bought, and took its discount, a free ticket, or a seat before general sale, so a Friend's booking made after general sale doesn't count. A used membership is declined with the booking named, and a reduced refund is left to Stripe's dashboard. A refunded membership resets the profile to the year before, for a renewal, or to no membership, and a year followed by a renewal waits for the renewal to be refunded first. The voucher and membership purchase pages state the rule in one sentence. This section is general information, not legal advice.

The flow. From My Bookings, a customer can request cancellation of an upcoming booking up to a venue-set number of hours before the showing (24 by default, see 4.23). The request creates a `Cancellation` record (4.2) with an optional reason and moves the booking to `cancellation_requested`. A staff member holding `cancel_booking` reviews it and approves or declines it, with a note either way. Approving gives the customer a voucher for the booking's value minus the venue's cancellation fee (`cancellation_fee_pence`, 0 by default, see 4.23). `cancel_booking` covers that voucher, since it's the outcome of the approval. `issue_voucher` is only for a voucher issued by hand, outside a cancellation. The fee is recorded on the `Cancellation`. The booking's value includes any food and drink, so the voucher covers the whole total and the order is cancelled with the seats (4.3). Food that staff have already marked preparing or delivered can't be cancelled without a note from someone holding `cancel_started_food`, a Manager by default, since the venue has started the work (4.3). Anyone else sees that a Manager is needed, and can still decline. The seats are released immediately, the booking becomes `cancelled`, and an `AuditLogEntry` records who approved it and why. A card refund for a cancellation the customer started is an exception, for a Manager holding `refund_booking`, with a reason. It's a Refund to card button beside Decline on the same request, using the same note, and the customer is emailed what goes back where. What the card paid goes back in full with no cancellation fee, since the fee is only ever taken off a voucher, and the booking becomes `refunded`. A booking paid at the venue's own card terminal, or marked paid with no Stripe payment behind it, can't be refunded through the site, so the button isn't offered and staff refund it at the terminal or issue a voucher. Declining marks the `Cancellation` declined with the note, returns the booking to `paid`, tells the customer, and is logged too. This reuses the refund path from journey 15, so it adds one status and one queue and not a second mechanism.

This follows the real Regal's own policy, which exchanges a booking for the same film for a £3 fee and doesn't refund to the card. A voucher here can be spent on any film, so it's slightly more generous than the real exchange. When the venue cancels a showing there's no fee, and the customer gets a refund by default or a voucher if they prefer (4.11).

Inside the cutoff, the answer is a phone call. Within the window, the cancellation page doesn't offer the request form. It shows the venue's phone number and opening hours and explains that staff may be able to help. This is a human decision on purpose. A half-empty showing two hours away is a different judgement from one that is nearly sold out, and the system can't make that call. A staff member with the permission can cancel any booking at any time, since the cutoff limits the customer's self-service request, not the venue.

Making the phone route work. The cancellation policy is shown before payment, next to the total, as well as on the confirmation screen and in My Bookings. The booking reference appears prominently on the confirmation so it can be read out over the phone, and staff can find a booking by reference or by the email lookup used for in-venue sales (4.14).

A grace period is a Could, and I haven't built it. A short window after purchase (30 minutes, say) would let a customer cancel online even inside the cutoff, for someone who notices a wrong date seconds after booking. The cutoff would become the later of "cutoff hours before the showing" and "30 minutes after booking". The phone route covers the same case, so it stays out until real use shows it's missed.

Sources for the legal background: [NI Business Info, exemptions from the right to cancel consumer contracts](https://www.nibusinessinfo.co.uk/content/exemptions-right-cancel-consumer-contracts); [Legal Documents, event ticketing consumer rights and protections](https://www.legaldocuments.co.uk/consumer-law-rights-and-remedies/event-ticketing-consumer-rights-and-protections/).

## 4.23 Venue settings, and what is law versus policy

The system provides mechanisms and the venue owns the policy. A made-up cinema's choices shouldn't be baked into a booking platform that any venue could use. `VenueSettings` is a model in the `venue` app with a single row, holding the values a venue is most likely to want to change. Staff holding `manage_venue_settings`, Managers by default, edit it on its own staff page, Venue settings, which groups the fields under booking, cancellations and refunds, gift vouchers, food and drink, and the venue's details, each with a one-line explanation. Saving asks for a reason, and every change writes one `setting_changed` audit entry with each field changed and its old and new values. The Django admin shows the settings but can't change them, and links to the page, so no change can skip the log. I first planned to edit them in the admin, with only some changes logged, and moved them to their own page so that every change has a name and a reason, as other sensitive staff actions do. Its defaults are set in the migration that creates it, so a fresh deployment works before anyone has opened the admin. Code never reads the row directly. It calls one accessor, `get_settings()`, so there's one place that knows where settings come from.

- the cancellation cutoff, in hours (default 24)
- the cancellation fee taken off the voucher when a customer cancels, `cancellation_fee_pence` (default 0). It's never charged when the venue cancels (4.22).
- the seat-hold length (default 10 minutes, see 4.8)
- how many minutes before the start online sales close (default 0, so sales close at the listed start time, matching the real venue's terms, which admit no one after the film starts)
- the trailer time before a film and the turnaround time after it, used for the no-overlap rule (defaults 20 and 15 minutes, see 4.1)
- the smallest and largest gift voucher a customer can buy, in whole pounds (defaults £10 and £100, see 4.26)
- how many days after buying a membership or gift voucher it can be refunded unused, `withdrawal_days` (default 14, see 4.22)
- how many minutes before the start food and drink orders close, `food_order_cutoff_minutes` (default 90, see 4.3)
- how many minutes before the start a bar collection is ready, `bar_collection_minutes_before` (default 30)
- whether seat delivery is on by default, `table_service_default` (default on). A screening can override it (4.1).
- the most tickets one booking can have, `max_tickets_per_booking` (default 10), which also caps how many seats one session can hold at once (4.29)
- whether online sales are paused, `online_sales_paused` (default off). While it's on, browsing still works but no new holds or checkouts start, pending bookings can still finish, and in-venue booking carries on. Pages say sales are paused and give the box office number. It has its own small staff page, behind its own permission, `pause_online_sales`, so whoever is on shift can pause sales in an emergency without being able to change anything else. The page shows whether sales are on, asks why, and pauses or resumes them, writing a `setting_changed` audit entry with that reason. The admin and the settings page show the switch but don't change it, and link to its page, so a pause is never left out of the log.
- the venue's phone number, address and opening hours, shown in the footer and on the cancellation page. Opening hours are one plain-text field. The defaults are placeholders, since the venue is fictional: the phone number is 01632 960 123, from the range Ofcom keeps for drama and fiction, and the address is left blank. The real Regal is in Evesham, and its town next to the name would read as if this site were that cinema, so the footer only shows an address when one has been set, and it always says the venue is fictional and not connected to any real cinema.

The 30-minute cap on total hold time isn't a setting. It matches the shortest session Stripe Checkout allows, so the extension at Pay can always cover a whole session (4.8, 4.13), and making it smaller would break that. For the same reason the hold length can't be set above 30 minutes.

Membership tiers, prices, ticket classes, ticket types and permission groups are already data, so they need no special handling. The numbers quoted elsewhere in this document (24 hours, 10 minutes and so on) are shipped defaults, not rules.

Some behaviours stay fixed because they bind a venue whatever its preferences: the refund owed when the venue cancels a showing (4.11), the required reason and named actor on every sensitive action (4.9), and the cancellation-right position in 4.22. Everything else is a default the venue can change.

## 4.24 Project structure

Every app follows the same layout, so finding a file never depends on which app it's in.

```text
regal-cinema/
├── regal/                  project package: settings.py, urls.py, wsgi.py
├── accounts/ screenings/ bookings/ concessions/ membership/ venue/ staff/
│   ├── models.py           data and the rules that must always hold
│   ├── services.py         business logic (only where an app has any)
│   ├── views.py  forms.py  admin.py
│   ├── urls.py             customer routes
│   ├── staff_urls.py       staff routes, mounted under /staff/ (only where needed)
│   ├── templates/<app>/    the app's own templates
│   └── tests/              test_models.py, test_services.py, test_views.py
├── payments/               the payments module (4.27): the interface, Stripe and the fake provider, with no models
├── templates/              base.html, shared partials, error pages
├── static/
│   ├── css/                main.css and this project's own blocks, in LooseLeaf UI's layers
│   ├── theme/              the Regal theme for LooseLeaf: design-tokens.json and the files compiled from it
│   └── js/                 hand-written scripts, one file per feature (seat-map.js)
├── docs/
├── manage.py  requirements.txt  .env.example
```

There's one settings module. Anything that differs between my machine and Render (the database URL, secret key, Stripe and TMDb keys, `DEBUG`) comes from environment variables, and `DEBUG` defaults to off, so a missing variable fails safe. `.env.example` lists every variable with a dummy value. The real `.env` is never committed.

The CSS comes from LooseLeaf UI, my CUBE CSS design system, installed as the `django-looseleaf` package. `base.html` loads three stylesheets in order: LooseLeaf's, the Regal theme from `static/theme/`, and this project's `static/css/main.css`. LooseLeaf declares the cascade layers in CUBE order (`@layer reset, global, compositions, blocks, motion, utilities`), and `main.css` imports each of this project's files into one of them, so a file's place in the cascade is set by its layer, whatever the selectors' specificity. The theme only sets token values, in LooseLeaf's `global` layer. It's compiled from `design-tokens.json` with LooseLeaf's command-line tool, and I commit the compiled files, so there's still no build step when the site deploys. WhiteNoise serves every file compressed with a long cache lifetime.

Third-party code stays out of these folders. Python libraries come in through `requirements.txt`, and if I ever include anything vendored by hand it goes in `static/vendor/`, credited in the README.

## 4.25 URL conventions

Paths are lowercase, use hyphens between words, end with a slash, and name things in the plural for a list (`/films/`) and by key for one item (`/films/<slug>/`). Films use a slug because their pages are public and worth reading. Screenings and bookings use their primary key, or the booking reference where a customer might read it out. Each app's `urls.py` sets an `app_name`, and every route has a name in the form `<app>:<thing>_<action>`, such as `screenings:screening_detail` or `bookings:checkout_pay`. Templates and redirects always use `{% url %}` or `reverse()` with that name, never a typed path.

| Path                         | App                    | What it is                                                     |
| :--------------------------- | :--------------------- | :------------------------------------------------------------- |
| `/`                          | `screenings`           | What's on, in Reel rows                                        |
| `/films/<slug>/`             | `screenings`           | Film detail and showtimes                                      |
| `/screenings/<id>/`          | `bookings`             | Seat map and ticket types for one screening                    |
| `/booking/...`               | `bookings`             | Checkout steps and confirmation            |
| `/payments/webhook/`        | `bookings`             | The Stripe webhook, at the address registered with Stripe      |
| `/account/...`               | `accounts`, `bookings` | Register, log in, log out, profile, My Bookings                |
| `/membership/`               | `membership`           | Tiers and buying a membership                                  |
| `/hire/`                     | `venue`                | Private hire enquiry form                                      |
| `/about/`, `/accessibility/` | `venue`                | Static pages                                                   |
| `/staff/<app>/...`           | each app               | Staff routes from each app's `staff_urls.py` (4.9)             |

Staff URLs are mounted under `/staff/` in the project's `urls.py`, one prefix per app (`/staff/screenings/`, `/staff/bookings/`), so the staff area has a single entry point while each view still lives in the app that owns its data.

## 4.26 Gift vouchers

A customer buys a gift voucher the same way they buy anything else online. The page offers buttons for £10, £20, £50 and £100, and an "other amount" field for any whole number of pounds between the smallest and largest values set in the venue settings (4.23). The system then creates a `Voucher` with `source='purchased'`, `purchased_by` set to the customer, the amount as both `initial_value_pence` and `remaining_value_pence`, `is_active` false, and the Stripe Checkout Session ID. At that point the voucher can't be redeemed.

When Stripe's success webhook arrives (4.13), the voucher is activated, and the purchaser sees the code on screen and receives it by email. A repeated webhook neither activates it nor sends it twice. If the purchaser leaves Stripe without paying, the voucher stays inactive and unusable, and they can try again. The code is random and unguessable, and it's the only thing needed to spend the balance, like a physical gift card. Redemption follows the order in 4.10. Like every voucher, it expires a year after it was bought (4.4).

Buying needs an account, as any online purchase does (4.16). The purchase page states the 14-day refund rule from 4.22 in one sentence, and whether the legal 14-day cancellation right applies to gift vouchers is one of the questions in 4.22 I haven't checked yet.

## 4.27 Payments behind one interface

Every call to Stripe goes through one payments module with a small interface: create a Checkout Session, refund a payment, and look up the fee and net amount for a payment. Stripe is the only real implementation. I've kept the interface narrow enough to fit another provider such as Braintree too (a client token, hosted fields or Drop-in, a transaction and a refund), but I'm not building a second version. A fake provider implements the same interface for the tests and for demo mode, so the test suite never calls Stripe.

Money stays in integer pence throughout. I haven't checked whether Stripe returns its fee when a payment is refunded, so a refund records the amount refunded and doesn't assume the fee comes back.

Payments, email and TMDb each sit behind a small interface of their own, and views call services, never a provider directly, so swapping one is a change in one place. A booking's reference never changes once it's made. For now the Excel exports (4.28) are how another system takes data out. There's no public API.

## 4.28 Reports and exports

The sales overview (4.9) grows into reports a venue would actually run, each computed from existing rows so no figure is stored twice:

- Attendance: tickets on checked-in bookings against tickets sold, per screening, film and day, with the no-show rate. Screenings go by the day they start, and cancelled ones are left out. Infants have no seat, so they aren't counted. A film's or day's rate is worked out again from its sums, not averaged across screenings.
- Occupancy: seats sold against bookable seats, per screening, film and day. Bookable seats are a screening's seats from 4.1, which already leave out closed areas and seats out of use, read from the cached layout so more screenings add no queries.
- Reconciliation, by payment date: bookings, card takings, the amount paid by voucher, refunds, Stripe fees, the net and disputes. Its totals must equal the sum of the bookings it covers, and a test proves it. Payments still waiting for Stripe to give its fee are counted. A refund stores only when it was made, so that's its date, and disputes go by the day they were opened. Refunds of a second payment (4.32) are a line of their own, as that money was never counted as taken, and pending or failed refunds are counted but not added in. Memberships paid by card and their refunds are listed beside the bookings, so the card total can be matched to Stripe, but kept out of the booking takings.
- Payment cost: the effective fee rate by month, by order size (under £10, £10 to £19.99, £20 to £39.99 and £40 or more, by what the card paid) and by payment method, on online card payments whose fee is known, with refunds and disputes shown separately under reconciliation. A card payment at the venue has no Stripe fee.

Every report is filtered by a date range, the last 30 days unless others are chosen, kept in the address. The whole page downloads as one Excel workbook (`.xlsx`, written with `openpyxl`) with a sheet per report, each built from the same function as its section of the page so it holds the same rows. Money is written in pounds as numbers, so the cells add up. Access stays behind `view_sales_dashboard` (4.9).

The reconciliation report is also designed to download as a plain CSV ledger, one row per ticket, food line and refund: date, reference, description, net, VAT, gross, payment fee and method. That isn't built yet. No accounting software is connected, and the layout is written down so a connection could follow.

## 4.29 Abuse controls and staff sign-in

Logging in, registering, resetting a password, holding seats and entering a promo or voucher code are rate limited through Django's database cache, so the two workers in `render.yaml` share the same counts. Anyone who goes over a limit gets a plain page with a one-line message and a 429 status, and nothing is tracked about them: counts are kept under a hash of the visitor's address, never the address itself, and expire with their window. The limits per visitor are ten tries at logging in every fifteen minutes, shared by the customer and staff login pages, five registrations and five password reset requests an hour, twenty tries at holding seats every ten minutes, and ten tries each at entering a voucher code and a promo code every ten minutes, so a code can't be found by guessing.

The site never sees or stores card details. Payment happens on Stripe's own page, and Stripe's fraud checks and 3D Secure stay switched on in every Checkout Session. In production the session and CSRF cookies are secure, HSTS is on, Render redirects plain HTTP to HTTPS (development log, 25 October), and pages send a basic content security policy. Dependencies are checked with `pip-audit`, and the result is recorded in the testing doc.

Any account with a staff permission signs in with a second step, a code from an authenticator app (`django-otp`). Customers aren't asked for one. It's the first thing to cut if time runs short.

## 4.30 Personal data

A privacy page says in plain English what the site holds, why, how long it keeps it, and who it's shared with: Stripe for payments and the email provider for sending mail. A logged-in customer can download their data as one JSON file: their account details, every booking with its seats, ticket types and amounts, their cancellation requests with the notes on them, any refunds, and the emails the site sent them, by subject and date. Nothing about anyone else is in it. Deleting an account follows 4.21 and needs the password again: the account is removed with any seats it was holding, and so are the emails sent to its address, since they repeat its booking details. The bookings, refunds and cancellations stay with no customer attached. A staff account can't be deleted this way.

The privacy page states how long each kind of record is kept, and the code keeps them for exactly that long:

- an account, until the customer deletes it
- bookings and payments, linked to the account for six years after the screening, then kept only as sales figures with no customer attached
- emails from the site, 90 days after they were written, whether or not they were sent, then deleted
- a login session, two weeks, after which expired ones are cleared
- held seats, a day after they ran out, and a booking never paid for, seven days (4.32)
- rate-limit counts, which hold a hashed address and never the address itself, until their window ends, an hour at most

The scheduled job (4.32) removes the customer link from bookings over six years old, deletes emails over 90 days old and clears expired sessions, each safe to run twice.

Cookies are essential only: the session, CSRF and the theme preference. There are no analytics, no advertising pixels and no third-party scripts on the site's pages (Stripe's hosted page is Stripe's own), so there's no consent banner, and the privacy page says why. Nothing that sets another cookie or loads an outside script goes in without the privacy page changing first.

The site asks for as little as it can: no phone number, date of birth or address. Logs and audit entries hold ids and reasons, never personal or card details. Financial records are kept for six years, which I believe is the requirement but haven't checked, so the privacy page doesn't state it as law. The privacy page lists who processes data for the site: Stripe for payments, Google's Gmail for sending email, Render for hosting, and Neon for the database, both in Frankfurt. It also says that posters load from TMDb's image server (4.15), which sees a visitor's internet address but not which page they're on.

## 4.31 Backups and restoring

A management command dumps the database to a file, and the steps to restore it are written down and tested by doing it. The free Neon plan isn't a production backup plan, and I don't treat it as one. Indexes cover the lookups the busiest pages make: `Screening.date_time`, a booking's reference (already unique) and the seats sold for a screening.

The steps, what could be lost and what staff do while something is down are in the [recovery plan](recovery.md).

## 4.32 When things go wrong

I'm designing on the assumption that things will sometimes go wrong: a payment fails, a customer pays twice, a webhook never arrives, a booking needs changing, a refund is asked for. The site should handle those as calmly as it handles an ordinary booking.

One confirmation function. Everything that has to happen together when a booking is paid lives in `confirm_booking(booking, payment)`, inside one transaction: lock the booking, return quietly if it's already paid, turn the holds into `SeatBooking` rows, set the paid fields and snapshot the prices, discounts and tier. If the seats were lost it takes the automatic refund path from 4.13. A seat counts as lost if another sale has it, or if the booking has fewer holds than its `seat_count`, which happens when a hold ran out and someone else held the seat. Calling it twice changes nothing. Looking up the payment fee and sending the confirmation email happen after the commit, so either can fail without undoing the booking. A test forces a failure halfway through and checks that nothing partial was saved.

Checkout can't be created twice. A Checkout Session is created with a Stripe idempotency key built from the pending booking, a hash of its basket and the total, so a repeated request returns the same session. A booking has at most one live session: Pay returns to the open session only if its amount and basket are unchanged, and otherwise expires it before making a new one. The Pay button shows LooseLeaf's loading state, and the server ignores a second submit.

A booking is confirmed only for what was paid. Pay stores the amount the session charges as `checkout_amount_pence` and a hash of the basket as `checkout_fingerprint`: each seat with its ticket type and fixed price, the food as charged and how it's handed over, the infants and the voucher. A payment confirms the booking only if it's for the booking's current session, for that amount, and the basket still gives the same hash. Anything else, such as an older session paid in another tab after the basket changed, is refunded automatically with the reason `out_of_date_payment` and listed for staff, and the booking stays pending so the customer can pay for what's in their basket now. A booking with fewer holds than seats has lost seats, and takes the late payment path in 4.13 instead.

Paying twice. If a payment arrives for a booking that another payment has already paid for, the second one is refunded automatically with the reason `duplicate_payment`, the same way as a payment that arrives after the seats were lost, and it's listed for staff. On check-your-order, a customer who already has a paid booking for the same screening sees a notice linking to it, which doesn't stop them booking again. Memberships follow the same rule (4.4): a second payment for a membership already paid is refunded with the same reason, and so is a payment for a different tier from a customer who became a member in another tab, who is emailed to say why. Both are listed for staff with the booking ones.

A webhook that never arrives. `recheck_payment(booking)` asks Stripe for the Checkout Session and, if it's been paid, confirms it through `confirm_booking`, so it's safe to run alongside the webhook. Staff have a "Check with Stripe" action, behind `view_attention`, on any pending booking whose session is more than five minutes old. A booking confirmed this way gets a `payment_confirmed` audit entry naming the staff member, and its reason says the payment was found by asking Stripe. The confirming page checks a few times and then says the payment is still being confirmed and an email will follow, with a plain refresh link that works without JavaScript.

Scheduled work. Two management commands, `send_reminders` and `reconcile_pending`, run when cron-job.org posts to one endpoint, `/tasks/run/`, the same service that already keeps the site awake. The endpoint needs a secret token from the environment, `SCHEDULED_TASK_TOKEN`, sent as a bearer token, so nobody else can trigger it, and with no token set nothing can. It runs on its own cron-job.org job about once an hour, not at the pace of the `/health/` ping, because it uses the database and Neon's free plan has a monthly compute allowance. What each command did is sent back and written to the log. Render's own cron jobs are a separate paid service type, which I haven't checked. Each command is safe to run twice. `reconcile_pending` does the same check for sessions between 10 minutes and 24 hours old and writes an audit entry for each booking it confirms, with the system user as the actor. It sends again any refund that failed, and any refund or email still waiting to go more than five minutes after it was made, so it never doubles the send that follows its commit. An email stops after its fifth try (4.20), and a refund keeps its idempotency key. It also looks up any missing Stripe fee. Then it tidies up, keeping records only as long as the privacy page says (4.30): it deletes holds that expired more than 24 hours ago, and pending bookings abandoned for more than seven days with their holds, never a paid booking, and never a pending one with a refund, sold seat, cancellation or audit entry, because money or history is attached to it. It also removes the customer link from bookings whose screening was over six years ago, deletes emails written over 90 days ago, sent or not, and clears expired login sessions. It logs how many it removed. These are the only scheduled work: holds still expire lazily (4.8), and nothing else depends on a timer.

Moving a customer's seats. A staff action moves a paid booking to other seats in the same screening: the same tickets at the same prices, the old `SeatBooking` rows kept with `released_at` set, behind its own permission, with an audit entry and a reason, and a new confirmation email. Anything bigger, another screening or other ticket types, is a cancellation and a new booking, as 4.22 already sets out.

Refunding part of a booking. A Manager holding `refund_booking` can refund single tickets or food lines from the booking's refund page, reached from the guest list, with a required reason and an audit entry (`refund`). The page offers each line not yet refunded at its snapshotted price, which is what goes back. Each line is its own `Refund` row linked to its `SeatBooking` or `OrderItem` (4.2), and the database allows one refund per line that hasn't failed, so a line can't be refunded twice, whether the form is sent twice or two Managers send it at once. The booking's row is locked while the refund is worked out. What is left to refund is worked out in one place, `refund_balance`, from what the card and the voucher paid and the booking's `Refund` rows, never from a stored figure. The money goes back to the card first, up to what the card paid less what has already gone back to it, and anything over that goes back on the voucher, the split in 4.13, so neither ever gets back more than it paid. Every other refund reads the same balance: a whole-booking refund, a customer's cancellation with its fee, and a cancelled screening's refund or voucher each pay only what is left after a part refund. The receipt and My bookings keep the totals first paid, and My bookings and the guest list mark each refunded line in words. Before the screening, a refunded ticket's seat goes back on sale (`released_at` is set). After it, nothing is released, since the refund is goodwill. A refunded food line is cancelled whole (4.3). The booking becomes `refunded` once every ticket and food line on it has been refunded, not when the money runs out, so a free ticket still on a booking keeps it standing. The customer is emailed which lines were refunded and what went back where, and the staff reason stays in the audit log. A booking paid at the venue's own card terminal, or marked paid by hand, can't be refunded through the site (4.22), so the guest list doesn't link it and the page sends staff to the terminal. A refund that fails is stored as failed and still counts as owed to the card, so the next line isn't paid to the card twice. It's sent again with the same idempotency key, by the scheduled job or by staff from the needs-attention page, where it's listed.

Error pages. Plain custom 403, 404, 500 and 503 pages give the box office phone number from the venue settings, so a customer always has somewhere to turn.

The guest list. A staff page for each screening lists every booking with its reference, the customer's email, seats, ticket types, any proof reminders, the food order and how it's handed over, and whether the party has checked in. It prints cleanly and downloads, so staff can take it to the door if the site is down. It needs `view_bookings`.

What needs attention. A staff page behind `view_attention`, held by both default groups, counts what needs a person and lists each item with its action beside it: pending bookings whose Checkout Session started between five minutes and a day ago, with Check with Stripe; emails that failed, or are still queued an hour after they were written, with Send again, which gives the email a fresh five tries; failed refunds, with Try again for staff holding `refund_booking`, logged as a refund under them; open disputes, and payments refunded automatically in the last seven days (duplicate payments and payments for a basket that changed after Pay, each with its reason), each with a link to the payment in Stripe's dashboard; and products whose stock is counted and has fallen to their low-stock threshold or below, with a link to record a delivery. The staff home shows the total as a badge beside the page's link, counted with one query a list.

Customer accounts. A staff page looks up a customer by email and shows their account with every booking under that address, for anyone holding `view_bookings`. Staff holding `deactivate_account`, a Manager by default, can deactivate the account there, with a reason, which stops it logging in, signs it out wherever it's logged in, and keeps its bookings. It's logged as `account_deactivated`, pointing at the account through `related_user`. A mistake is undone the same way: reactivating needs a reason too and is logged as `account_reactivated`. Staff accounts aren't handled here: they're managed in the admin.

Testing failures on purpose. The fake payment provider (4.27) can be set to decline, time out, send a webhook twice or late, or never send it. Each failure here has a named test, listed in the testing doc.

Finding a booking quickly. One staff search box, behind `view_bookings`, matches a reference whatever its case or spacing, with or without its `RGL-` prefix, or part of an email address, optionally narrowed to a screening date. A reference never contains 0, O, 1, I or L (4.2), so one typed with them isn't guessed at: the page says in one plain line that references never contain those characters. Each result shows its status, screening, seats, what was paid and whether it's checked in, with the actions available. A booking's own page shows a timeline of its audit entries, payment events, refunds and emails in time order.

## 4.33 Performance

The film page, a screening's seats page and the seat map each aim for 90 or more in every mobile Lighthouse category once warm, with the largest contentful paint at or under 2.5 seconds and layout shift at or under 0.1. Posters have an explicit width and height, load lazily below the fold, and use a small TMDb size cached when the film is added. Static files have hashed names and long cache lifetimes. Listings and film pages are cached for 60 seconds, but seat availability and anything specific to one customer never is. When two people race for a seat, the one who loses is told those seats were just taken and sees the map refreshed (4.8 step 4).

The seat map's layout, the screen's fixed seats plus its layout's seats with their positions and flags, is cached per layout and cleared whenever a seat or layout of that screen is saved or deleted, since a fixed seat belongs to every layout. Who holds or has bought a seat is never cached: it's two queries for the screening, the live seat bookings and the unexpired holds, set against the cached seats. The database constraint decides who wins a race (4.8), so nothing locks the screening, and holding seats makes no network calls inside its transaction. A test fixes the seat map page's query count.

The Stripe webhook handler stays small: it checks the signature, records the `StripeEvent`, calls `confirm_booking` and returns. Looking up the fee and sending email happen after the commit, so nothing slow runs while Stripe waits for an answer.

Reports add up in the database with `Sum` and `Count`, never in Python loops, and each has an `assertNumQueries` test. Indexes cover `Screening.date_time`, the holds for a screening by expiry time, `Booking.paid_at` for the reports by payment date, `OutboundEmail` by status and creation time for the retries, and `Refund.status` for the needs-attention page, as well as the booking lookups in 4.31. Django Debug Toolbar runs in development only, to catch a query inside a loop before it reaches a page.

WhiteNoise serves static files compressed with hashed names, `ConditionalGetMiddleware` answers repeat requests with "not modified", scripts are deferred, and the cached template loader is on in production. Film and listing pages send `Cache-Control: public, max-age=60`. Booking, account and staff pages, and any page with a CSRF token, send `private, no-store`.

## 4.34 Scaling notes

Rate limits (4.29) use Django's database cache, because `render.yaml` runs two workers and the default cache lives inside each one: a limit kept there would count per worker, letting through twice as many attempts. The listing cache and the seat layout cache (4.33) stay in each worker's memory, which means a page might be built once per worker, and a change to a seat clears only the worker that saved it. So both expire after 60 seconds, and the other worker's copy is never more than a minute out of date. Holding a seat always reads the database, so a stale layout can show a seat but never sell one. That's acceptable for a course project on one small instance. A real venue would want a shared cache such as Redis, pooled database connections, an always-on paid instance with more workers, and a proper worker for background jobs instead of a scheduled endpoint.

## 4.35 Choices I didn't make

- Django REST Framework: there's no public API yet, and the logic already lives in services the views call.
- Celery and Redis: an outbox and one scheduled endpoint give retries without running a separate worker.
- A JavaScript framework: pages are rendered on the server, with a few small scripts I wrote by hand.
- Websockets: the service list's conditional refresh every 20 seconds is enough.
- Raw SQL: the ORM covers every query the site needs.

---

[← 3. UX design strategy (the five planes)](ux_design.md) · [README](../README.md) · [5. Core features →](features.md)
