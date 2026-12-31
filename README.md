# Regal Cinema booking platform

A full-stack Django application

## Introduction

Regal Cinema is a fictional boutique cinema, modelled on the Regal in Evesham, and this is the Django booking platform I'm building for it as my Milestone 4 submission. The real Regal is an independent cinema with stalls and circle seating, a bar, a membership scheme and private hire, and those are the things I wanted the software to handle properly.

Many small independent cinemas run on generic ticketing systems that treat every seat and every ticket the same. Food and drink, membership, and private hire get bolted on afterwards, if they're handled at all. I've built them in as core features instead. I also wanted the booking flow itself to be forgiving: a customer can go back and change their mind without starting again, and a seat they let go of is available to someone else straight away.

```text
Django (data model, business logic)
  └─ Server-rendered templates
       └─ CSS design system + a small amount of hand-written JavaScript
```

### Technical approach

- The backend is Django with a PostgreSQL database. The schema follows the venue's real domain (screenings, seats, ticket types, bookings, concessions, membership), and constraints in the database stop the same seat being sold twice.
- The frontend is server-rendered Django templates, plain CSS and a small amount of JavaScript. I haven't used a frontend framework. The reasoning is in the [UX design strategy](docs/ux_design.md#design-principles).
- The visual style is a dark, cinema-inspired theme for [LooseLeaf UI](https://github.com/StockoL/looseleaf-ui), a CUBE CSS design system I built as a separate project, based on _Every Layout_ (Heydon Pickering and Andy Bell) and Alla Kholmatova's _Design Systems_.

### Key features

- Seat selection on an interactive stalls and circle seating plan, with short-lived holds so a seat is never double-booked ([4.8](docs/architecture.md#48-core-flow-seat-selection-and-holds))
- A ticket type for each seat (adult, student, OAP, child), free infant tickets, and ticket classes for discounted showings such as Silver Screen ([4.18](docs/architecture.md#418-ticket-classes-membership-tiers-and-priority-booking))
- Food and drink pre-ordered in the same checkout, paid through Stripe ([4.13](docs/architecture.md#413-business-rule-payment-lifecycle-online))
- Paid Friend membership with priority booking and discounts, plus gift vouchers ([4.10](docs/architecture.md#410-business-rule-discount-and-voucher-order))
- Private hire enquiries, and permission-based staff tools with an audit log and sales dashboard ([4.9](docs/architecture.md#49-staff))

The full list, app by app, is in [Core features](docs/features.md).

## Contents

- [Documentation](#documentation)
- [Data schema](#data-schema)
- [Deployment guide](#deployment)
- [Credits and acknowledgements](#credits)

## <a name="documentation"></a> Documentation

I've kept the design and planning detail in [`docs/`](docs/) so this README stays short. The documents are numbered in reading order, and when I write a cross-reference such as "see 4.10", it points at a numbered section in them.

| # | Document                                                   | What's in it                                                                                                         |
| :- | :--------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------- |
| 1 | [Project purpose and user stories](docs/user_stories.md)   | MoSCoW prioritisation, and 18 customer and staff journeys written as Given/When/Then scenarios                       |
| 2 | [Research](docs/research.md)                               | Everyman and Tivoli, the real Regal in Evesham, and the Dribbble booking concepts I drew on                          |
| 3 | [UX design strategy](docs/ux_design.md)                    | The five planes: strategy, scope, structure, skeleton and surface, including the CUBE CSS approach                   |
| 4 | [System architecture and data model](docs/architecture.md) | The seven Django apps, every model and relationship, and the business rules (holds, payment, refunds, gift vouchers) |
| 5 | [Core features](docs/features.md)                          | Customer-facing and staff-facing features for each app, and the permission model                                     |
| 6 | [Development log](docs/development_log.md)                 | The build phases: what was planned, what was built, and what went wrong                                              |
| 7 | [Testing and quality assurance](docs/testing.md)           | The testing plan, validators, Lighthouse, browser checks and known issues                                            |
| 8 | [Future business ideas](docs/future_ideas.md)              | Loyalty points, newsletters and goodwill discounts, kept out of the initial build on purpose                         |

## <a name="data-schema"></a> Data schema

The data lives in PostgreSQL, in 20 models across six Django apps. This section describes the schema as it's built now. The full design, including the models still to come, is in [section 4 of the architecture](docs/architecture.md), and this section changes as each phase adds to it.

### How the models relate

Each line reads from the "one" side to the "many": one screening has many bookings, and one booking has many sold seats. A circle on the line means the link can be empty.

```mermaid
erDiagram
    Screen ||--o{ SeatingLayout : "is arranged as"
    Screen ||--o{ Seat : "has fixed"
    SeatingLayout |o--o{ Seat : "adds"
    Film ||--o{ Screening : "is shown at"
    Screen ||--o{ Screening : "hosts"
    SeatingLayout ||--o{ Screening : "is used by"
    TicketClass ||--o{ Screening : "prices"
    Screening ||--o{ ScreeningClosedArea : "closes"
    Screening ||--o{ ScreeningPrice : "has"
    TicketType ||--o{ ScreeningPrice : "is priced in"
    Screening ||--o{ SeatHold : "has"
    Seat ||--o{ SeatHold : "is held by"
    TicketType ||--o{ SeatHold : "is chosen for"
    User |o--o{ SeatHold : "holds"
    Booking |o--o{ SeatHold : "keeps"
    User |o--o{ Booking : "makes"
    Screening ||--o{ Booking : "is booked by"
    Booking ||--o{ SeatBooking : "buys"
    Screening ||--o{ SeatBooking : "sells"
    Seat ||--o{ SeatBooking : "is sold as"
    TicketType ||--o{ SeatBooking : "is sold as"
    Booking ||--o{ Cancellation : "may have"
    Booking ||--o{ Refund : "may have"
    Booking |o--o{ OutboundEmail : "sends"
    Booking |o--o{ Voucher : "is replaced by"
    User |o--o{ Voucher : "buys"
    User ||--o{ AuditLogEntry : "acts in"
    Booking |o--o{ AuditLogEntry : "is named in"
    Voucher |o--o{ AuditLogEntry : "is named in"
    User ||--o{ Refund : "issues"
    User |o--o{ Cancellation : "decides"
```

`Booking` also links to `User` as the staff member who made it and the one who checked the party in, and `AuditLogEntry` links to the account acted on. `StripeEvent` and `VenueSettings` stand alone. A `User` belongs to Django's permission groups.

### What the database enforces

These rules are constraints in PostgreSQL, so they hold however the data is written, not only through the site's forms:

- Two screenings that aren't cancelled can't overlap on one screen. Each runs from its start time through the trailers, the film and the turnaround after it (an exclusion constraint on a time range).
- A seat has only one live sale per screening. A released seat keeps its row, with `released_at` set, so it can be sold again.
- A seat has only one hold per screening.
- A screening has one price for each ticket type.
- A screen has at most one default layout, and a seat's area, row and number are unique within its screen and layout.
- An area can be closed once for each screening.
- A booking gets at most one confirmation, one reminder and one cancellation email.
- A voucher's balance never goes above what it started with.
- References, voucher codes, film slugs, email addresses and Stripe event and session ids are unique.

Money is always a whole number of pence, never a decimal. Prices include VAT, and each sold seat keeps the price and VAT rate it was bought at, so a past booking is never worked out again from today's prices.

What happens to a row when the row it links to is deleted follows [4.21](docs/architecture.md#421-data-integrity-and-deletion-policy). `PROTECT` stops the delete, for anything with financial or historical value, such as a booking's screening. `SET_NULL` empties the link, so a booking survives its customer deleting their account. `CASCADE` deletes the child as well, only where it means nothing on its own, such as a seat hold.

### Every model and field

Each table lists the model's fields as built, apart from the id every model has. "Link to" names the model it points at and what happens on delete.

<details>
<summary><code>accounts</code>: User</summary>

#### User

A customer or member of staff. Logs in with an email address instead of a username.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `password` | Text | Stored hashed, never as typed |
| `last_login` | Date and time (optional) | |
| `is_superuser` | True or false | Has every permission without being given them |
| `first_name` | Text | Left empty: the site collects an email and nothing else |
| `last_name` | Text | Left empty, as above |
| `is_staff` | True or false | Can log in to the staff area |
| `is_active` | True or false | False once an account is deactivated, so it can't log in |
| `date_joined` | Date and time | |
| `email` | Email (unique) | What people log in with. Stored in lower case, so it's unique in any case |
| `email_verified_at` | Date and time (optional) | When the address was confirmed. Empty until then |
| `groups` | Links to Group | Permission groups. A venue starts with Front of House and Manager |
| `user_permissions` | Links to Permission | Permissions given to this person directly |

</details>

<details>
<summary><code>screenings</code>: Film, Screen, SeatingLayout, Seat, TicketClass, TicketType, Screening, ScreeningClosedArea, ScreeningPrice</summary>

#### Film

A film in the programme, filled from TMDb or by hand.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `tmdb_id` | Whole number (optional, unique) | The film's id at TMDb. Empty for a film entered by hand |
| `title` | Text | |
| `slug` | Text (unique) | Used in the film page's address |
| `synopsis` | Long text | |
| `poster_path` | Text | TMDb's path to the poster. The house picture is shown when it's empty |
| `trailer_key` | Text | The YouTube video for the trailer link |
| `age_rating` | Text | BBFC rating: U, PG, 12A, 12, 15 or 18. Decides which ticket types and infants a screening allows |
| `age_rating_source` | Text (optional) | Where the rating comes from: checked against the BBFC, from TMDb only, or not classified by the BBFC. Empty when nobody knows |
| `content_advice` | Text | The BBFC's short advice, shown beside the rating |
| `duration_minutes` | Whole number | |
| `is_active` | True or false | False once a film is retired, which hides its screenings |
| `tmdb_fetched_at` | Date and time (optional) | When TMDb was asked for the content the film still holds. Staff refresh or remove that content within six months |
| `tmdb_fields` | List of text (optional) | Which of the title, synopsis, runtime, poster and trailer hold TMDb's content. Empty for none, and missing when nobody knows |

#### Screen

An auditorium.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `name` | Text (unique) | |
| `is_active` | True or false | |

#### SeatingLayout

One way of arranging a screen, such as rows or cabaret tables.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `screen` | Link to Screen, CASCADE | |
| `name` | Text | Unique within its screen, such as Standard or Cabaret |
| `is_default` | True or false | At most one per screen, enforced by the database |

#### Seat

One seat or wheelchair space. Fixed seats belong to the screen, the rest to a layout.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `screen` | Link to Screen, CASCADE | |
| `layout` | Link to SeatingLayout, CASCADE (optional) | Empty for a fixed seat, which every layout of the screen has |
| `row_label` | Text | |
| `number` | Whole number | |
| `table_number` | Whole number (optional) | For seats at a table, in layouts that have them |
| `area` | Text | stalls or circle |
| `row_index` | Whole number | Its row on the seat map's grid |
| `column_index` | Whole number | Its column on the seat map's grid |
| `is_wheelchair_space` | True or false | Only in the stalls |
| `is_companion_seat` | True or false | Beside a wheelchair space |
| `is_active` | True or false | False while it's out of use |
| `label_override` | Text | Replaces the label built from area, row and number |

#### TicketClass

A kind of showing with its own starting prices.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `name` | Text (unique) | Such as Standard, or a discounted showing |
| `description` | Long text | |
| `default_price_pence` | Pence (optional) | Copied into a new screening's prices, which staff can then change |
| `is_active` | True or false | |

#### TicketType

Adult, Child and so on, with the rules about who can book it.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `name` | Text (unique) | Adult, Child, Student, OAP, Companion and so on |
| `description` | Text | Shown beside the price, such as an age range |
| `requires_adult` | True or false | Can only be booked with a ticket that doesn't need an adult |
| `requires_proof` | True or false | Shows a reminder to bring proof. Never stops a booking |
| `is_companion` | True or false | Free, for someone with a disabled guest. Needs a full ticket for each companion |
| `max_age` | Whole number (optional) | Upper age limit, if it has one |
| `vat_rate_percent` | Whole number | Copied onto each sale |
| `is_active` | True or false | |

#### Screening

One showing of a film, on one screen, in one layout.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `film` | Link to Film, PROTECT | |
| `screen` | Link to Screen, PROTECT | |
| `layout` | Link to SeatingLayout, PROTECT | Must belong to the same screen |
| `ticket_class` | Link to TicketClass, PROTECT | Decides the starting prices |
| `date_time` | Date and time | When it starts, stored in UTC and shown in UK time |
| `ends_at` | Date and time | Worked out on save: trailers, the film and the turnaround time from the venue settings |
| `cancelled_at` | Date and time (optional) | Empty unless the screening is cancelled |
| `public_onsale_at` | Date and time (optional) | When public sales open. For priority booking, which isn't built yet |
| `is_private` | True or false | A private hire, never listed or bookable online |
| `has_captions` | True or false | |
| `has_audio_description` | True or false | |

#### ScreeningClosedArea

Part of a screen closed for one screening, such as the circle on a quiet night.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `screening` | Link to Screening, CASCADE | |
| `area` | Text | stalls or circle, closed for this screening only |

#### ScreeningPrice

The price of one ticket type at one screening.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `screening` | Link to Screening, CASCADE | |
| `ticket_type` | Link to TicketType, PROTECT | |
| `price_pence` | Pence | Including VAT |

</details>

<details>
<summary><code>bookings</code>: SeatHold, Booking, SeatBooking, Cancellation, Refund, StripeEvent, OutboundEmail</summary>

#### SeatHold

A seat kept for a customer while they book. It lasts a few minutes, and is never a sale.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `screening` | Link to Screening, CASCADE | |
| `seat` | Link to Seat, CASCADE | |
| `ticket_type` | Link to TicketType, CASCADE | Chosen on the tickets page |
| `session_key` | Text | The browser session that holds it |
| `user` | Link to User, CASCADE (optional) | Set once the customer is logged in |
| `booking` | Link to Booking, CASCADE (optional) | The pending booking it belongs to |
| `expires_at` | Date and time | After this it's ignored, and the scheduled job deletes it |

#### Booking

One customer's booking for one screening, from choosing seats to paying and beyond.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `user` | Link to User, SET_NULL (optional) | The customer. Emptied if they delete their account, so the sale stays in the figures |
| `screening` | Link to Screening, PROTECT | |
| `reference` | Text (unique) | Such as RGL-7KQ4M. Leaves out 0, O, 1, I and L |
| `status` | Text | pending, paid, cancellation_requested, cancelled or refunded |
| `channel` | Text | online, or in_venue for bookings at the box office (not built yet) |
| `payment_method` | Text | card_online or card_in_person |
| `stripe_checkout_session_id` | Text (optional, unique) | The current Stripe Checkout Session |
| `checkout_started_at` | Date and time (optional) | When the customer pressed Pay |
| `stripe_payment_intent_id` | Text (optional) | Stripe's payment, used for refunds |
| `amount_charged_pence` | Pence (optional) | What the customer paid |
| `stripe_fee_pence` | Pence (optional) | Stripe's fee |
| `stripe_net_pence` | Pence (optional) | What the venue receives after the fee |
| `disputed_at` | Date and time (optional) | When the customer's bank disputed the payment |
| `dispute_closed_at` | Date and time (optional) | |
| `created_by` | Link to User, SET_NULL (optional) | The staff member, for a booking made at the venue |
| `checked_in_at` | Date and time (optional) | |
| `checked_in_by` | Link to User, SET_NULL (optional) | |
| `infant_count` | Whole number | Under 2s on a lap, who have no seat |
| `seat_count` | Whole number | How many seats it should have, so confirming notices if a hold was lost |
| `paid_at` | Date and time (optional) | |
| `created_at` | Date and time | |

#### SeatBooking

One sold seat, with its price and VAT rate as they were when it was bought.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `booking` | Link to Booking, PROTECT | |
| `screening` | Link to Screening, PROTECT | Copied from the booking, so the database can enforce one live sale per seat |
| `seat` | Link to Seat, PROTECT | |
| `ticket_type` | Link to TicketType, PROTECT | |
| `price_pence` | Pence | The price when it was bought, never worked out again |
| `vat_rate_percent` | Whole number | The VAT rate when it was bought |
| `released_at` | Date and time (optional) | Set when the seat goes back on sale. The row is kept |

#### Cancellation

A request to cancel a booking, and what was decided.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `booking` | Link to Booking, PROTECT | |
| `kind` | Text | customer_request or screening_cancelled |
| `reason` | Long text | The customer's own words, optional |
| `requested_at` | Date and time | |
| `status` | Text | requested, approved or declined |
| `outcome` | Text | voucher or refund |
| `decided_by` | Link to User, SET_NULL (optional) | |
| `decided_at` | Date and time (optional) | |
| `decision_note` | Long text | Sent to the customer |
| `fee_pence` | Pence | The venue's fee at the time, kept with the decision |

#### Refund

Money sent back through Stripe, one row per refund.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `booking` | Link to Booking, PROTECT | |
| `amount_pence` | Pence | |
| `reason` | Text | |
| `stripe_payment_intent_id` | Text | The payment being refunded, which may be a second payment |
| `stripe_refund_id` | Text (optional) | Set once Stripe accepts it |
| `status` | Text | pending, succeeded or failed |
| `error` | Long text | Stripe's reason, when it fails |
| `created_by` | Link to User, PROTECT | Staff, or the system user for automatic refunds |
| `created_at` | Date and time | |

#### StripeEvent

The id of each Stripe webhook event already handled.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `event_id` | Text (unique) | Each event Stripe sends is handled once |
| `event_type` | Text | |
| `processed_at` | Date and time | |

#### OutboundEmail

An email waiting to be sent, or sent. Emails about bookings go out after the change that caused them is saved.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `kind` | Text | confirmation, cancellation, refund_issued and so on |
| `booking` | Link to Booking, SET_NULL (optional) | Empty for an email that isn't about a booking |
| `recipient` | Email | |
| `subject` | Text | |
| `text_body` | Long text | |
| `html_body` | Long text | |
| `status` | Text | queued, sent or failed |
| `attempts` | Whole number | It gives up after five |
| `last_error` | Long text | |
| `created_at` | Date and time | |
| `sent_at` | Date and time (optional) | |

</details>

<details>
<summary><code>membership</code>: Voucher</summary>

#### Voucher

Credit to spend on a later booking, issued when a booking or screening is cancelled.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `code` | Text (unique) | What the customer types in |
| `initial_value_pence` | Pence | |
| `remaining_value_pence` | Pence | Never more than its starting value, enforced by the database |
| `expires_at` | Date and time | A year after it's issued |
| `source` | Text | purchased, screening_cancelled or booking_cancelled |
| `purchased_by` | Link to User, SET_NULL (optional) | For a gift voucher (not built yet) |
| `stripe_checkout_session_id` | Text (optional, unique) | For a bought voucher |
| `stripe_payment_intent_id` | Text (optional) | For a bought voucher |
| `source_booking` | Link to Booking, SET_NULL (optional) | The cancelled booking it replaced |
| `is_active` | True or false | False once it has been switched off |
| `created_at` | Date and time | |

</details>

<details>
<summary><code>staff</code>: AuditLogEntry</summary>

#### AuditLogEntry

A record of a sensitive staff action: who, what, why and when.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `actor` | Link to User, PROTECT | Who did it |
| `action_type` | Text | refund, booking_cancelled, checked_in, setting_changed and so on |
| `related_booking` | Link to Booking, PROTECT (optional) | |
| `related_voucher` | Link to Voucher, PROTECT (optional) | |
| `related_user` | Link to User, SET_NULL (optional) | The account acted on, such as one deactivated |
| `reason` | Long text | Required |
| `created_at` | Date and time | |

</details>

<details>
<summary><code>venue</code>: VenueSettings</summary>

#### VenueSettings

The venue's own policies and details. There's only ever one row, read through `get_settings()`.

| Field | Type | Notes |
| ----- | ---- | ----- |
| `cancellation_cutoff_hours` | Whole number | How close to the start a customer can still ask to cancel online |
| `cancellation_fee_pence` | Pence | Taken off the voucher when a cancellation is approved |
| `seat_hold_minutes` | Whole number | How long seats are held while choosing tickets |
| `online_sales_close_minutes` | Whole number | How long before the start online sales stop |
| `trailer_minutes` | Whole number | Adverts and trailers before the film |
| `turnaround_minutes` | Whole number | Clearing the screen before the next one |
| `gift_voucher_min_pounds` | Whole number | For gift vouchers (not built yet) |
| `gift_voucher_max_pounds` | Whole number | As above |
| `withdrawal_days` | Whole number | How many days after buying a membership or gift voucher it can be refunded unused (not built yet) |
| `food_order_cutoff_minutes` | Whole number | For food and drink (not built yet) |
| `bar_collection_minutes_before` | Whole number | As above |
| `table_service_default` | True or false | As above |
| `max_tickets_per_booking` | Whole number | |
| `online_sales_paused` | True or false | Set from the staff page for pausing sales, with a reason |
| `phone` | Text | The box office number shown across the site |
| `address` | Long text | Shown in the footer once it's set |
| `opening_hours` | Long text | As above |

</details>

### Still to come

These are designed in [section 4](docs/architecture.md) and arrive with their phase: `Profile`, `MembershipTier` and `MembershipPurchase` for membership; `Product`, `OrderItem` and `StockMovement` for food and drink; `PromoCode`; `EnquiryRequest` for private hire; and `TillReconciliation` for card payments at the box office. `Booking` will gain its discount, promo code, voucher, membership and food fields, `Screening` a switch for seat delivery, and `TicketClass` a flag for the discounted row on What's on.

## <a name="deployment"></a> Deployment guide

The live site is at [regal-cinema.onrender.com](https://regal-cinema.onrender.com).

The project needs a host that can run a Python and Django application with a PostgreSQL database. A static host such as GitHub Pages isn't enough, since the app relies on server-side logic, a live database and Stripe. The web service runs on Render's free plan, and the database is on Neon's free plan, because Render's free databases expire after 30 days. Both are in Frankfurt. The reasons are in the [development log](docs/development_log.md#24-october-2026-production-database-on-neon).

The service is defined in [`render.yaml`](render.yaml). On each deploy Render runs [`build.sh`](build.sh), which installs the requirements, collects static files and applies migrations, then starts gunicorn. WhiteNoise serves the static files from the same process.

To deploy your own copy:

1. Create a project on [Neon](https://neon.tech) with PostgreSQL 17 in AWS Europe Central (Frankfurt). Under Connect, turn connection pooling off and copy the connection string. Django needs the direct connection, not the pooled one.
2. Fork or clone this repository to your own GitHub account.
3. In Render, choose New, then Blueprint, and connect the repository on the `main` branch. Render reads `render.yaml`.
4. When Render asks for `DATABASE_URL`, paste the Neon connection string. It also asks for `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`: the project's own Gmail address and a Gmail app password for it, never a personal account or the account's normal password. The reasons are in the [development log](docs/development_log.md#9-november-2026-sending-email). Render generates `SECRET_KEY` itself, and `render.yaml` sets `DEBUG` to `False`.
5. Apply the blueprint and wait for the first build. The build log shows the migrations running against Neon.
6. Open `/health/` on the new site. It should return `ok`.
7. Create an admin account and load the demo data. The free plan has no shell on Render, so run these from your own machine with `DATABASE_URL` set to the Neon string for that terminal session only. Real environment variables take priority over `.env`. A migration never loads demo data, so the live site has no membership tiers until `seed_tiers` has been run once.

   ```powershell
   $env:DATABASE_URL = "your-neon-connection-string"
   .venv\Scripts\python manage.py createsuperuser
   .venv\Scripts\python manage.py seed_seats
   .venv\Scripts\python manage.py seed_tiers
   Remove-Item Env:DATABASE_URL
   ```

8. On [cron-job.org](https://cron-job.org), create a job that requests `/health/` every 10 minutes. Render's free service sleeps after 15 minutes without traffic, and `/health/` makes no database query, so the ping doesn't use Neon's compute allowance.

Every push to `main` deploys automatically. Four secrets aren't in `render.yaml`, so a new copy needs them added by hand in Render's environment settings: `STRIPE_SECRET_KEY`, a Stripe test-mode key; `STRIPE_WEBHOOK_SECRET`, from a webhook in the Stripe dashboard pointing at `/payments/webhook/`; `SCHEDULED_TASK_TOKEN`, a long random string that a cron-job.org job sends to `/tasks/run/` every hour; and `TMDB_API_TOKEN`, the API read access token from the API section of a TMDb account's settings. Without it, the Films page says the film database isn't set up and films can still be added by hand. None of them are committed.

### Settings for each branch

There's one settings file, [`regal/settings.py`](regal/settings.py), and environment variables decide how it behaves. Each place the code runs sets them differently. I work on a branch named for the task, and every branch I push is checked by GitHub Actions with settings of its own. Only `main` deploys, so nothing reaches Render without passing those checks first.

| Setting | My machine, any branch | GitHub Actions, every branch pushed | Render, `main` only |
| ------- | ---------------------- | ----------------------------------- | ------------------- |
| Where the values come from | `.env`, never committed | [`.github/workflows/checks.yml`](.github/workflows/checks.yml) | `render.yaml` and Render's environment settings |
| `DEBUG` | `True` | `True` for the tests, `False` for the last step | `False` |
| Database | Local PostgreSQL 17 | A throwaway PostgreSQL 17, made for each run | Neon, PostgreSQL 17, in Frankfurt |
| `SECRET_KEY` | My own, in `.env` | A key used only in CI, which protects nothing | Generated by Render |
| Static files | Plain names, served by `runserver` | Plain names for the tests, then collected with hashed names | Collected with hashed names, served by WhiteNoise |
| Email | Printed to the terminal unless a Gmail app password is set | Printed, as no password is set | Sent through the project's Gmail account |
| Payments | Stripe test mode, with `stripe listen` for webhooks. The tests use the fake provider | The fake provider, with no Stripe keys at all | Stripe test mode, with the dashboard's webhook |
| Secure cookies and HSTS | Off | Checked by `check --deploy` in the last step | On |
| Scheduled task token | Empty unless I'm testing the scheduled work | Empty | Set in Render, and sent by cron-job.org |

### Local deployment

The project runs on PostgreSQL locally as well as in production, never SQLite. The reasons are in the [development log](docs/development_log.md#24-october-2026-local-postgresql). On Windows:

1. Install PostgreSQL 17 with `winget install PostgreSQL.PostgreSQL.17`. The installer asks you to set a password for the `postgres` superuser.
2. Create a role and a database for the project. `psql` is in `C:\Program Files\PostgreSQL\17\bin` if it isn't on your PATH.

   ```text
   psql -U postgres -c "CREATE ROLE regal WITH LOGIN PASSWORD 'choose-a-password' CREATEDB;"
   psql -U postgres -c "CREATE DATABASE regal_cinema OWNER regal;"
   ```

   The role needs `CREATEDB` so Django's test runner can create and drop its own test database.
3. Clone the repository and create a virtual environment.

   ```text
   git clone https://github.com/StockoL/regal-cinema.git
   cd regal-cinema
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Copy `.env.example` to `.env` in the project root and fill it in, with your own `SECRET_KEY` and the password from step 2 in `DATABASE_URL`. `EMAIL_HOST_PASSWORD` can stay empty: the site then prints each email to the terminal instead of sending it. This file is never committed.

   ```text
   DATABASE_URL=postgres://regal:choose-a-password@localhost:5432/regal_cinema
   ```

5. Create the tables, load the demo seat plan for Screen 1 and the two demo membership tiers, and make an account for the admin.

   ```text
   python manage.py migrate
   python manage.py seed_seats
   python manage.py seed_tiers
   python manage.py createsuperuser
   ```

   `seed_seats` is demo data for this fictional venue, so it's run by hand and is safe to run again: it does nothing if the screen already has seats. To load a changed plan, run `python manage.py seed_seats --replace`. That's refused once Screen 1 has any screenings, and from then on the plan is edited in the admin. The reasons are in the [development log](docs/development_log.md#4-november-2026-demo-data-and-reference-data). `seed_tiers` adds Friend and Premium Friend the same way, and leaves a tier that already exists alone, so a fee changed in the admin is never undone.
6. Start the server with `python manage.py runserver` and open http://127.0.0.1:8000/. The admin is at http://127.0.0.1:8000/admin/.
7. Run the tests and the checks recorded in the [testing doc](docs/testing.md). The style and vulnerability checks need the development requirements, which Render never installs. The tests use a fake payment provider, so they never call Stripe, whatever `.env` holds.

   ```text
   pip install -r requirements-dev.txt
   python manage.py test
   flake8
   pip-audit -r requirements.txt
   ```

   The same checks run on GitHub for every branch I push, as described in [Settings for each branch](#settings-for-each-branch).

On macOS or Linux, install PostgreSQL 17 with your package manager (Homebrew, apt), run the same two `psql` commands, and activate the virtual environment with `source .venv/bin/activate`.

### Quick local spin-up alternatives

To be completed.

## <a name="credits"></a> Credits and acknowledgements

### Technologies used

- Python 3.14 and Django 6.1
- PostgreSQL 17, locally and on Neon in production
- psycopg 3, which connects Django to PostgreSQL
- dj-database-url and python-dotenv, which read the database URL and other settings from the environment
- gunicorn, which runs the app on Render, and WhiteNoise, which serves its static files
- Render for hosting, and cron-job.org to keep the free web service awake
- LooseLeaf UI, through its Django package `django-looseleaf`, for the design system: CUBE CSS layers, _Every Layout_ compositions, Utopia fluid scales and accessible form rendering
- Stripe in test mode for payments, through Stripe Checkout and Stripe's Python library, `stripe`
- openpyxl, which writes the reports' Excel download
- The Movie Database (TMDb) API for film details, called through `requests` when staff add or refresh a film
- flake8 for the Python style check and pip-audit for known vulnerabilities, in development only
- Planned: the View Transitions API between pages

Exact versions are pinned in [`requirements.txt`](requirements.txt).

This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB. The TMDB logo in the footer is TMDB's own file, unchanged, from their logos and attribution page.

### Design references

- Andy Bell, CUBE CSS
- Heydon Pickering and Andy Bell, _Every Layout_
- Alla Kholmatova, _Design Systems_
- Jesse James Garrett, _The Elements of User Experience_
- The three Dribbble concepts linked in [Research](docs/research.md#modern-cinema-booking-interfaces-dribbble)

### Visual design

The visual design is my own direction: I set the brief, chose the colours and fonts, decided what to change in each version and approved the result. ChatGPT produced the mock-ups and drew the artwork from my ideas, including the logo, the icons, the corners on the film cards, the picture for a film with no poster and the two membership cards. [How the look was designed](docs/design_process.md) goes through each decision. This note covers the visual design only.

### Code from other sources

- [LooseLeaf UI](https://github.com/StockoL/looseleaf-ui) is my own design system, a separate MIT-licensed project installed from PyPI as `django-looseleaf`. Its stylesheet, scripts and templates aren't copied into this repository. The Regal theme in [`static/theme/`](static/theme/) is compiled from [`design-tokens.json`](static/theme/design-tokens.json) with LooseLeaf's command-line tool.
- LooseLeaf's fluid type and space scales are generated with [Utopia](https://utopia.fyi), by James Gilyead and Trys Mudford. The Regal theme sets body text from 18px to 20px.
- The fonts are [Jost](https://github.com/indestructible-type/Jost), by the Jost Project Authors, and [Josefin Sans](https://github.com/ThomasJockin/JosefinSansFont-master), by the Josefin Sans Project Authors. Both are under the SIL Open Font License 1.1, and each licence sits beside its font in [`static/fonts/`](static/fonts/). Jost is cut down to Latin letters, and Josefin Sans is unaltered apart from compression.

### Repository layout

To be completed once the structure settles.
