# 7. Testing and quality assurance

This covers the automated tests, the checks I ran on the code, the manual tests, and the bugs found along the way. Each check says what I used, what it found and whether that's resolved. The project is still being built, so where a check hasn't been run yet it says so instead of giving a result, and its row fills in when it's run.

The automated tests and the checks in [section 1](#1-checks-run-findings-and-how-each-was-resolved) were last run on 20 December 2026 at `60ef7fe`, with the new look in place, on a local copy of the site with the demo seat plan from `seed_seats`. The checks on whole pages used production-style static files and made-up bookings. The manual results so far come from checking each feature in a browser as I built it, recorded with screenshots in the [development log](development_log.md), and each row links to its entry. A full manual run of every row, in Google Chrome on Windows and on real devices, is planned for the testing pass in Phase 7.

I'm building test-first. For each journey step I write a test from its Given/When/Then scenario, watch it fail, then write the smallest code that makes it pass. The test and the code go into the same commit, so the history shows each behaviour arriving with its test. Where it's useful as evidence, a failing test is committed on its own first on the feature branch.

## Contents

- [1. Checks run, findings and how each was resolved](#1-checks-run-findings-and-how-each-was-resolved)
- [2. HTML and CSS validation](#2-html-and-css-validation)
  - [Accessibility checks](#accessibility-checks)
- [3. Lighthouse scores](#3-lighthouse-scores)
- [4. Automated tests](#4-automated-tests)
  - [Query counts](#query-counts)
  - [Failure modes](#failure-modes)
  - [Load testing](#load-testing)
- [5. Manual tests](#5-manual-tests)
  - [Journeys as checks](#journeys-as-checks)
  - [5.1 Accounts](#51-accounts)
  - [5.2 Browsing](#52-browsing)
  - [5.3 Choosing and holding seats](#53-choosing-and-holding-seats)
  - [5.4 Paying](#54-paying)
  - [5.5 Staff and the admin](#55-staff-and-the-admin)
  - [5.6 Edge cases still to run](#56-edge-cases-still-to-run)
- [6. Responsiveness, usability and the keyboard](#6-responsiveness-usability-and-the-keyboard)
  - [Widths and browsers](#widths-and-browsers)
  - [Real devices](#real-devices)
- [7. Bugs found and fixed](#7-bugs-found-and-fixed)
  - [The overlap bug in full](#the-overlap-bug-in-full)
  - [Known issues](#known-issues)
- [8. Deployment check](#8-deployment-check)

## 1. Checks run, findings and how each was resolved

| Check | What I used | What it found on 20 December | Resolved? |
| ----- | ----------- | ---------------------------- | --------- |
| Automated tests | `python manage.py test` (Django's test runner, with the fake payment provider swapped in by `regal.test_runner`) | 859 tests, all passing, at `c908711` ([section 4](#4-automated-tests)) | Nothing to resolve |
| Deployment settings | `python manage.py check --deploy` with `DEBUG` off and Render's host name | Two warnings: HSTS isn't set for every subdomain, and the site isn't on the browsers' HSTS preload list. One check is silenced on purpose, `security.W008`, Django's own HTTPS redirect, because Render redirects plain HTTP to HTTPS itself ([dev log, 25 October](development_log.md#25-october-2026-first-deploy)) | Both warnings left as they are on purpose: the site is on `onrender.com`, which Render shares between all its customers, so its subdomains aren't mine to make promises about ([dev log, 9 November](development_log.md#9-november-2026-deploying-the-accounts-and-a-500)). The error reported at the first deploy, the console email backend, went with the email setup on 9 November |
| Migrations | `python manage.py makemigrations --check --dry-run` | No changes detected | Nothing to resolve |
| Checks on every branch | GitHub Actions, with [`.github/workflows/checks.yml`](../.github/workflows/checks.yml): flake8, the migration check, the tests and pip-audit on a throwaway PostgreSQL 17, then `check --deploy` and `collectstatic` with production settings ([settings for each branch](../README.md#settings-for-each-branch)) | The first run, on `main` at `32e4dc3`, failed at `check --deploy`: with no email password the settings fell back to printing emails, which Django 6.1 refuses in production (`mail.E001`). The same check had passed on my machine, where `.env` supplied the real email settings | Fixed in `652965f`, which gives that step placeholder email settings that send nothing. The next run, at `ba53ed6`, passed every step |
| Leftover debugging | `git grep` for `print(`, `breakpoint(`, `pdb`, `TODO` and `FIXME` in the Python, JavaScript and templates, outside migrations | None | Nothing to resolve |
| Files that shouldn't be tracked | `git ls-files`, searched for `.env`, database files, keys, a virtual environment and uploaded media; `git grep` for Stripe secret keys and webhook secrets | None tracked, and no keys in the code | Nothing to resolve |
| Python style | flake8 7.4.1 with the settings in `.flake8` (PEP 8's 79-character lines, with the virtual environment, migrations and collected static files left out), from `requirements-dev.txt` | No findings. The first run, on 19 November, found six lines over 79 characters, four of them Django's generated password validator paths, and a variable named `l` | Fixed in `4bb9454`, with the suite still passing |
| HTML validation | The W3C's Nu HTML Checker, 26.12.17, run on my own machine over 30 pages ([section 2](#2-html-and-css-validation)) | One error: "Request a cancellation" went from its main heading to a third-level one. Also a warning that `role="list"` isn't needed on a list | The heading fixed in `76c6af6`, and a second run found no errors. The warning left on purpose, as section 2 explains |
| CSS validation | The same checker's CSS mode, over every file in `static/css/` ([section 2](#2-html-and-css-validation)) | Four errors, all for `@container`, which the checker doesn't know yet | Left as they are: every browser the site supports has it |
| JavaScript | ESLint 10.17.0 with its recommended rules, over `static/js/` | No findings | Nothing to resolve |
| Dependencies | pip-audit 2.10.0, from `requirements-dev.txt`, over `requirements.txt` and `requirements-dev.txt` (4.29) | 11 known vulnerabilities in Django 6.1.2, published since the last audit on 24 November, which was clean | Fixed in `71e547e` by updating to Django 6.1.4, which brings the audit back to none, with the suite still passing. Still none at `60ef7fe` |
| Accessibility, automated | axe-core 4.14.1 with its WCAG 2.2 AA and best-practice rules, over 29 pages at 390 and 1280 pixels, in Chromium, Firefox and WebKit ([section 2](#accessibility-checks)) | The same skipped heading, and a "Not Found" page with no landmarks, because it was Django's own bare one | Fixed in `76c6af6` and `6d0f4ba`, and a second run found nothing |
| Lighthouse | Lighthouse 13.9.1, mobile, on What's on, a film page, the seat map and checkout ([section 3](#3-lighthouse-scores)) | Performance 97 to 99 and 100 for accessibility and best practices, but 91 for SEO, because no page had a description | Fixed in `a4b86f7`, which brought SEO to 100 |
| Widths and browsers | 29 pages at 320, 375, 768, 1024 and 1280 pixels in Chromium 149, Firefox 151 and WebKit 26.5 ([section 6](#6-responsiveness-usability-and-the-keyboard)) | No page scrolls sideways at any width in any of the three. Earlier runs had found the seat map 992 pixels wide on a phone, and two staff pages scrolling sideways ([section 7](#7-bugs-found-and-fixed)) | All fixed, on 9 November and 20 December. Real devices are still to come |

[↑ Back to contents](#contents)

## 2. HTML and CSS validation

Run on 20 December at `60ef7fe`, with the checker on my own machine, so pages behind a login could be checked as well.

The 30 pages are What's on with and without films, a film page, the seat map, tickets, checkout and a confirmed booking, the account pages with a form in error and two broken email links, My bookings, requesting a cancellation, deleting the account, the privacy page, both error pages, and every staff page. None has an error.

- The checker says `role="list"` isn't needed on a list. It stays, because Safari stops announcing a list as one once its bullets are hidden, and the role brings that back.
- The CSS errors are all the checker not knowing `@container`, in `masthead.css` and `staff-brand.css`. Container queries came in Chrome 105, Safari 16 and Firefox 110, and LooseLeaf UI already needs newer versions than those.

LooseLeaf UI's stylesheet is my separate library, checked in its own project, so the CSS results cover Regal's own files in `static/css/`.

### Accessibility checks

The same pages, except the server error page, went through axe in each browser at a phone and a desktop width, and it found nothing wrong. It can't judge the contrast of text over a gradient or partly covered by something else. For the gold buttons, tests check the text against every colour in the gradient. The server error page was checked in Chromium when it was built, also with nothing found. An automated check can't say whether a page makes sense to someone using a screen reader, so that stays in the manual tests.

[↑ Back to contents](#contents)

## 3. Lighthouse scores

Run on 20 December at `60ef7fe`, on mobile settings, with the site on my own machine. Each page was run three times, and these are the middle results. It covers the pages with the most on them, where a poor score is most likely. The budget is 90 or more in every category, largest contentful paint at or under 2.5 seconds and layout shift at or under 0.1 (4.33).

| Page | Performance | Accessibility | Best practices | SEO | Largest contentful paint | Layout shift |
| ---- | ----------- | ------------- | -------------- | --- | ------------------------ | ------------ |
| What's on | 99 | 100 | 100 | 100 | 1.7 s | 0 |
| A film page | 99 | 100 | 100 | 100 | 1.9 s | 0.03 |
| A screening's seat map | 97 | 100 | 100 | 100 | 2.1 s | 0.03 |
| Checkout | 99 | 100 | 100 | 100 | 1.7 s | 0.02 |

All four are inside the budget. Two things these numbers don't show:

- The live site will be slower, above all on a first visit after a quiet spell, when Render and Neon both have to wake up. I'll run it there once the new look is deployed.
- The tickets page has no score, because Lighthouse was sent back to the seat map instead of reaching it, so I left those runs out. It's covered by the HTML and accessibility checks.

[↑ Back to contents](#contents)

## 4. Automated tests

The suite has 859 tests, run on 20 December 2026 at `c908711`; all passed. The test runner swaps in the fake payment provider whatever the environment says, so the suite never calls Stripe, and a test checks that it does. The two concurrency tests open two real database connections, which is one reason the project runs on PostgreSQL even on my own machine ([dev log, 9 November](development_log.md#9-november-2026-the-double-booking-spike)).

| File | Tests | What it covers |
| ---- | ----- | -------------- |
| `accounts/tests/test_admin.py` | 3 | The user list, editing a user and adding one by email in the admin |
| `accounts/tests/test_customer_page.py` | 15 | Looking a customer up by email with every booking, staff accounts left to the admin, and deactivating or reactivating from the page with a reason and the right permission |
| `accounts/tests/test_deactivation.py` | 8 | A deactivated account can't log in and is signed out, keeps its bookings, and can be reactivated, with each change logged once and a reason needed |
| `accounts/tests/test_delete_account.py` | 8 | A customer deleting their account: the password needed, what goes and what stays, and a staff account refused |
| `accounts/tests/test_models.py` | 15 | The email-login user: no username, addresses stored in lower case and unique in any case, superusers, verification, and the inactive system user nobody can log in as |
| `accounts/tests/test_my_data.py` | 7 | The data download: a JSON file of the account, bookings, cancellations, refunds and emails, with nothing about anyone else |
| `accounts/tests/test_views.py` | 49 | Registering, the duplicate and password checks, returning to a booking after registering and never to another site, logging in and out, the menu for visitors and customers, password reset, the verification email and its reminder, and the limits on repeated attempts |
| `bookings/tests/test_admin.py` | 2 | The bookings list, and no action that marks a booking paid without a payment |
| `bookings/tests/test_attention.py` | 35 | The needs-attention page: which payments, emails, refunds, disputes, second payments and payments for a changed basket are listed and for how long, sending an email again, trying a refund again, the permissions for each, and the count on the staff home |
| `bookings/tests/test_basket.py` | 14 | The booking rules: a seat needed, the venue's limit on tickets, children and infants with a ticket that doesn't need an adult, no cap on infants, no infants on a 15 film, companions with a full-price ticket and never outnumbering them, and the reason code each refusal carries |
| `bookings/tests/test_bookings.py` | 15 | A new booking, its phone-readable reference without 0, O, 1, I or L, one Checkout Session per booking, the deletion policy, a pending booking's holds, the Stripe fee, the check-in fields and when a dispute is open |
| `bookings/tests/test_cancel_screening.py` | 36 | Cancelling a screening: every booking cancelled in its own transaction with its seats released, held seats let go, a waiting request closed, running it again, one booking failing without stopping the rest, a reason needed, a screening that has started refused, the email with its link to choose, a box office booking sent to the terminal, the customer's refund or voucher chosen once and confirmed by email, a voucher's share put back, the refund made after seven days unchosen, once, by the scheduled command, and the choice page |
| `bookings/tests/test_cancel_screening_pages.py` | 17 | The staff pages: cancelling from the guest list with a reason, who may do it, what will happen said first, a screening that has started, and the summary afterwards of what became of each booking, waiting, refunded, given a voucher, left for the terminal or free, with a failed one tried again |
| `bookings/tests/test_cancellation_queue.py` | 22 | The staff queue of cancellation requests: what staff see, approving, declining and refunding to the card with a note, the refund offered only to staff holding `refund_booking`, recent decisions, references kept on one line, and who may use it |
| `bookings/tests/test_cancellations.py` | 45 | Asking for a cancellation outside the cutoff and being sent to the phone inside it, declining, approving, with the voucher, the fee, the released seats, the emails and the audit entry, and refunding to the card, with a voucher's share put back and a payment the site can't refund refused, and headings that never skip a level |
| `bookings/tests/test_check_in.py` | 4 | Checking a party in once, only when paid, with who and when recorded and logged |
| `bookings/tests/test_check_in_page.py` | 14 | The check-in page: what the door sees, a reference kept on one line, proof reminders, a disputed booking flagged, searches that find nothing, and the permissions |
| `bookings/tests/test_check_with_stripe.py` | 9 | Check with Stripe: a paid, unpaid, too recent or already settled session, seats lost by then, and Stripe out of reach |
| `bookings/tests/test_concurrency.py` | 4 | Two customers holding the same seat at the same instant, a seat taken between the check and the insert, and two Managers refunding from one booking at once, each on its own connection: the same ticket refunded once, and the last two tickets leaving the booking refunded |
| `bookings/tests/test_confirmation_email.py` | 5 | The confirmation email: its contents, sent once through the outbox, and a booking that stands when it can't be sent |
| `bookings/tests/test_find_bookings.py` | 5 | Finding a booking by reference however it's typed, by part of an email address, and by date |
| `bookings/tests/test_guest_list.py` | 17 | A screening's guest list on the page and as a CSV file, its totals, the day's screenings for staff, and the permission |
| `bookings/tests/test_holds.py` | 5 | One hold per seat per screening, expired holds left out, and a hold belonging to its user |
| `bookings/tests/test_keep_whole.py` | 4 | References and voucher codes in a message kept on one line, the rest of the message escaped, and other hyphenated words left alone |
| `bookings/tests/test_login_handover.py` | 3 | Held seats and their booking moving to the account at login, through the real login form, and someone else's booking left alone |
| `bookings/tests/test_my_bookings.py` | 16 | My bookings: upcoming and past, only a booking still to come standing out, each status and what was paid, the voucher after a cancellation, nobody else's bookings, and the links to download data or delete the account |
| `bookings/tests/test_outbox.py` | 9 | The email outbox: one confirmation per booking, plain text with an HTML part, a failure kept for another try, and giving up after five |
| `bookings/tests/test_part_refund_page.py` | 12 | The staff part refund page: reached from the guest list, only with `refund_booking`, each line offered at what it sold for with what is left, a ticket or food line refunded, a reason and a choice needed, a refunded line not offered again or sent from another tab, goodwill after the screening, a box office booking sent to the terminal, and nothing left |
| `bookings/tests/test_part_refunds.py` | 87 | Refunding single tickets and food lines: the card first and then the voucher, never more than either paid, seats released only before the screening, the booking refunded once every line is and kept by a free ticket, the log, later whole refunds, cancellations and cancelled screenings paying only what is left and saying so, the amounts previewed, refunded food off the service list and back in stock unless delivered, a form sent twice, a refund Stripe refuses and its retry under the same key, the customer's email, refunded lines marked on My bookings and the guest list, and the total refunded |
| `bookings/tests/test_payment_views.py` | 22 | The checkout page's total, each seat's price with a free ticket shown as free, test-card warning, proof reminders and Pay button, logging in to pay, going to Stripe's page with the right return links, seats whose hold ran out, a Stripe timeout, coming back unpaid, the confirming page before and after the webhook, a paid booking's seats and what was paid, and a late payment's refund message |
| `bookings/tests/test_pricing.py` | 9 | Discounts per ticket in whole pence, rounding half a penny up and just under it down, and the limits |
| `bookings/tests/test_recheck.py` | 8 | Asking Stripe about one booking: confirmed once alongside a late webhook, logged only when it did the confirming, and refunded if the seats went |
| `bookings/tests/test_reconcile.py` | 45 | The scheduled job: lost webhooks recovered, old holds and abandoned bookings cleared, refunds, emails and fees tried again, and the retention periods, each safe to run twice and reported |
| `bookings/tests/test_refund_balance.py` | 11 | What is left to refund on a booking, worked out in one place: nothing refunded, part refunds from the card then the voucher, a failed refund still counting, another payment's refund left out, a settled booking with nothing left, a booking marked paid by hand, and prefetched bookings making no more queries |
| `bookings/tests/test_refunds.py` | 7 | A refund row starting pending against its own payment, a booking with a refund protected from deletion, and a part refund's link to its ticket or food line: one refund per line unless it failed, and a refunded line protected from deletion |
| `bookings/tests/test_seat_bookings.py` | 3 | A sold seat keeping its price and VAT rate, one live sale per seat, and a released seat sold again |
| `bookings/tests/test_services.py` | 52 | Holding seats all or none, closed areas, seats out of use and sold seats, starting, amending and cancelling a booking, the venue's ticket limit, the 30-minute cap, confirming a booking once and saving nothing when a seat is lost, starting a payment, when its session started, the prices, amount and basket fixed at Pay, the same session for a second click, a new one after expiry or a changed basket with the old one expired, a price changed or a basket changed while paying, two checkouts on one voucher, and releasing seats |
| `bookings/tests/test_till.py` | 100 | Journey 14, the till: the screenings it can still sell with seats left and the state of online sales, grouped by day on a phone as one link each with no repeated IDs, the seat map, ticket types and infants with the same basket rules as online, a seat taken meanwhile, the order summary, changing or cancelling a held sale, the 30-minute cap, card payment taken with no Stripe call and no email for a walk-up sale, pressing it twice, a hold that ran out, attaching a member by email for their discount, food and drink with its cut-off, a promo code and a voucher with each refusal and each one that stopped applying before payment, refusals worded for staff, a free ticket shown as free, and the permission on every page |
| `bookings/tests/test_stripe_events.py` | 2 | Each Stripe event recorded once |
| `bookings/tests/test_views.py` | 66 | The seats page: private, cancelled and closed screenings, sales paused, the seat map's grid, names, states, key and fixed query count, choosing seats and ticket types without JavaScript, a seat taken meanwhile, holding, changing and releasing seats, the link back to the film's times that day, and the arrow-key markup |
| `bookings/tests/test_webhook.py` | 25 | The webhook: its address, a paid session confirming its booking and recording the payment and fee, a repeated or forged event, a confirmation that fails halfway, an unpaid or expired session, a replaced session or a different amount refunded, a declined card, a session for something else, a payment after the seats went, a second payment, a refund that fails, and disputes opening and closing |
| `membership/tests/test_promo_codes.py` | 72 | Promo codes: the model and its constraints, each reason a code is refused, the price of each ticket with a code and with membership, entering and taking off a code, a code that stopped applying, Pay reserving a use, the code on the confirmation, email and data download, the staff list, adding and changing a code with each change logged, who may do it, and a free booking logged |
| `membership/tests/test_vouchers.py` | 6 | A voucher's code, its one-year life, when it can be spent, and a balance that never exceeds what it started with |
| `payments/tests/test_fake.py` | 17 | The fake provider: sessions, whether one was paid, the same idempotency key, expiry, expiring a session early, signed and forged webhooks, fees, refunds, and being told to fail or be out of reach |
| `payments/tests/test_stripe_provider.py` | 20 | The Stripe provider against a stand-in client: test-mode keys only, the session it asks for, looking one up, expiring one, timeouts, fees, refunds and Stripe's error kept, a real webhook signature from a made-up secret, and the test runner keeping the suite off Stripe |
| `regal/tests.py` | 60 | The health page, the privacy page, the footer with its hours and address, the missing-page and server error pages, links to other sites opening in a new tab and saying so, every time on the 24-hour clock, every table in its own scrolling region, the scheduled job's address and its token, rate limits, the caches and logging, the stylesheets and their layers, every token defined, the images and fonts they use and the fonts served from this site, the documented palette, contrast against WCAG AA for text on every surface, the gold buttons, edges, focus and the staff colours, the email settings, checking kept database connections, giving up in time on a database that can't be reached, and notices: the panels' surface with a line in the status colour, the status in words on every notice and message, and the status colours readable on customer and staff panels |
| `screenings/tests/test_admin.py` | 12 | The admin pages for screens, layouts and screenings, a layout without a wheelchair space refused, the price table filled when a screening is added, the list's times on the 24-hour clock, and the overlap message |
| `screenings/tests/test_film_page.py` | 23 | The film page: its own description for search engines, the poster or the house picture, rating and advice, photo ID and under 2s notes, the stairs note, a trailer link that never autoplays, the day's times with no button once sales close, the link back to the chosen day, and films not found |
| `screenings/tests/test_films.py` | 23 | Films: slugs, the TMDb id, the poster's address, BBFC ratings, runtimes, which ticket types each rating allows, and infants by rating |
| `screenings/tests/test_freshness.py` | 17 | How old a film's TMDb content is: six calendar months with a short month's last day, each status at its boundary, a rating from TMDb only counting, what came from TMDb kept apart from nobody knowing, only the tracked fields once each, a checked rating that has to exist, the admin showing the record without letting it be typed, and a new rating's source chosen again in the admin |
| `screenings/tests/test_layouts.py` | 26 | Seating layouts, fixed and layout seats, grid positions, wheelchair spaces only in the stalls, a screening's seats and capacity, and closed areas |
| `screenings/tests/test_listings.py` | 11 | What the public sees: never a private, cancelled or retired film's screening, one day in the venue's time, online sales closing, and how long the till can sell a screening |
| `screenings/tests/test_prices.py` | 6 | A price per ticket type per screening, in pence, and the deletion policy |
| `screenings/tests/test_runtime.py` | 12 | A new runtime moving a film's upcoming screenings and leaving started or cancelled ones, a clash saving nothing and naming both showings, a clash only the database caught, a new film and a duplicate one, and the same rule on the admin page with links to the clashing showings |
| `screenings/tests/test_screenings.py` | 18 | When a screening ends, the no-overlap rule with trailers and turnaround, through a form as well as the model, and cancelling |
| `screenings/tests/test_screens.py` | 15 | Screens, capacity, unique seats, and seat labels |
| `screenings/tests/test_seed.py` | 10 | The demo seat plan: its layouts, circle, wheelchair spaces with companion seats, tables, and running it again |
| `screenings/tests/test_services.py` | 10 | Filling a screening's price table from its ticket class, and the cached seat layout, cleared by any change to its seats |
| `screenings/tests/test_staff_films.py` | 76 | Journey 13: the Films page and who may use it, searching TMDb with matches already added linked, the two failure messages and the search limit, the suggested rating and trailer, the review screen saving nothing, adding a film with when TMDb was asked and what came from it, where the rating comes from, an expired review, two people adding at once, adding by hand, and refreshing: what's changed beside what's saved, the three choices for each field and their defaults, the trailer, a new rating's source, a runtime clash, the date moving only when all of TMDb's content is new, and each film's TMDb status and unchecked rating on the Films page |
| `screenings/tests/test_tickets.py` | 19 | Ticket classes and types, the VAT rate, the rule flags, the proof each type needs, and the six seeded types |
| `screenings/tests/test_tmdb.py` | 18 | The TMDb client against a stand-in: no token or a refused one meaning not set up, TMDb down or slow meaning unavailable, search results, one request for the detail with its videos and release dates, every UK certificate kept so a conflict shows, an incomplete answer and one with no title, and the fake TMDb the tests always get |
| `screenings/tests/test_views.py` | 30 | The base template's landmarks, skip link, logo, description and footer, and What's on by day: the day strip, the film cards and their posters, and times that link to their seats or say why they can't be booked online |
| `staff/tests/test_audit.py` | 7 | The audit log: who, what, why and when, a reason needed, and what an entry protects from deletion or outlives |
| `staff/tests/test_permissions.py` | 5 | A permission for each staff action, what each default group starts with, and a venue's own changes kept |
| `staff/tests/test_reports.py` | 46 | The reports: who can see them, the date range, takings by day, week and month, tickets by type, food and drink, discounts, attendance and occupancy per screening, film and day, reconciliation with totals that equal the bookings, refunds, disputes and memberships, payment cost, the query count, a different name for each table on the page, and the Excel workbook's sheets against the page |
| `staff/tests/test_views.py` | 12 | The staff area's own login, look and menu, customers refused, only the permitted tools offered, the current page marked, and no customer page linking to it |
| `venue/tests/test_admin.py` | 4 | The venue settings in the admin: shown but not changed, with links to the settings and online sales pages, and only ever one row |
| `venue/tests/test_change_settings.py` | 6 | Saving venue settings: each old and new value logged with the reason, nothing logged when nothing changed, a reason needed, a refused value saving nothing, and pausing sales refused |
| `venue/tests/test_online_sales.py` | 8 | Pausing and resuming online sales, with a reason, logged once, and behind its permission |
| `venue/tests/test_settings.py` | 6 | The settings' shipped defaults, a change used straight away, the voucher limits, a hold of 1 to 30 minutes, and at least one ticket per booking |
| `venue/tests/test_settings_page.py` | 13 | The venue settings page: the permission, the groups and current values, a change saved and logged, seat delivery turned off, nothing changed, a missing reason, values outside the rules, the fee in pounds and pence, and the menu link |

To run them, see [Local deployment](../README.md#local-deployment) in the README.

### Query counts

Fixed with `assertNumQueries`, so a page that starts querying per seat or per row fails its test (4.33). For staff who can see the needs-attention list, every staff page shows its count in the menu, which costs one query, and the counts below are for them.

| Page | Queries | What they are | Test |
| ---- | ------- | ------------- | ---- |
| A screening's seat map, for a visitor | 6 | The screening, the venue settings for the online cut-off, any booking of theirs, the closed areas, live holds and live sales. The room's seats come from the cache, and nearly thirty times as many seats make no more queries | `test_the_seat_map_page_makes_a_fixed_number_of_queries`, `test_a_bigger_room_makes_no_more_queries` |
| What's on, for a visitor | 2 | The day's screenings with their films, and the venue settings. The test checks that more times make no more queries, rather than a set number | `test_more_times_make_no_more_queries` |
| A layout's seats, cached | 0 | Served from the cache until a seat or layout of the screen changes | `test_the_second_call_makes_no_query` |
| Cancellation requests, for staff | 10 | The session, the user, their own and their group's permissions, the waiting requests with their bookings, the seats, the food with its products, the venue settings, the recent decisions and the menu's needs-attention count | `test_more_requests_make_no_more_queries` |
| My bookings | 11 | The session, the customer, the venue settings for the cancellation cutoff, their bookings with each screening, film and screen, every seat with its ticket type, the seats' refunds, the food with its products, the vouchers issued for cancelled ones, the bookings' refunds and cancellations, for the total refunded and a cancelled screening's choice, and their profile with its tier. Food on a booking adds one more, for its refunds | `test_more_bookings_make_no_more_queries` |
| Check-in, after a search | 8 | The session, the user, their own and their group's permissions, the bookings found with their screenings, their seats, the venue settings for the footer and the menu's needs-attention count | `test_more_bookings_found_make_no_more_queries` |
| A screening's guest list | 10 | The session, the user, their own and their group's permissions, the screening, its bookings, their seats, the food with its products, the venue settings for the footer and the menu's needs-attention count. Food on a booking adds one more, for its refunds | `test_more_bookings_make_no_more_queries` |
| A screening's service list | 11 | The session, the user, their own and their group's permissions, the screening, its bookings, their food with its products, their seats, the list's version for the refresh script, the menu's needs-attention count and the venue settings for the footer | `test_more_bookings_make_no_more_queries` |
| The service list's refresh, when something changed | 9 | The session, the user, their own and their group's permissions, the list's version for the ETag, the screening, its bookings, their food with its products and their seats | `test_more_bookings_make_no_more_queries` |
| The service list's refresh, when nothing changed | 5 | The session, the user, their own and their group's permissions and the list's version, then "not modified". This is what each 20-second check costs during a quiet screening | `test_more_bookings_make_no_more_queries` |
| The staff home, with its needs-attention count | 6 | The session, the user, their own and their group's permissions, one count covering all five lists, and the venue settings for the footer | `test_counting_makes_one_query_however_many_there_are` |
| A customer's account, for staff | 8 | The session, the user, their own and their group's permissions, the customer, their bookings with each screening and film, the venue settings for the footer and the menu's needs-attention count | `test_more_bookings_make_no_more_queries` |
| The data download | 7 | The session, the customer, their bookings with each screening, the seats, the cancellation requests, the refunds and the emails | `test_more_bookings_make_no_more_queries` |

### Failure modes

Each way a payment can go wrong has a named test, run against the fake payment provider (4.27, 4.32). Where a planned name was written differently when the test arrived, the table gives the real one.

| Failure | Expected behaviour | Test | State |
| ------- | ------------------ | ---- | ----- |
| A payment arrives after the hold expired and the seats were sold | Refunded automatically, and the customer is told (4.13) | `test_a_payment_after_the_seats_went_is_refunded` | Written |
| The same webhook arrives twice | Handled once, through `StripeEvent` | `test_a_repeated_webhook_changes_nothing` | Written |
| A forged webhook | Refused with a 400, and nothing recorded | `test_a_forged_webhook_is_refused` | Written |
| The customer presses Pay twice | One Checkout Session | `test_paying_again_returns_the_same_session` | Written |
| A session expires unpaid | Nothing is booked, and paying again gets a new session | `test_a_session_that_expired_unpaid_books_nothing`, `test_paying_after_the_session_expired_gets_a_new_one` | Written |
| A refund fails | Stored as failed with the provider's reason | `test_a_refund_that_fails_is_kept_with_its_reason`, `test_a_failed_refund_is_sent_again`, `test_a_failed_refund_is_listed_with_stripes_reason` | Written |
| Confirming fails halfway | Nothing partial is saved | `test_a_lost_seat_saves_nothing`, `test_a_failed_confirmation_saves_nothing` | Written |
| The webhook arrives before the customer is back from Stripe | Confirmed once, and the confirming page shows the booking | `test_a_webhook_before_the_redirect_confirms_once` | Written |
| A second payment for a booking already paid | The second payment is refunded against itself, and the booking left as it was | `test_a_second_payment_is_refunded`, `test_a_duplicate_payment_this_week_is_listed` | Written |
| The card is declined | Stripe shows it and lets the customer try another card; the booking stays pending with its seats | `test_a_declined_card_leaves_the_booking_pending` | Written |
| Stripe times out | Nothing is saved, and the customer is back on checkout with their seats held and a message to try again | `test_a_timeout_confirms_nothing` | Written |
| The webhook arrives late | Confirmed when it arrives, or earlier by the scheduled check | `test_a_late_webhook_confirms_once` | Written |
| The webhook never arrives | `reconcile_pending` or Check with Stripe confirms it | `test_a_missing_webhook_is_recovered`, `test_a_paid_session_is_confirmed_and_logged_under_the_staff` | Written |
| An older session is paid after the basket changed | Refunded and listed for staff, and the booking stays pending (4.32) | `test_a_payment_on_a_replaced_session_is_refunded`, `test_a_basket_changed_after_pay_isnt_confirmed_on_it`, `test_food_added_after_pay_isnt_confirmed_on_it`, `test_a_payment_for_a_changed_basket_is_listed` | Written |
| A payment for a different amount from the one agreed at Pay | Refunded, and the booking stays pending | `test_a_payment_for_a_different_amount_is_refunded` | Written |
| Staff change a price while the customer is paying | The seats are sold at the price agreed at Pay, and the voucher pays only its agreed share | `test_a_price_changed_while_paying_doesnt_change_the_sale` | Written |
| Two checkouts on one voucher | The first to press Pay reserves its share, and the second pays the rest by card | `test_two_checkouts_cant_both_spend_one_voucher` | Written |
| Two checkouts on the last use of a promo code | The first to press Pay reserves it, and the second is told and charged in full | `test_two_checkouts_cant_both_take_the_last_use` | Written |
| A promo code stops applying before Pay | It comes off with its reason, and nothing is charged until the customer sees the new total | `test_pay_takes_off_a_code_that_stopped_applying` | Written |
| Two tabs and the member's last free ticket | The first to press Pay holds it, and the second is charged in full | `test_two_checkouts_cant_both_have_the_last_free_ticket` | Written |
| Staff refund a booking paid at the venue or marked paid by hand | Refused with nothing changed, and staff are told to use the venue's card terminal or issue a voucher (4.22) | `test_a_card_payment_at_the_venue_cant_be_refunded_here`, `test_a_booking_with_no_stripe_payment_cant_be_refunded`, `test_a_payment_the_site_cant_refund_says_so` | Written |
| An email can't be sent | The booking stands, the email is retried, and after five tries it's listed for staff | `test_an_email_that_cant_be_sent_leaves_the_booking_paid`, `test_after_five_tries_it_is_marked_failed`, `test_the_fifth_failure_gives_up`, `test_a_failed_email_is_listed_with_its_error` | Written |

### Load testing

Not run yet. A Locust script, a development dependency only, simulates a popular on-sale: many visitors browsing, opening the seat map and holding seats on one screening at once. The run records the 95th percentile response time and the error rate here, and the check that matters most: zero seats sold twice.

[↑ Back to contents](#contents)

## 5. Manual tests

Grouped by feature, in the order a customer meets them; each row keeps its number. Every row also has automated tests in [section 4](#4-automated-tests), so the manual run checks what a test can't see: the layout, the wording, the keyboard and real devices. A result with a date was seen in a browser on that day and has its screenshots in the linked development log entry. "Not run yet" means just that.

### Journeys as checks

Each Given/When/Then scenario in the [user stories](user_stories.md) is a pass or fail check in its own right. The rows below are written from them, and the journey's success line says what must hold across all of its scenarios.

### 5.1 Accounts

Registering, logging in and out, and the emails (journey 4), then a customer's own bookings and data (journey 7).

| ID | Feature | Steps | Expected | Result |
| -- | ------- | ----- | -------- | ------ |
| <a id="m01"></a>M01 | Register | Register, give an email address and a password twice | Logged in straight away, with nothing asked but the email and password | Pass, 9 November: the page asks for the email and the password twice ([dev log](development_log.md#9-november-2026-registering-logging-in-and-out)) |
| <a id="m02"></a>M02 | Register with errors | Submit with a short password and a confirmation that doesn't match | Each error under its own field, with one plain password hint | Pass, 9 November, after replacing Django's list of four rules with one hint ([dev log](development_log.md#9-november-2026-registering-logging-in-and-out)) |
| <a id="m03"></a>M03 | Wrong password | Log in with a wrong password | A plain message that doesn't claim the email is case-sensitive | Pass, 9 November, after writing my own message ([dev log](development_log.md#9-november-2026-registering-logging-in-and-out)) |
| <a id="m04"></a>M04 | The menu | Open the menu as a visitor and as a customer, on a phone and at desktop width | Log in and Register for a visitor, a Log out button for a customer | Pass, 9 November ([dev log](development_log.md#9-november-2026-registering-logging-in-and-out)) |
| <a id="m05"></a>M05 | Password reset | Ask for a reset, follow the link, then try the link again | The same page whether or not the address has an account; a used link offers a new one | Pass, 9 November ([dev log](development_log.md#9-november-2026-password-reset-and-verification)) |
| <a id="m06"></a>M06 | Verification | Register, see the reminder, send the link again, follow it | The reminder on every page until confirmed; "We've sent a new link"; then confirmed | Pass, 9 November, after spacing the reminder away from the header ([dev log](development_log.md#9-november-2026-password-reset-and-verification)) |
| <a id="m07"></a>M07 | Register to pay | Hold seats as a visitor, choose create an account on the checkout page, register | Back on the checkout page with the seats still held | Not run yet |
| <a id="m38"></a>M38 | My bookings | Open My bookings with confirmed and cancelled bookings, then ask to cancel one | Each booking with its status and what was paid, a voucher for the cancelled one, and what happens next before sending a request | Partly, 20 December: both pages right on a phone ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)). The request not sent by hand in this run |
| <a id="m39"></a>M39 | Privacy, my data and deleting the account | Open the privacy page; from My bookings, download the data file, then delete the account | The periods and who handles the data; a file of the account and its bookings; the account gone after the password | Partly, 20 December: the privacy page and the delete page read properly on a phone ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)). The download and the deletion not tried by hand yet |

### 5.2 Browsing

What's on and the film page (journey 1).

| ID | Feature | Steps | Expected | Result |
| -- | ------- | ----- | -------- | ------ |
| <a id="m08"></a>M08 | What's on by day | Open the home page, choose another day, then a day with nothing on | Films grouped with their times; the chosen day marked; "Nothing is showing" on an empty day | Pass, 4 November, on a phone and at desktop width ([dev log](development_log.md#4-november-2026-browsing-by-day-and-the-film-page)) |
| <a id="m09"></a>M09 | Film page | Open a 15-rated film and one with no rating yet | The rating with its advice, the photo ID, under 2s and stairs notes; "Rating to be confirmed" | Pass, 4 November ([dev log](development_log.md#4-november-2026-browsing-by-day-and-the-film-page)) |
| <a id="m10"></a>M10 | A cancelled screening | Follow an old link to a cancelled screening | A plain page saying it was cancelled, with a way back to what's on | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m11"></a>M11 | Online sales closed | Open the seats page for a screening that has started | The box office number instead of the seats | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |

### 5.3 Choosing and holding seats

The seats page, the seat map and holds (journey 2).

| ID | Feature | Steps | Expected | Result |
| -- | ------- | ----- | -------- | ------ |
| <a id="m12"></a>M12 | Seats without JavaScript | With JavaScript off, open a screening's seats | Every seat a checkbox, grouped by area and row; held seats marked sold; the stairs note | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m13"></a>M13 | Nothing chosen | Continue with no seat ticked | "Choose at least one seat" | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m14"></a>M14 | A broken booking rule | Choose three Child tickets and nothing else | Refused in words, with the choices kept | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m15"></a>M15 | A seat taken meanwhile | Choose seats, have another browser hold one, then continue | Back on the seats with that seat named and the others still ticked | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m16"></a>M16 | Hold, change and release | Hold seats, change them from checkout, then cancel | The held seats and when the hold ends; changes keep the booking; "Your seats have been released" | Pass, 9 November ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| <a id="m17"></a>M17 | The seat map | Open a screening's seats with JavaScript on | Each area a grid under the screen; sold, chosen, wheelchair and closed seats each shown without relying on colour, with a key in words | Pass, 9 November ([dev log](development_log.md#9-november-2026-the-seat-map)) |
| <a id="m18"></a>M18 | A closed circle | Open a screening with the circle closed | Every circle seat outside section | Pass, 9 November ([dev log](development_log.md#9-november-2026-the-seat-map)) |
| <a id="m19"></a>M19 | The keyboard | Tab to the map, move with the arrow keys, Home and End, choose with Enter, Tab out | One tab stop; Down runs on from the stalls into the circle; Enter chooses; Tab leaves to Continue | Pass, 9 November, with the key presses recorded ([dev log](development_log.md#9-november-2026-the-seat-map)) |
| <a id="m20"></a>M20 | The seat map on a phone | Open the seat map at 390 pixels | The page no wider than the screen; each area scrolls sideways in its own frame | Pass, 9 November, after fixing the page running to 992 pixels ([dev log](development_log.md#9-november-2026-the-seat-map)) |
| <a id="m21"></a>M21 | Sold seats | Mark a booking paid, then open the same screening's seats | Its seats crossed out as sold | Pass, 19 November ([dev log](development_log.md#19-november-2026-selling-the-seats)) |

### 5.4 Paying

Paying with Stripe Checkout in test mode (journey 6).

| ID | Feature | Steps | Expected | Result |
| -- | ------- | ----- | -------- | ------ |
| <a id="m22"></a>M22 | Log in to pay | Hold seats as a visitor and open the checkout page | Log in or create an account offered instead of Pay; after logging in, the same seats still held | Partly, 19 November: a visitor is offered log in or create an account, with no Pay button ([dev log](development_log.md#19-november-2026-paying-with-stripe-checkout)). Logging in with seats held not run yet |
| <a id="m23"></a>M23 | Go to Stripe | As a customer, press Pay | Stripe's test page with the film, the number of tickets and the total from the checkout page | Partly, 19 November: Stripe's page showed "Paddington in Peru, 2 tickets" and £18.00. It also offered Klarna, Revolut Pay, Amazon Pay and Link, which have to be switched off in the Stripe dashboard ([Known issues](#known-issues)) |
| <a id="m24"></a>M24 | Pay with the test card | Pay with 4242 4242 4242 4242, with `stripe listen` forwarding the webhook | "We're confirming your payment", then "Booking confirmed" with the reference and seats; the listener shows the event answered 200 | Not run yet: waits until screenings are created through the real flow ([Known issues](#known-issues)) |
| <a id="m25"></a>M25 | Back out of Stripe | Press Pay, then the back link on Stripe's page | "No payment was taken", with the seats still held | Partly, 19 November: the checkout page Stripe's back link returns to says "No payment was taken" with the seats held ([dev log](development_log.md#19-november-2026-paying-with-stripe-checkout)). Pressing the back link on Stripe's own page not run yet |
| <a id="m26"></a>M26 | Test-card warning | Open the checkout page | The warning never to use a real card, with the test card number | Pass, 19 November ([dev log](development_log.md#19-november-2026-paying-with-stripe-checkout)) |
| <a id="m31"></a>M31 | A signed webhook | Send the local site a `checkout.session.completed` event signed with the real webhook secret, for a pending booking and for one whose seat was sold first | The first booking confirmed; the second marked refunded, its refund sent to Stripe and its result stored | Pass, 19 November: both answered 200; the first was paid with its two seats; the second was refunded, and Stripe's test API refused the made-up payment, so the refund was stored as failed with "No such payment_intent" ([dev log](development_log.md#19-november-2026-paying-with-stripe-checkout)) |

### 5.5 Staff and the admin

The admin, where films, screenings and seats are set up (journey 12), and the staff area (journey 11).

| ID | Feature | Steps | Expected | Result |
| -- | ------- | ----- | -------- | ------ |
| <a id="m27"></a>M27 | Screens and layouts | Open a screen and its Standard layout in the admin; save a layout without a wheelchair space | The seats listed with their grid places; the layout refused with a message | Pass, 4 November ([dev log](development_log.md#4-november-2026-seats-layouts-and-ticket-types)) |
| <a id="m28"></a>M28 | A screening's prices | Add a screening in the admin | Its price table filled from the ticket class | Pass, 4 November ([dev log](development_log.md#4-november-2026-seats-layouts-and-ticket-types)) |
| <a id="m29"></a>M29 | An overlapping screening | Add a screening that overlaps another on the same screen | The overlap message on the form, not an error page | Not run yet ([the overlap bug in full](#the-overlap-bug-in-full)) |
| <a id="m30"></a>M30 | Mark as paid | Tick a pending booking and run Mark as paid | Paid, with its seat count and the time | Pass, 19 November ([dev log](development_log.md#19-november-2026-selling-the-seats)). Retired 23 November: the action stood in for Stripe and is removed, and a stuck payment is now found with Check with Stripe |
| <a id="m32"></a>M32 | Needs attention | With two stuck payments, a failed email, a failed refund, an open dispute and a refunded second payment, open the staff home and the page as a manager, on a desktop and at phone width | The staff home shows the count beside the link; each list in its own section with its action; on a phone only the tables scroll, not the page | Pass, 20 December: a count of 6, every list and action shown, and no sideways scroll at 320 or 390 pixels ([desktop](screenshots/attention/attention-desktop.png), [phone](screenshots/attention/attention-phone.png), [staff home](screenshots/attention/staff-home-badge.png)). It was marked as passed on 24 November too, when four of the tables were in the wrong section ([section 7](#7-bugs-found-and-fixed)). The buttons haven't been pressed by hand yet |
| <a id="m33"></a>M33 | Check-in | Find a paid booking by its reference on a phone, then check the party in | The film, seats, ticket types and infants; then who checked them in and when | Partly, 20 December: the booking is found and shown ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)). Pressing the button wasn't part of this run |
| <a id="m34"></a>M34 | Guest list | Open a day's screenings, then one screening's guest list; print it; download it | Each booking with its seats, proof to bring and whether it has checked in; a clean printout; a spreadsheet | Partly, 20 December: both pages right, with no sideways scroll on a phone ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)). The printout was looked at on 23 November, when two faults were fixed ([section 7](#7-bugs-found-and-fixed)). The download not opened by hand yet |
| <a id="m35"></a>M35 | Cancellation requests | Open the queue with a request waiting and two decided | The request with its reason and what approving would do; the decisions with who made them | Partly, 20 December: the page is right ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)). Approve and Decline not pressed by hand in this run |
| <a id="m36"></a>M36 | Customer accounts | Look a customer up by email as a manager; deactivate, then reactivate the account | The account with every booking; it can no longer log in, then can again | Partly, 20 December: the lookup is right ([screenshot](screenshots/staff-area/customer-account.png)). Deactivating not tried by hand yet |
| <a id="m37"></a>M37 | Pause online sales | Pause sales with a reason, then open a screening as a visitor | The staff page says sales are paused; the visitor gets the box office number and no seats to choose | Pass, 20 December, after correcting the staff page, which said customers could still look at seats ([dev log](development_log.md#20-december-2026-the-staff-area-and-my-account)) |

### 5.6 Edge cases still to run

The edge cases I found while designing the project in [section 4](architecture.md), to check by hand as each feature is built. Some are covered by rows above; the rest become rows as they're run.

- Seat concurrency (4.8): two browser sessions selecting the same seat at nearly the same moment; a hold expiring mid-checkout; backing out of Stripe's page and coming back to find the seats still held; the hard cap on total hold time after repeated amendments; the holds extending to cover the Stripe session when the customer chooses Pay; changing seats mid-checkout releasing the old holds in the same step; cancelling making the seats available to a second browser at once; booking refused once online sales have closed.
- Pending bookings (4.2, 4.8): the basket (ticket types, infants, food and drink, voucher) survives going back from payment; an abandoned pending booking disappears with its holds, without touching any paid booking.
- Seating (4.1): a closed area's seats can't be selected and don't count towards capacity; a screening's layout can't be changed once it has a booking; a wheelchair space in the circle is refused; a stalls layout without a wheelchair space is refused.
- Booking rules (4.1, 4.2): infants, or a Child ticket, without a ticket that doesn't need an adult are refused; infants on a 15 or 18 film are refused; a ticket type whose maximum age is below the film's minimum age isn't offered; a ticket type that needs proof shows the reminder at checkout and on the confirmation. A Companion ticket without a full-fare ticket is refused, and so are more companions than full-fare tickets; picking a wheelchair space offers the seats beside it first.
- Food and drink (4.3): an order attaches to the pending booking and is paid in the same Checkout Session; the seat choice is hidden when seat delivery is off for the screening; ordering is refused inside the food cutoff; an item marked sold out disappears from the menu and comes back when switched on; an age-restricted item shows the ID note on the order check and the confirmation; the food step works with JavaScript off; each status change on the service list writes an audit entry; cancelling a booking cancels its food and the voucher covers the whole total.
- Check-in (4.2): a booking can be found by reference or by email; checking in stamps the booking with the staff member and time and writes an audit entry; checking in twice is refused.
- Seat release (4.2): a cancelled booking's seats can be booked again immediately, and the original `SeatBooking` rows are still present with `released_at` set.
- Payment (4.13): a webhook with an invalid signature is rejected; the same webhook delivered twice doesn't double-process; a booking fully covered by a voucher skips Stripe; a connection dropping after paying but before the customer gets back doesn't cause a double charge; returning while a Checkout Session is still open reuses that session; a customer back before the webhook sees the confirming page; a payment that succeeds after the seats were lost and resold is refunded automatically.
- Vouchers (4.4, 4.13, 4.26): a voucher's balance spreads correctly across two bookings; it's only reduced on confirmed payment, not at checkout; a purchased voucher can't be spent until the success webhook has activated it, and a repeated webhook doesn't activate or email it twice; a voucher can't be used after its one-year expiry; refunding a part-voucher booking returns the card amount to the card and restores the voucher amount; two simultaneous checkouts on one code, where the first to press Pay reserves its share and the second pays the rest by card.
- Pricing and discounts (4.10): a booking with two adults and two children totals the right amount; infants add nothing; the ticket and food and drink discounts apply to their own lines and are both snapshotted on the booking; editing a screening's prices later doesn't change an existing booking's total; a lapsed membership doesn't change an old booking's discount.
- Customer cancellation (4.22): a request more than the cutoff away becomes `cancellation_requested`; a request inside the cutoff isn't offered and the phone details are shown; approval gives a voucher minus the venue's cancellation fee, releases the seats and writes an audit entry; a Manager's card refund releases the seats with no fee and puts a voucher's share back on the voucher, or on a new one if it has expired; declining returns the booking to `paid` and is logged; a staff member can still cancel inside the cutoff.
- Screening cancellation (4.11): cancelling a screening with several bookings gives every customer a voucher or refund, with no fee, and produces one `Cancellation` and one audit entry per booking; the cancelled screening is absent from the public listing, and an old link to it shows the cancelled page.
- Permissions (4.9): each sensitive action is refused for a staff member without that permission, on the server and not just in the interface; moving a permission between groups changes who can do the action without a code change; a sensitive action taken in the Django admin writes an audit entry too.
- Membership and priority booking (4.18): a screening becomes publicly bookable at exactly its `public_onsale_at`; a member whose `priority_booking_hours` doesn't yet cover the gap is refused; a members-only screening (blank `public_onsale_at`) never opens to the public; a priority screening shows greyed out with the right label; a membership refunded within 14 days, with no booking having used it, resets the profile's tier and expiry; an unspent gift voucher can be refunded within 14 days.
- Venue settings (4.23): `get_settings()` returns the migration's defaults on a fresh database; a change on the settings page is used straight away; changing `withdrawal_days` changes the refund window without a code change.
- Data deletion (4.21): deleting a customer's account leaves their bookings and the sales figures in place, with no user attached.
- Private hire (4.19): a private screening is absent from public listings and public booking is blocked; it still blocks a public screening from being scheduled in the same slot.
- TMDb integration (4.15): a search with no results; a timeout or error during the add-film flow giving a clear message; the manual path for events with no TMDb page.
- Authentication (4.16): a session's seat holds reassign to the logged-in user despite Django's session rotation on login; registering an already-used email is rejected, including the same address with different capitals; `createsuperuser` asks for an email and not a username.
- Abuse controls (4.29): going over each rate limit gives the 429 page; a staff account is asked for its second step and a customer isn't; the production settings pass Django's deployment check.
- Reports (4.28): attendance and occupancy match a count by hand on seeded data; each Excel download holds the same rows as its page.
- Personal data (4.30): the download holds the account and its bookings and nothing about anyone else; a deleted account leaves its bookings in place with no user.
- Promo codes (4.4, 4.10): each eligibility rule refuses with its own plain reason; usage counts include pending bookings that reached Pay; a ticket never gets both a promo and a membership discount, only the lower price.
- Stock (4.3): available stock matches the ledger less paid and unexpired pending orders; two customers racing for the last item can't both have it.
- Email (4.2): a confirmation is written to the outbox with its booking and sent after the commit; a failed send is retried up to five times; a booking never gets two confirmations.
- Refunds (4.2, 4.32): a part refund makes one row for the snapshotted amount; a failed refund is retried with the same idempotency key and never pays twice; the amount refunded is the total of succeeded rows.
- VAT (4.10): net, VAT and gross worked out per line add up to the report's totals with no penny lost to rounding.
- Reconciliation (4.28): the report's totals equal the sum of the bookings it covers.
- Venue settings (4.23): with online sales paused, no new hold starts but a pending booking can still be paid; a session can't hold more seats than the ticket limit.
- Till reconciliation (4.14): a closed day can't be edited, and closing it writes an audit entry.
- Membership (4.4): a free ticket goes on the cheapest eligible ticket, is held from Pay while the seats are held so two tabs can't both take the last one, counts once paid, and comes back when the booking is cancelled.
- Backups (4.31): a dump restores into an empty database, and the row counts match the original.
- Query counts: `assertNumQueries` fixes the number of queries on the seat map, the showtimes page, the service list and each report, and the numbers are recorded here. The seat map's occupancy is two queries whatever the size of the room (4.33).
- Caching (4.33): a listing is served from the cache within 60 seconds, a seat's availability never is, and a booking or staff page sends `private, no-store`.
- Service list refresh (4.3): an unchanged list answers "not modified", and a changed one keeps the scroll position and announces the new count.
- Accessibility (4.17): the seat map is fully operable by keyboard alone, with one tab stop and arrow keys between seats; a seat-hold conflict is announced by the live region; seat states are distinguishable without colour; every seat button is at least 24 by 24 CSS pixels.

[↑ Back to contents](#contents)

## 6. Responsiveness, usability and the keyboard

### Widths and browsers

Run on 20 December at `60ef7fe`: 29 pages at 320, 375, 768, 1024 and 1280 pixels, in Chromium 149, Firefox 151 and WebKit 26.5. None scrolls sideways, and none reports an error in the browser's console beyond the pages that are meant to be missing. The booking steps from choosing seats to checkout worked in all three.

WebKit is the engine Safari is built on, but this was its Windows test version, so it isn't a test of Safari itself. Still to come: current Chrome, Firefox, Safari and Edge as people have them, mobile Safari and Chrome, 200% browser zoom, and the operating system's large-text setting, per [4.17](architecture.md#417-accessibility-implementation). The seat map has to work on a phone-sized screen, not just on desktop.

So far, the pages have been looked at in a browser at phone and desktop widths as each was built ([section 5](#5-manual-tests)), which caught the bugs marked "found in a browser" in [section 7](#7-bugs-found-and-fixed).

### Real devices

Not run yet. An iPhone in Safari on iOS 17.4 or later, an Android phone in Chrome, and a 320 pixel wide window. The phone ticket's QR code is scanned from a second phone.

[↑ Back to contents](#contents)

## 7. Bugs found and fixed

Taken from the commit history and the development log. Each was found while building or testing, fixed, and covered by a test where it could be.

| Commit | What was wrong and fixed |
| ------ | ------------------------ |
| `d9afab8`, `b761b6c` | A form for adding or editing a screening let one overlap another on the same screen, which the database would then have refused with an error page. `test_a_form_reports_an_overlap_instead_of_crashing` ([in full below](#the-overlap-bug-in-full)) |
| `f05c6d3` | The footer gave the town of the real cinema the project is modelled on, so it read as if the site were that cinema. It now says the venue isn't connected to any real cinema. `test_page_doesnt_name_the_real_cinemas_town` |
| `f655cf4` | After renaming `Seat.seat_number` to `number`, the migration state's unique constraint still named the old field, so `makemigrations` still had a change waiting |
| `65ce08e` | The header and footer kept class names from before LooseLeaf, which it doesn't style, so the site name showed as a plain link and the footer ran to the page's edge. Found in a browser ([dev log](development_log.md#4-november-2026-what-the-browser-showed-that-the-tests-didnt)) |
| `af046f4` | The day strip, the film cards and the times were indented, as LooseLeaf's reset keeps the browser's padding on a list marked `role="list"`. Found in a browser. `test_unstyled_lists_lose_the_browsers_indent` |
| `dda5cf2` | The home page's cards said "106 minutes" where the film page said "1 hour 46 minutes". Spotted in the screenshots for the development log. `test_runtime_reads_as_hours_and_minutes` |
| `4ed4f2d` | The live site showed a 500 once. The likeliest cause was a database connection Neon had dropped while idle, reused without a check; kept connections are now checked first ([dev log](development_log.md#9-november-2026-deploying-the-accounts-and-a-500)). `test_kept_connections_are_checked_before_reuse` |
| Seat selection, 9 November | A time at the end of a sentence came out as "6:00 p.m..", since Django writes the full stops. Found in a browser; the sentences were reworded and a test looks for the doubled stop ([dev log](development_log.md#9-november-2026-choosing-seats-without-javascript)) |
| Seat map, 9 November | A chosen seat showed the browser's own checkbox, because LooseLeaf's visually-hidden class reveals an element with focus. Found in a browser; the seat's checkbox now has its own hiding ([dev log](development_log.md#9-november-2026-the-seat-map)) |
| Seat map, 9 November | On a phone the page was 992 pixels wide, because a fieldset won't shrink below its contents. Found in a browser ([dev log](development_log.md#9-november-2026-the-seat-map), [row M20](#m20)) |
| `cb1d88a` | A chosen seat was still read out as "available". Found in a browser |
| `ebbd471` | The screen above the seat map was narrower than the seats, because it was capped at a paragraph's width. Found in a browser |
| `4190363` | Booking references could contain L, which the docs leave out with 0, O, 1 and I as easy to mishear. `test_references_leave_out_characters_easily_misheard` |
| `3fcb66c` | Holding seats only looked at other holds, so once a hold became a sale its seat would have looked free. `test_a_sold_seat_cant_be_held` |
| `981c6d7` | The seat map had the same gap, and would have shown a sold seat as free. `test_a_sold_seat_shows_as_sold` |
| `499d63b`, `ba03a6b` | A hold that ran out could be cleared and its seat held by someone else, and confirming would then have sold the booking's other seats without noticing one was missing. The booking now keeps a seat count. `test_a_hold_that_ran_out_and_went_to_someone_else_saves_nothing` |
| `fbac223` | Registering from the checkout page ignored where it was sent from, so a new customer lost their way back to their seats. `test_registering_to_pay_goes_back_to_the_booking`, and `test_next_cant_send_anyone_to_another_site` |
| `1983569`, `b4232ae` | Stripe's page offered Klarna, Revolut Pay, Amazon Pay and Link as well as cards. Asking Stripe for card-only sessions made every Pay fail, as its API no longer accepts that, so it was undone; the methods are set in the Stripe dashboard instead. Found by a real test-mode payment |
| `92741de` | Paying again after a session expired built the same idempotency key, so Stripe would have handed back the expired session and the customer could never pay. `test_paying_after_the_session_expired_gets_a_new_one` |
| `7f80e4e` | Pay was a plain outlined button under a filled Cancel, so the page's main action looked weaker than letting the seats go. Found in a screenshot for the development log. `test_the_checkout_page_has_a_pay_button` |
| `1eb564e`, `676aac9` | Tickets that need proof, such as Student or Companion, didn't say so at checkout or on the confirmation, though journey 2 and 4.2 ask for it. Found in a screenshot for the development log. `test_checkout_reminds_them_beside_the_ticket` and `test_the_confirmation_reminds_them_too` |
| `493f1aa` | A payment on a session that had been replaced, after the basket changed, found no booking and was kept with nothing to show for it. The webhook now falls back to the booking reference every session carries. `test_a_payment_on_a_replaced_session_still_finds_its_booking` |
| `2a3edba` | The site runs two workers, each with its own copy of a room's seats in memory, and a change cleared only the copy in the worker that saved it. Each copy now lasts a minute at most. `test_a_cached_layout_lasts_a_minute_at_most` |
| `cafed5c` | A refunded booking said "£9.00 paid" under its Refunded badge, as though the money were still taken. Found in a browser. `test_a_refunded_booking_says_what_comes_back` |
| `611304e`, `37b4a82` | The staff note box was drawn white on the dark theme, and a film's rating was drawn at heading size on the check-in page. Both found in a browser |
| `dd50fa4`, `870709d` | On the printed guest list, seats started lower than the rest of their row, and a reference broke in two at its hyphen. Found by printing one. `test_a_reference_stays_on_one_line` |
| `2f23c03` | Check with Stripe showed an error page when Stripe couldn't be reached, instead of a message to try again. `test_stripe_out_of_reach_says_so_and_changes_nothing` |
| `8751a40` | The needs-attention page showed a second payment's refund reason as the code `duplicate_payment`. `test_a_duplicate_payment_refund_reads_as_words` |
| `41bb268` | On a phone the needs-attention tables made the page 535 pixels too wide. Found while taking its screenshots ([row M32](#m32)). `test_a_wide_table_scrolls_by_itself_on_a_phone` |
| `0b96710` | The footer and the sales-closed message had the phone number written in, so changing it in the venue settings changed nothing there. `test_the_footer_phone_comes_from_the_settings` |
| `71e547e` | Django 6.1.2 had 11 known vulnerabilities, found by rerunning pip-audit. Updated to 6.1.4 |
| `a36e8db` | Cancellation requests and the day's screenings scrolled sideways on a phone, and `41bb268` above had put all five of the needs-attention page's wrappers around its first table. Found by measuring each page at three widths. `test_every_table_is_in_its_own_scrolling_region` |
| `28da50f` | The page for pausing sales said customers could still look at seats, which they can't. Found in the screenshots |
| `114ec57` | On a 320 pixel phone the menu wrapped to a second row in the stand-in font, then jumped back when Jost arrived, shifting the page by up to 0.20, over the 0.1 budget in 4.35. Found by measuring layout shift on a slow connection. Jost is now fetched first. `test_the_text_font_is_fetched_before_the_styles` |
| `f00175f` | Every page with one centred column had two side margins, one inside the other, which cost a sixth of a 320 pixel screen and split long headings. Found in a browser |
| `0d227c6` | On a phone, "Stalls" and "Circle" scrolled out of sight with the seat map's left edge. Found in a browser |
| `7a4781c` | The seats in the seat map's key had no set size, so they were drawn squashed. Found in a browser |
| `007bde2`, `814516e` | References in the needs-attention tables and a customer's bookings could break at their hyphen, and "Try again" split over two lines. Found in a browser |
| `741e29b` | Log out dropped below the logo on staff pages under 390 pixels, and in the customer menu under 375. Found by measuring each page at five widths |
| `76c6af6` | Request a cancellation went from its main heading to a third-level one, so a screen reader user moving by heading would think something was missing. Found by the HTML checker. `test_the_headings_go_down_a_level_at_a_time` |
| `a4b86f7` | No page had a description for search engines, so Lighthouse gave SEO 91. `test_it_describes_the_site_for_search_engines` and `test_its_search_description_is_its_own` |
| `6d0f4ba` | An address that didn't exist showed Django's bare "Not Found", with no menu and nothing to press, and axe found no landmarks on it. `test_it_offers_a_way_back_to_whats_on` |
| `d8951a9`, `3398fc5` | A check-in result and the cancellation requests page could still break a reference at its hyphen. Found by checking every page that shows one. `test_a_reference_stays_on_one_line` on each |
| `b889720` | On What's on from 1280 pixels the full emblem made the header 246 pixels tall, a third of a 1366 by 768 laptop screen and twice the height of every other page's. Found on the live site. The header now uses the lockup everywhere. `test_the_header_uses_the_lockup_on_every_page` |
| `d800a49`, `d13908f`, `e362623` | Notices had LooseLeaf's tinted fills, unlike every panel around them, and showed their status only by colour. They now share the panels' surface with a line in the status colour, and start with Note, Done, Warning or Problem. The messages after an action had to move off LooseLeaf's tag to carry the word, and on a phone its close button had dropped below the text. Found by reviewing the live site. `test_every_notice_names_its_status_in_words`, `test_messages_after_an_action_name_their_status_too` |
| `c908711` | A reference or voucher code in a message after an action could still break at its hyphen, as messages are plain text from the views. Found while checking the new messages on a phone. `test_a_reference_and_a_voucher_code_stay_on_one_line` |
| `1f6d2c2` | The database driver waited up to 130 seconds for a database it couldn't reach, but the server stops a request at 30, so the error page would never have shown. Found while writing that page. `test_an_unreachable_database_is_given_up_on_in_time` |

### The overlap bug in full

What happened: a form for creating or editing a screening accepted one that overlapped another on the same screen. The database constraint would then have rejected the save with an error page, instead of the form showing the overlap message from journey 12, "Overlap rejected".

How I found it: while planning the admin for screenings. The model tests passed because they call `full_clean()` with nothing left out, which isn't how a form calls it.

Cause: a form leaves out every field it doesn't show, and Django skips any constraint that refers to a left-out field. The overlap constraint (4.1) refers to `ends_at`, which is worked out on save and never typed in, and to `cancelled_at` in its "not cancelled" condition. Staff never type either in, so the check never ran.

Fix: `Screening.validate_constraints()` keeps both fields in the check. That's safe because `clean()` sets `ends_at` just before it, and `cancelled_at` holds its saved value. My first fix only kept `ends_at`, so the condition was still skipped and the test still failed. I'd committed it before noticing, so the history shows both commits: [`d9afab8`](https://github.com/StockoL/regal-cinema/commit/d9afab898280d0a0859e85cc7a591315fda77185) (incomplete) and [`b761b6c`](https://github.com/StockoL/regal-cinema/commit/b761b6cf4c5d262fe4c4f1e58430a9dbe265be2d) (the working fix). Since then I only commit once the test runner's exit code says the whole suite passed.

Test: `test_a_form_reports_an_overlap_instead_of_crashing` in `screenings/tests/test_screenings.py` submits an overlapping screening through a form and checks the form is invalid with the overlap message.

### Known issues

Limitations I've accepted, or that wait for a later phase, as opposed to things yet to be discovered.

| Issue | Effect | Why it's not fixed yet |
| ----- | ------ | ---------------------- |
| A real payment hasn't been made end to end | The webhook, confirming and refunds are tested against the fake provider and signed test events, not yet against a real Stripe payment | Deferred until screenings can be created through the real flow, so the journey starts where a customer's would ([row M24](#m24)) |
| Stripe's page offers payment methods other than cards | A customer could pay with Klarna, Revolut Pay, Amazon Pay or Link, which the refund and reconciliation design doesn't cover | Stripe's API no longer takes the methods per session; they have to be switched off in the Stripe dashboard |
| A voucher payment after its reservation lapsed (4.13) | If a payment arrives after the booking's holds ran out and someone else spent the voucher meanwhile, the booking takes only what's left and the venue absorbs the difference | The same boundary case as a payment after the seats have gone, and the balance never goes below zero |
| A voucher fully reserved by another checkout (4.13) | The code is accepted when it's entered and the order check shows £0.00 off, so the card pays it all | Rare, and nothing is charged wrongly. A message saying the voucher is in use in another checkout could replace it |
| No membership auto-renewal (4.18) | A lapsed membership must be bought again by hand | Automatic recurring billing is out of scope |
| No dual authorisation for large refunds (4.12) | One person with the refund permission can refund any amount | A second sign-off is a future consideration |
| Reporting queries run against the primary database (4.12) | At very high volume the reports could compete with customer traffic | A read replica isn't needed at this scale |
| Cancellation inside the cutoff is by phone (4.22) | There's no online route inside the window | By design |
| Older iPhones and iPads aren't supported | LooseLeaf UI needs Chrome 117, Safari 17.4 or Firefox 129 or later, so on Apple devices that means iOS and iPadOS 17.4 or later | Whether that's acceptable for a cinema's audience is still to be decided |

[↑ Back to contents](#contents)

## 8. Deployment check

On the [live site](https://regal-cinema.onrender.com), after each deploy. The first two columns come from the [development log](development_log.md). The last was checked from my computer on 20 November, after `f736d35` deployed with the payment work. The deploy before it, `ef2fdf3`, timed out: its build and migration succeeded, but the instance never started, with no output from gunicorn at all. It booted and answered its health check on my machine with production settings, so I deployed again, and that one went live. Render kept the previous deploy running in between.

| ID | Check | Expected | At the first deploy, 25 October | After the accounts, 9 November | After the payment work, 20 November |
| -- | ----- | -------- | ------------------------------- | ------------------------------ | ------------------------------ |
| <a id="d01"></a>D01 | The site loads | `/health/` and the pages answer 200 | Pass: `/health/` and the admin login answered 200 from gunicorn | Pass: every page checked loaded. One 500 earlier that day, fixed in `4ed4f2d` | Pass: `/health/` and the home page answered 200 |
| <a id="d02"></a>D02 | `http://` goes to `https://` | A plain HTTP request ends on the `https://` address | Pass: 301 to HTTPS, from Render | Not recorded | Pass: 301 to `https://regal-cinema.onrender.com/` |
| <a id="d03"></a>D03 | `DEBUG` is off | A made-up address shows a plain 404, not Django's debug page | Pass: a plain 404 with no debug page | Not recorded | Pass: 404 with the site's own page, and no debug page |
| <a id="d04"></a>D04 | Security headers | HSTS, `X-Frame-Options: DENY`, and a `Secure` CSRF cookie | Pass: all three | Not recorded | Pass: HSTS and `X-Frame-Options: DENY` on the home page, and the admin's CSRF cookie marked `Secure` |
| <a id="d05"></a>D05 | Static files | Hashed stylesheets load through WhiteNoise | Pass: the admin's hashed CSS loaded | Not recorded | Pass: the hashed `main.css` answered 200 |
| <a id="d06"></a>D06 | The deployment check | `check --deploy` with only the warnings left on purpose | One error: the console email backend, refused in production | Pass: only the two HSTS warnings, left on purpose | Not run against the live settings; locally with `DEBUG` off, only the two HSTS warnings ([section 1](#1-checks-run-findings-and-how-each-was-resolved)) |
| <a id="d07"></a>D07 | The admin | Log in to the live admin with the production superuser | Pass: created from my own machine against Neon, and logged in | Not recorded | Not recorded |
| <a id="d08"></a>D08 | Payments | A test-mode payment on the live site confirmed by the dashboard's webhook endpoint | Not part of this deploy | Not part of this deploy | Partly: the webhook refuses an unsigned request with a 400. A test-mode payment waits for the real screening flow ([row M24](#m24)) |

[↑ Back to contents](#contents)

---

[← 6. Development log and engineering phases](development_log.md) · [README](../README.md) · [8. Marketing development thoughts (future business ideas) →](future_ideas.md)
