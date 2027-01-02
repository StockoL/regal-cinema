# 6. Development log and engineering phases

The phases below are the planned build order, worked out from the dependencies between apps in [section 4](architecture.md). Each phase's `<details>` block starts with its planned scope, then has dated entries on what was built, what I decided and what went wrong, so the plan can be checked against what happened. Parts of a later phase are sometimes built early, and are logged with the work that needed them. The Must steps in [section 1](user_stories.md) are the spine of the build. Should and Could steps are added once the spine works.

## Phase 1: Foundations, auth and screenings catalogue

<details>
<summary>Phase 1</summary>

Planned scope: project scaffolding; the `accounts` app and the auth and registration flow (4.16); the `screenings` catalogue (`Film`, `Screen`, `Seat`, `TicketClass`, `TicketType`, `Screening`, `ScreeningPrice`) including the TMDb integration (4.15); and the deployment skeleton, so there's a live site from the start. Public browsing only, with no booking yet. This comes first because almost every other app depends on a logged-in user and a real catalogue to book against.

### 24 October 2026: local PostgreSQL

I develop against PostgreSQL, not Django's default SQLite, because production on Render is PostgreSQL and the riskiest part of the design depends on how the database handles concurrent writes. The seat hold transaction (4.8) locks rows with `select_for_update()`. SQLite ignores that and locks the whole database on every write instead, so a double-booking test that passes on SQLite would tell me nothing about the live site.

I considered three ways to run it: a native install, Docker, or a hosted development database. I chose the native install. It runs as a Windows service, works offline, and has no network delay, which matters for a concurrency test that fires requests at nearly the same moment. Docker Desktop would have meant setting up WSL2 for a single service. A hosted database stops working whenever I'm offline, and Render's free databases expire.

I installed PostgreSQL 17 with `winget install PostgreSQL.PostgreSQL.17`, and I'll pick the same major version for the production database so the two environments behave the same. I then created a `regal` role and a `regal_cinema` database owned by it. The role has `CREATEDB` because Django's test runner creates and drops its own test database. The connection string lives in an uncommitted `.env` file. The steps are in the README under Local deployment.

### 24 October 2026: production database on Neon

The plan was Render for both the web service and the database. Render's free PostgreSQL databases expire 30 days after they're created, which would be long before the 22 January deadline, and marking may run past that date. An assessor opening a site whose database has gone is the outcome I most need to avoid.

I looked at three options: Render's paid database (about $6 a month), recreating Render's free database every month, or a free database from another provider with the web service still on Render. Recreating monthly loses all data each time, so I ruled it out. I chose Neon's free tier, which doesn't expire, over paying Render. The cost is one extra account, and a short delay on the first query after a quiet spell while Neon's compute starts up again.

Both sit in Frankfurt, so requests between Render and Neon don't cross Europe. I use Neon's direct connection string rather than its pooled one, because the pooler runs in transaction mode, which doesn't suit Django's persistent connections and server-side cursors. The string is entered once in the Render dashboard and never committed.

This also shaped the `/health/` page that cron-job.org requests to keep Render's free web service awake. It answers without a database query. Neon's free plan has a monthly compute allowance, and a ping that touched the database every few minutes would keep its compute running all month.

### 25 October 2026: first deploy

The project skeleton went live: the Django project with settings read from environment variables, the email-login user model (4.16) with its admin, WhiteNoise for static files, and the `/health/` page. Each piece was built on its own branch and merged into `main` with a merge commit, and the first deploy came from that merge.

I checked the live site against the production settings rather than assuming them. `/health/` and the admin login return 200 from gunicorn. A plain HTTP request gets a 301 to HTTPS from Render, which is why Django's own HTTPS redirect is switched off. Responses carry an HSTS header and `X-Frame-Options: DENY`, the CSRF cookie is marked `Secure`, the admin's hashed CSS files load through WhiteNoise, and an unknown URL gets a plain 404 with no debug page, so `DEBUG` is off.

I created the production superuser from my own machine, pointed at Neon for that one terminal session, since the free plan has no Render shell, and logged in to the live admin with it. A cron-job.org job now requests `/health/` every 10 minutes so the free service doesn't sleep between visits.

Django's deployment check (`check --deploy`) still reports one error: Django 6.1 won't accept the console email backend in production. No email is sent yet, so this waits until I choose an email provider for verification emails (journey 4).

### 4 November 2026: demo data and reference data

The seat plans and the ticket types both need to exist before anything can be booked, but they're different kinds of data, so they're loaded in different ways.

The seat plan for Screen 1 is demo data. The Regal in this project is fictional, and a real venue would draw its own plan in the admin. So the circle, the Standard stalls layout and the Tables layout come from a management command, `seed_seats`, that I run by hand. It stops without changing anything if the screen already has seats, and every seat goes through the model's validation before it's saved, so a seeded plan can't break the stalls-only rule for wheelchair spaces. I wrote it as a command rather than a JSON fixture because the plan is a grid of over 200 seats: a short loop over rows and columns is easier to check than a long list of records, and a fixture would have to be regenerated by hand whenever a field was added.

Ticket types are reference data. Every deployment needs Adult, Child and the rest before a single screening can be priced, so they'll come from a data migration, the same way the venue settings get their defaults (4.23). A fresh database then works without anyone remembering to run a command.

### 4 November 2026: moving the CSS onto LooseLeaf UI

The CSS foundation I'd written for this project (tokens, base styles, a skip link) was the start of a CUBE CSS design system. I'd already built one as a separate project, LooseLeaf UI, with a Django package on PyPI, so I moved the site onto it rather than build a second. It brings the layers, the compositions this design needs (including the Reel), the reduced-motion handling, a single focus style, and a form renderer that gives every field a label, hint and error in text.

The Regal look is a LooseLeaf theme: the same dark palette and gold accent as before, and the same 18px to 20px fluid type. The theme's tokens give every colour its dark value in both schemes, because LooseLeaf's theme script removes a hard-coded `data-theme` attribute when a visitor hasn't chosen a scheme, and the auditorium look shouldn't depend on the visitor's device. A test checks that text, muted text and links still meet WCAG AA in both schemes.

### 4 November 2026: seats, layouts and ticket types

A screen can now be laid out more than one way. The circle's seats are fixed and appear in every layout, and the stalls belong to a layout, so Screen 1 has a Standard arrangement in rows and a Tables arrangement. Each seat has a row and column on a grid, with empty columns for the aisles, and its name is built from its fields ("Stalls, seat 20", "Circle, row B, seat 14") so the label can never disagree with the plan. Seats can be wheelchair spaces, companion seats beside them, or out of use.

<img src="screenshots/catalogue/admin-screen.png" alt="The admin page for Screen 1, listing its Standard and Tables layouts above the fixed circle seats, each with its area, row, number and grid position">

Every layout is edited on its own page in the admin, with its stalls seats listed beneath it.

<img src="screenshots/catalogue/admin-layout.png" alt="The admin page for Screen 1's Standard layout, with its stalls seats listed beneath, each with its number, grid position and flags">

The circle is reached by stairs only, so a wheelchair space there is refused, and a layout saved without a wheelchair space in use is refused too. Here I unticked both of the Standard layout's wheelchair spaces and tried to save.

<img src="screenshots/catalogue/admin-layout-no-wheelchair-space.png" alt="The Standard layout's admin page refusing to save, with the message: A layout needs at least one wheelchair space in use">

A screening picks one of its screen's layouts, and a manager can close an area for a single screening, such as the circle for a quiet showing. Capacity is never stored: it's counted from the fixed seats plus the layout's seats, leaving out closed areas and seats out of use. In the screenshot below, closing the circle takes this Nosferatu screening down to the 46 stalls seats.

The six ticket types (Adult, Student, OAP, Young person, Child and Companion) come from a data migration, each with the flags the booking rules will read. A film's rating decides which types are offered, so Child drops out of a 15 and Young person out of an 18, and only U, PG and 12A films take infants. When a screening is added, its price table fills itself from the ticket class, with Companion tickets free, and staff change any line.

<img src="screenshots/catalogue/admin-screening.png" alt="The admin page for a Nosferatu screening, with its layout, the price table filled at nine pounds a ticket and Companion at zero, and the circle listed as a closed area">

The demo seat plan comes from `python manage.py seed_seats`, explained in the entry above. Films got one more field on the way: an optional line of content advice shown with the rating, such as "Includes themes of abuse".

### 4 November 2026: browsing by day and the film page

The home page now lists one day at a time. A strip of the next seven days sits above the listings, defaulting to today, and each film's times for that day are grouped in a card with its rating. Captioned and audio described screenings carry a badge on the time itself, so nobody has to open a film to find them. Cancelled and private screenings never appear (4.11, 4.19), and a day with nothing on says so.

<img src="screenshots/catalogue/home-phone.png" alt="The home page on a phone: the day strip with Today highlighted, then cards for Paddington in Peru and Nosferatu with their times and access badges" width="300"> <img src="screenshots/catalogue/home-empty-day.png" alt="The home page on a phone for Saturday, saying Nothing is showing on this day" width="300">

<img src="screenshots/catalogue/home-desktop.png" alt="The home page at desktop width, with the day strip on one line and the two film cards">

Each film has its own page at `/films/<slug>/`, opened on the same day the visitor chose on the home page. It shows the rating with any content advice, the runtime in hours and minutes, and the notes a customer needs before booking: photo ID for 12A and above, whether under 2s can come, and that the circle is stairs only. The trailer is a link to YouTube, so it never plays on its own. A film whose rating hasn't been confirmed says so, and the infant line waits until it is.

<img src="screenshots/catalogue/film-phone.png" alt="The Nosferatu film page on a phone: rated 15 with its content advice, the photo ID, under 2s and stairs notes, a Watch the trailer button, the synopsis, and the showtimes for today" width="300"> <img src="screenshots/catalogue/film-unrated.png" alt="A film page for Members preview, with Rating to be confirmed and only the stairs note" width="300">

The times aren't links yet, because there's no seat map to send them to. That comes in the next block (journey 2).

### 4 November 2026: what the browser showed that the tests didn't

All 205 tests passed before I first looked at these pages in a browser, and two things were still wrong. The header and footer kept the class names from before LooseLeaf, which it doesn't style, so the site name was a plain blue link in the corner. And LooseLeaf's reset takes the bullets off a list marked `role="list"` but keeps the browser's left padding, so every strip of buttons and every card was indented. The header is now LooseLeaf's navbar, whose menu folds behind a Menu button on a phone without JavaScript, and one rule in the global layer removes the padding. Both fixes have a test, but neither problem was the kind a test would have found first. From now on I check each page in a browser before I call it done.

The first screenshot I took is on the left, and the same page after the two fixes is on the right.

<img src="screenshots/catalogue/home-phone-before-layout-fixes.png" alt="The first version of the home page on a phone: the site name a plain blue link in the corner, the menu unstyled, and the day strip, cards and times all indented from the left" width="300"> <img src="screenshots/catalogue/home-phone.png" alt="The same page after the fixes: a styled header with a Menu button, and the day strip and cards lined up with the heading" width="300">


### 9 November 2026: registering, logging in and out

Customers can now create an account, log in and log out (journey 4). Registering asks for an email address and a password typed twice, and nothing else, as 4.16 sets out.

<img src="screenshots/accounts/register.png" alt="The empty Create an account page on a phone: email address, password with its hint, and confirm password" width="300">

The register wireframe also had a full name and a terms checkbox, but the design brief says email and password only, and the brief wins over the wireframes. The address is stored in lower case before it's checked, so the same address with different capitals is refused as a duplicate, and the new customer is logged straight in.

Forms render through LooseLeaf's form renderer, so every error is written next to its field and the field is marked invalid for screen readers. The first version used Django's own password help, a list of four rules that pushed the confirm field off the screen on a phone. I replaced it with one plain line, and renamed "Password confirmation" to "Confirm password".

<img src="screenshots/accounts/register-errors-before.png" alt="The first register page with errors: a list of four password rules between the password and confirmation fields" width="300"> <img src="screenshots/accounts/register-errors.png" alt="The register page now: a one-line password hint, Confirm password as the second label, and each error under its field" width="300">

Logging in uses Django's login view with the email address. Its wrong-password message ended "Note that both fields may be case-sensitive", which isn't true here, since email addresses are matched in any case, so I wrote my own.

<img src="screenshots/accounts/login-error-before.png" alt="The first log in error: Please enter a correct email address and password. Note that both fields may be case-sensitive." width="300"> <img src="screenshots/accounts/login-error.png" alt="The log in error now: That email address and password don't match an account. Check them and try again." width="300">

The log in and register pages send anyone already logged in back to What's on, which is a pass requirement. The menu offers Log in and Register to a visitor and Log out to a customer. Logging out changes state, so it's a small form with a button, and visiting its address directly does nothing.

<img src="screenshots/accounts/menu-desktop-visitor.png" alt="The desktop menu for a visitor: What's on, Log in and Register">

<img src="screenshots/accounts/menu-desktop-customer.png" alt="The desktop menu for a logged-in customer: What's on and a Log out button, above the reminder to confirm their email">

<img src="screenshots/accounts/menu-phone-visitor.png" alt="The menu opened on a phone, listing What's on, Log in and Register" width="300">

Two rows of journey 4 wait for the seat map: asking for an account at checkout, and keeping seat holds when a customer logs in mid-checkout.

### 9 November 2026: sending email

Registration (journey 4) needs to send a verification email, and password reset needs to send a link, so the site needed a way to send mail. I set up a Gmail account just for this project rather than use my own. Every email the site sends shows its address, so a personal one would be visible to anyone who registers. Registration also sends mail to whatever address is typed in, so anyone could make the site email strangers from my account. And if the password ever leaked, someone could send mail as me.

Gmail won't let an app log in with the account's normal password. It needs two-step verification switched on and an app password, a separate 16-character password that can only send mail and can be revoked on its own. The address and the app password are two environment variables, `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`. They're set in my local `.env` and in the Render dashboard, never in the repository, and `render.yaml` lists them as values entered in the dashboard, like `DATABASE_URL`. Every email comes from "Regal Cinema" at that address.

Without the password, the site prints each email to the terminal instead of sending it. That's what happens in the tests and on any machine without the variables, so nothing is sent by accident while I'm building.

My first version used Django's `EMAIL_BACKEND` and `EMAIL_HOST` settings, and Django refused to start. Django 6.1 has moved email configuration into a single `MAILERS` setting and won't accept the older settings alongside it. The settings now build `MAILERS` from the two variables, with a test for each case.

This also clears the error `check --deploy` has reported since the first deploy (25 October), which was Django refusing the console email backend in production. That happens once this is deployed with the variables set on Render.

### 9 November 2026: password reset and verification

With email working, the log in page links to a password reset. It emails a link that works once and lasts three days, using Django's own views and signed tokens, so nothing new is stored. The page after asking reads the same whether or not the address has an account, so the form can't be used to find out who's registered.

<img src="screenshots/accounts/reset-request.png" alt="The Reset your password page, asking for an email address" width="300"> <img src="screenshots/accounts/reset-sent.png" alt="The Check your email page, saying a link has been sent if there's an account for that address" width="300"> <img src="screenshots/accounts/reset-bad-link.png" alt="The page for a used or broken reset link, offering to send a new one" width="300">

Registering now sends a verification email too, but the account works straight away. Someone booking a seat for tonight shouldn't wait for an email. The link is signed with the customer and their address and lasts three days, so a link sent to an old address can't confirm a new one. Following it records the date in `User.email_verified_at`, a field I added for this. I put it on `User` rather than waiting for `Profile`, because it describes the address that's already there, and a date says when as well as whether. If the email can't be sent, the failure is logged and registration still goes through.

Until the address is confirmed, a logged-in customer sees a reminder at the top of every page, with a button to send the link again. Django's messages now show on every page as well, which is how "We've sent a new link" appears.

<img src="screenshots/accounts/reminder.png" alt="A film page on a phone with the reminder: Please confirm your email address, and a Send the link again button" width="300"> <img src="screenshots/accounts/reminder-sent.png" alt="The same page after sending again, with a second alert: We've sent a new link" width="300">

<img src="screenshots/accounts/verify-confirmed.png" alt="The Email address confirmed page" width="300"> <img src="screenshots/accounts/verify-bad-link.png" alt="The page for a broken or expired verification link, saying the account still works without it" width="300">

The first time I checked the reminder in a browser, it sat against the header and against the message below it, with its button pressed up under the text. Putting the reminder and the messages in one spaced region fixed it. I took the screenshots as a demo customer in my local database, with sending switched off.

### 9 November 2026: deploying the accounts, and a 500

The account pages, password reset, verification and email went live in one deploy, and every page I checked loaded. Django's deployment check (`check --deploy`) no longer reports the error from the first deploy now that email has a real backend. Two warnings remain, both asking for HSTS on every subdomain and for the site to go on browsers' preload list. I've left them off on purpose: the site lives on `onrender.com`, which Render shares between all its customers, so its subdomains aren't mine to make promises about. That would change with a domain of my own.

Earlier the same day the live site showed a 500 once, and the next load worked. I couldn't reproduce it locally, even with `DEBUG` off and the static files collected the way Render does it, and every page and admin page loaded. The likeliest cause is the database connection. Django kept each connection open for ten minutes and reused it without checking it, but Neon's free plan suspends the database after a few idle minutes and drops its connections. The cron ping keeps the web service awake without touching the database, so the database still goes to sleep, and the first request after a quiet spell could reuse a dead connection. Django now checks a kept connection before using it (`conn_health_checks`) and opens a new one if it has gone, with a test. If it happens again, Render's logs should show the traceback.

### 31 December 2026: adding films from TMDb

Until now every film was typed into the admin by hand. Staff can now search TMDb from a Films page in the staff area, check what it sends on a review screen, and add the film. Nothing from TMDb is saved until a person has checked it, and the public site never calls TMDb (4.15, journey 13). Films are still added by hand when there's no TMDb entry, such as a live broadcast, and the Films page links to that.

<img src="screenshots/tmdb/films-desktop.png" alt="The Films page on a desktop: a search for Nosferatu with ten matches, the 2024 film marked Already added with a link to it and the others each with a Review link, then the catalogue table with each film's rating, runtime, whether it's on sale, its TMDb content status and the date TMDb was asked, and Change and Refresh from TMDb links">

Picking a match makes one request to TMDb, using `append_to_response` to bring the videos and UK release dates with the film. I left genres out, because nothing on the site uses them. A rating is only filled in when TMDb lists exactly one UK certificate the site recognises. With none, or two that disagree, the rating is left for staff, with a note saying what TMDb listed. Staff also choose where the rating comes from: checked against the BBFC, from TMDb only, or not classified by the BBFC. Nothing is chosen for them, because confirming a rating shows it was reviewed, not that it was checked.

<img src="screenshots/tmdb/film-review-phone.png" alt="The review screen on a phone for Nosferatu (1922): the poster, the title, synopsis and runtime filled in, PG chosen with the note TMDb lists PG for the UK, three choices for where the rating comes from with none chosen, content advice, five trailers and No trailer, On sale ticked and Add the film" width="300"> <img src="screenshots/tmdb/film-review-error-phone.png" alt="The same screen after Add the film with no source chosen: the error Choose where the rating comes from, in red text under the three choices" width="300">

TMDb not being set up and TMDb being down are different problems, so they get different messages. With no token, or one TMDb refuses, staff are told the film database isn't set up and that films can still be added by hand. When TMDb can't be reached or sends something unusable, they're told to try again in a moment, with a link to do so. Two people adding the same film at once get one film, because the TMDb id is unique. The tests use a fake TMDb, so the suite never calls the real one.

Before the import, I made a film's runtime safe to change. A new runtime moves every upcoming screening's end time in one transaction, and if any would then overlap the next showing, nothing is saved and the clashing showings are listed with links. That applies in the admin and on the refresh screen.

Refreshing a film fetches it again and shows what's saved beside what TMDb has now. For each field that doesn't match, staff choose between TMDb's new version, keeping the existing TMDb text, or keeping our own. Each choice starts on how the field is recorded, so saving without touching anything changes nothing. Content advice, whether the film is on sale, its page address and its screenings are never touched. A new rating needs its source chosen again, here and in the admin, so a BBFC check of the old rating can't carry over to a new one.

<img src="screenshots/tmdb/film-refresh-desktop.png" alt="Refresh Nosferatu from TMDb on a desktop: a table of what's saved and what TMDb has now, with the synopsis, runtime and trailer marked Changed, then three choices each for the synopsis and runtime with Keep the existing TMDb text chosen, the trailer choices starting with Keep the existing TMDb trailer and Keep ours, the UK age rating, and where the rating comes from with Keep as it is chosen">

TMDb's terms let its data be kept for six months, so a film now records when TMDb was asked, which of its fields hold TMDb's content, and where its rating came from. A field TMDb sent stays TMDb's even if staff tidied it, but one TMDb left empty that staff filled in is ours. A refresh only moves the date on if nothing from TMDb is kept from an older answer. The Films page shows each film's status, from up to date to refresh overdue, counted in calendar months, and flags a rating nobody has checked against the BBFC. The status is a reminder: nothing deletes or hides a film by itself. Staff have to refresh or remove TMDb's content within six months, and before any commercial use I'd make the limit enforce itself. This is an assessment project with Stripe in test mode, and TMDb's permission would come first for commercial use.

<img src="screenshots/tmdb/film-admin-rating-source-desktop.png" alt="The film's admin page after changing Paddington 2's rating to U without touching the source: Please correct the error below, and under Age rating source the error The rating has changed, so choose where it comes from again, with the source cleared to Select an option">

Every page's footer now credits TMDb with its approved logo and notice, and the README credits it too.

<img src="screenshots/tmdb/footer-tmdb-phone.png" alt="The footer on a phone: the box office number, the privacy link, the note that Regal Cinema is fictional, and the TMDB logo with This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB" width="300">

Taking the screenshots, with real TMDb answers on a throwaway database, found three faults the tests hadn't:

- The review and refresh forms let the browser stop a submit with a required choice empty, so staff saw the browser's own pop-up, not the site's error text beside the field. Both forms now turn the browser's check off, like the other forms staff fill in.
- Both screens offered every YouTube video TMDb had. For Nosferatu (2024) that was more than 60 radio buttons, mostly clips and featurettes. Only trailers and teasers are offered now, about 20 for that film.
- The warning "Rating not checked against the BBFC" wrapped to seven lines in the catalogue. My first fix kept a shorter warning on one line, which made the table 156 pixels wider than its box at desktop width and cut off the Change links. I measured three layouts in the browser and kept the one that fitted: the shorter warning wraps, and an Added column that repeated the TMDb status has gone. The screenshot script now reports a table box that overflows, not only the page.

The Films page on a phone is [one long picture](screenshots/tmdb/films-phone.png), as is the [refresh screen](screenshots/tmdb/film-refresh-phone.png), and the [review screen on a desktop](screenshots/tmdb/film-review-desktop.png) is there too. I checked each page at 390 and 1280 pixels in Chromium: no axe violations, no sideways scrolling of the page and no broken images. The catalogue and comparison tables scroll inside their own boxes on a phone, as on the other staff pages.

One commit went in with an unrelated edit to `.env.example`, made in the working copy while the suite was running. The next commit put the file back. I now read the whole staged diff after the suite has passed, right before committing, not before it runs.

Still not done, and not claimed: anything that enforces the six-month limit by itself, and the end-to-end payment check through Stripe's test mode, which was waiting for real films and now has them. The suite, run in two halves:

```text
Ran 615 tests in 322.345s
OK
Ran 918 tests in 307.195s
OK
```

That's 1533 tests, all passing, 76 of them in `screenings/tests/test_staff_films.py`.

</details>

## Phase 2: Core booking skeleton, seats and holds

<details>
<summary>Phase 2</summary>

Planned scope: the transactional core of `bookings`: `SeatHold`, `Booking`, `SeatBooking`, the interactive seat map, ticket types and infants, going back to amend, immediate release of seats, and the database-level double-booking protection (4.8). Payment is stubbed at this stage, with bookings marked paid manually, so the seat concurrency logic, the highest-risk part of the project, can be built and tested before Stripe is added.

### 9 November 2026: the double-booking spike

Before writing any seat code, I wanted proof that two customers can't hold the same seat, because everything else in the booking flow rests on it. A seat hold (`SeatHold`, 4.8) is unique on the screening and the seat in the database itself, not just checked in Python, so the database is the final word.

The test starts two threads, each with its own database connection, and holds them at a barrier until both are ready. Then both try to hold the same seat in the same instant. Exactly one gets it and the other is refused cleanly. A second test forces the harder case inside the service that holds seats: the other customer's hold is written but not yet committed when this customer's check runs, so the check passes, and the insert then waits on the database and loses. The service names the seat that went and holds nothing.

```text
python manage.py test bookings.tests.test_concurrency
Ran 2 tests in 1.646s
OK
```

A test that has always passed doesn't prove much, so I checked both could fail. With the unique constraint dropped in the test database, the first test failed with both customers holding the seat. With the service's race branch made to raise an error on purpose, the second failed with that error. Neither change was committed. These tests are why the project runs on PostgreSQL even on my own machine (24 October above): SQLite locks the whole database on every write, so they'd pass there without telling me anything.

### 9 November 2026: holds, the pending booking and the rules

A hold keeps one seat for one customer for 10 minutes, with the ticket type they chose. Expired holds aren't deleted on a timer. Queries ignore them, and the next hold at that screening clears them, so the project needs no scheduler. When the customer proceeds, a `Booking` is created as pending, with a reference such as RGL-4X8UV, made from characters that are hard to mishear over the phone. The seats stay as holds linked to it until payment is confirmed.

Before anything is held, the basket is checked against the Regal's own rules (4.2): at least one seat, under 2s only on U, PG and 12A films, children and under 2s with someone on a ticket that doesn't need an adult, and each free Companion ticket with someone on a full-price ticket. The rules read each ticket type's flags rather than its name, so a venue can add its own types in the admin, and each rule has its own test. Checking the basket, holding the seats and making the pending booking happen in one transaction, so a broken rule or a taken seat leaves nothing behind.

The customer can go back and change anything before paying. Seats no longer wanted are released and new ones held in the same step, so they never hold nothing or both, and each change restarts the 10 minutes, but never past 30 minutes from when the booking started. That cap isn't a setting: it matches the shortest session Stripe Checkout allows, so the one extension when the customer chooses Pay will always cover a whole session. A customer can also let their seats go at once rather than wait for the hold to run out.

### 9 November 2026: choosing seats without JavaScript

The drawn seat map comes next, so I built the booking flow first as plain forms that work with JavaScript switched off, as wireframe 04 does. Every seat the screening uses is a checkbox, grouped as a customer would look for them: the stalls, or each table, then each circle row. A seat someone else is holding shows as sold, since to anyone else it's simply unavailable (4.17), and the page says the circle is reached by stairs only.

<img src="screenshots/booking/seats-top.png" alt="The seats page on a phone: the film, date and time, the stairs note, and the stalls as a box of checkboxes with the two wheelchair spaces labelled" width="300"> <img src="screenshots/booking/seats-circle.png" alt="Circle row A, with seats 23 and 22 greyed out and marked sold" width="300">

The second step gives each seat a ticket type from the ones the film's rating allows, with its price, and asks about under 2s on films they can see. A broken rule is explained in text with the choices kept. If someone takes a seat while the customer is choosing, they go back to the seats with that seat named and their other choices still ticked.

<img src="screenshots/booking/seats-none-chosen.png" alt="The seats page after continuing with nothing ticked: Choose at least one seat" width="300"> <img src="screenshots/booking/tickets-rule-broken.png" alt="The tickets step refusing three Child tickets: Children and under 2s must come with someone on another ticket type, such as Adult" width="300"> <img src="screenshots/booking/seat-taken.png" alt="Back on the seats page: Circle, row D, seat 12 was taken while you were choosing. Your other seats are still ticked." width="300">

When it works, the seats are held and the customer sees what's held and until when, with links to change it or let it go. Paying comes with Stripe in Phase 3.

<img src="screenshots/booking/tickets.png" alt="The tickets step with an Adult and a Child ticket and one under 2" width="300"> <img src="screenshots/booking/checkout.png" alt="Your seats are held: the reference, both seats with their ticket types, one under 2 on a lap, the time the hold ends, and links to change or cancel" width="300"> <img src="screenshots/booking/released.png" alt="The seats page after cancelling: Your seats have been released" width="300">

An old link to a cancelled screening gets a plain page saying so (4.11), and once online sales have closed the page gives the box office number instead of the seats. Walk-ins can still buy at the till (4.14), since the cut-off only applies online.

<img src="screenshots/booking/screening-cancelled.png" alt="This screening has been cancelled, with a See what is on button" width="300"> <img src="screenshots/booking/sales-closed.png" alt="A screening that has started: Online sales have closed, with the box office number" width="300">

Checking each step in a browser caught a small thing the tests didn't. Django writes times as "6:00 p.m.", so a sentence ending on a time came out as "p.m..". I reworded those sentences so no full stop follows a time, and a test now looks for the doubled one.

<img src="screenshots/booking/checkout-before-time-fix.png" alt="The first checkout page, with 6:00 p.m.. and 4:05 p.m.. each ending in two full stops" width="300"> <img src="screenshots/booking/checkout.png" alt="The checkout page now, with no doubled full stops" width="300">

The ticket list also cuts off the age band on a phone ("Child, £9.00. Aged 2 to 1"). I've left that for the drawn seat map, which will lay ticket types out properly.

### 9 November 2026: the seat map

The plain form from the entry above became a drawn seat map. It's the first block I've written for this project rather than taken from LooseLeaf, which has no seat map: `.seat-map` in `static/css/block/`, using LooseLeaf's tokens for every colour, size and space. Each area is a grid, and each seat sits at the row and column the seat plan gives it, so aisles and gaps are just empty cells and nothing on the page has to know the room's shape. Each seat is still the checkbox from the form, hidden inside a label that draws the seat, so the page works exactly as before without JavaScript.

<img src="screenshots/booking/seats-circle.png" alt="The plain form version: circle row A as a box of checkboxes" width="300"> <img src="screenshots/seat-map/map-phone.png" alt="The seat map on a phone: the key, the stalls with W for the wheelchair spaces, and the circle with seat C14 chosen in gold" width="300">

No state relies on colour (4.17). A sold seat shows a cross, a seat in a closed area a dash with a dashed edge, a chosen seat is filled in, and a wheelchair space shows W with a heavier edge. The key above the map says each in words. Each seat also has its full name for a screen reader, such as "Circle, row A, seat 24, available", and the circle's row letters are drawn at the start of each row for everyone else.

<img src="screenshots/seat-map/map-desktop.png" alt="The seat map at desktop width: the stalls under the screen, and the circle in three blocks with rows A to E, seats A21 and A20 chosen beside A23 and A22 sold">

<img src="screenshots/seat-map/map-circle-closed.png" alt="A quiet screening with the circle closed: every circle seat shows a dash in a dashed outline, and the stalls are open">

Seats are 28 pixels square, above the WCAG 2.2 minimum of 24. The circle is 30 seats wide, which doesn't fit a phone at that size, so on a phone each area scrolls sideways inside its own frame rather than shrinking the seats. The wireframes show the circle as three blocks you tap into instead, which I may add later.

The map is one tab stop, and the arrow keys move between free seats (4.17). A short script, `seat-map.js`, does it with a roving tabindex: only the seat with focus is in the tab order. Down runs on from the back of the stalls into the circle, Home and End reach the ends of a row, and Enter chooses a seat as well as Space. There's no JavaScript test runner in the project, so the Django tests check the markup the script relies on, and I drove the keys in a browser:

```text
seats in the tab order: 1
Tab lands on: Stalls, seat 1, available, wheelchair space
Right: Stalls, seat 2, available
End: Stalls, seat 10, available, wheelchair space
Down x4 (back row of stalls): Stalls, seat 41, available
Down into the circle: Circle, row A, seat 28, available
Enter chose it: true
Tab leaves the map to: BUTTON Continue
```

<img src="screenshots/seat-map/map-keyboard-focus.png" alt="A close-up of the seat map with the focus ring on circle B19, after moving with the arrow keys">

Looking at it in a browser caught three things. The chosen seat showed the browser's own checkbox, because LooseLeaf's visually-hidden class reveals an element when it has focus, which suits a skip link but not a seat, so the seat's checkbox now has its own hiding. On a phone the whole page was 992 pixels wide, because a fieldset won't shrink below its contents by default, so the map pushed the page out instead of scrolling in its frame. And a chosen seat was still read out as "available", so its state word now says "chosen", and the script keeps it in step as seats are ticked.

### 19 November 2026: selling the seats

Until now a booking only ever held seats. This step sells them. A sold seat is a `SeatBooking` row with its ticket type, the price it sold for and the VAT rate at the time, all copied when it's sold so a later price change never alters a past booking (4.2). The database allows only one unreleased sale of a seat for a screening, the same kind of guard as the one on holds. When a booking is cancelled, its seats go back on sale by setting `released_at`, and the row stays on record.

Everything that happens when a booking is paid lives in one function, `confirm_booking` (4.32). In one transaction it locks the booking, turns its holds into sold seats at the screening's prices, marks it paid and records when. Calling it again for a paid booking changes nothing, which matters because Stripe can send the same event twice. Stripe comes in Phase 3, so for now staff run it from a "Mark as paid" action in the admin.

<img src="screenshots/payment-stub/admin-mark-paid.png" alt="The bookings list in the admin with one pending booking ticked and Mark as paid chosen as the action">

<img src="screenshots/payment-stub/admin-paid.png" alt="The bookings list after the action: two bookings paid with two seats each and the time they were paid, and two older pending ones">

The two older pending bookings show 0 seats because they were made before the seat count existed. Production has no bookings, so nothing there needed fixing.

Writing the tests turned up two gaps. Holding seats and the seat map only looked at other holds, so once a hold became a sale its seat would have looked free. Both now count a live sale as taken, and each fix came with a test that failed first.

<img src="screenshots/payment-stub/map-sold.png" alt="The circle on the seat map with row B seats 13 to 16 crossed out as sold">

The second gap was harder to see. A hold that runs out is cleared the next time anyone holds a seat at that screening. If the seat went to someone else, the first booking quietly had one hold fewer, and confirming would have sold the seats it still had and called it done. The booking had no record of how many seats it should have, so I added `seat_count`, set when the booking starts and on every change, and confirming now refuses if the holds don't match. Once payments are built, that refusal leads to the automatic refund for a payment that arrives after its seats have gone (4.13).

```text
python manage.py test bookings
Ran 128 tests in 10.679s
OK
```

</details>

## Phase 3: Payment integration

<details>
<summary>Phase 3</summary>

Planned scope: Stripe on top of the working booking skeleton: Checkout Session creation from the pending booking and the hand-off to Stripe's hosted page, extending the holds when the customer chooses Pay, the return pages (confirming and not completed), webhook signature verification, idempotency through `StripeEvent`, and the automatic refund when a payment lands after the seats have gone (4.13). Building this after Phase 2 means payment problems and seat concurrency problems get debugged one at a time.

### 19 November 2026: paying with Stripe Checkout

Every call to Stripe goes through one payments module (4.27), a small interface with two versions: one that talks to Stripe, and a fake that stands in for it in the tests. The test runner swaps the fake in whatever `.env` holds, so the suite never reaches Stripe, and a test checks that it doesn't. The Stripe version refuses any key that isn't a test-mode key, so the project can't take a real payment even by mistake.

When a customer presses Pay, the site works out the total from the held tickets and asks Stripe for a Checkout Session. It stores the session on the booking, extends the holds to the session's expiry so nobody else can take the seats while they pay, and sends them to Stripe's page. Stripe won't make a session that ends less than 30 minutes after it receives the request, so the session asks for 31. Paying needs an account (4.16), so a visitor is asked to log in or register first. Django gives the session a new key at login, and holds are tied to that key, so the seats would have been lost at exactly that moment. Each booking started in a session is now remembered in the session's data, which login keeps, and moves to the account when the customer logs in.

<img src="screenshots/payments/checkout-customer.png" alt="The checkout page for a logged-in customer: two seats, Total £18.00, a warning to use Stripe's test card 4242 4242 4242 4242, and a gold Pay £18.00 button above Cancel" width="300"> <img src="screenshots/payments/checkout-visitor.png" alt="The same page for a visitor: To pay, log in or create an account. Your seats stay held while you do" width="300">

The warning never to enter a real card is on the page because the site is public and the venue is fictional. The screenshot also caught a mistake: Pay was a plain outlined button under a filled Cancel, so the action the page exists for looked weaker than letting the seats go. It's now the primary button, like Continue and Hold these seats.

<img src="screenshots/payments/stripe-page.png" alt="Stripe's test page: Sandbox, Paddington in Peru, 2 tickets, £18.00, with Apple Pay, Onelink, Klarna and Amazon Pay above an email field and a choice of Card, Klarna or Revolut Pay" width="300">

Stripe's page offered Klarna, Revolut Pay, Amazon Pay and Link as well as cards. Refunds and reconciliation are designed around cards (4.22), and other ways to pay wait in the future ideas, so I asked Stripe for card-only sessions. The unit test passed, because it checks what the site asks for against a stand-in. The first real request failed: Stripe's API no longer accepts that setting, and every Pay would have been a server error. I undid it in a new commit. The methods are now chosen in the Stripe dashboard, and switching off everything but cards there is on my list. It's the clearest case so far of a test passing against a stand-in while the real service had changed underneath it.

Coming back from Stripe never confirms anything (4.13). The page Stripe returns the customer to says the payment is being confirmed, with a plain Check again link that works without JavaScript, and backing out of Stripe's page brings them back to checkout with their seats still held.

<img src="screenshots/payments/confirming.png" alt="We're confirming your payment. This usually takes a few seconds, the booking reference and a Check again link" width="300"> <img src="screenshots/payments/not-completed.png" alt="The checkout page after backing out of Stripe: No payment was taken. Your seats are still held, so you can try again" width="300"> <img src="screenshots/payments/confirmed.png" alt="Booking confirmed: the reference in bold, show it at the door or read it out at the box office, the screening and the two seats" width="300">

Only Stripe's webhook marks a booking paid. The endpoint checks the signature before trusting anything in the request, records each event in `StripeEvent` so a repeat is ignored, stores the payment on the booking and then calls `confirm_booking`, the same function the admin's Mark as paid has used since Phase 2. Recording the event and handling it share one transaction, so if handling fails the event isn't recorded either, and Stripe sends it again.

If the seats have gone to someone else by the time the payment arrives, the booking is marked refunded and a `Refund` row is recorded under the seeded system user, an inactive account nobody can log in as (4.9). The refund is sent to Stripe only after the transaction commits, with an idempotency key from its own row, so sending it again can never pay out twice, and the customer is told on the page.

<img src="screenshots/payments/refunded.png" alt="We're refunding your payment: your seats were sold to someone else before your payment reached us, so we're refunding the £9.00 you paid, with a Choose other seats link" width="300">

The confirmed and refunded pages above weren't set up by hand. I sent the local site two `checkout.session.completed` events signed with my real webhook secret, so they went through the real endpoint and its signature check. The first confirmed its booking. The second was for a booking whose seat I'd sold to someone else first, so it took the refund path, and Stripe's test API refused the refund, since the payment it named was made up: `No such payment_intent`. The refund was stored as failed with that reason, which is what should happen. Nothing retries a failed refund yet; that comes with the scheduled job (4.32).

Two more bugs turned up while writing the tests, both now fixed with a test each. Paying again after a session expired built the same idempotency key, so Stripe would have handed back the dead session and the customer could never pay; the key now includes the previous session, and a session that's still open for the same total is reused instead. And registering from the checkout page ignored where it came from, so a new customer lost their way back to their seats.

A real payment with the test card, from booking to "Booking confirmed", waits until screenings are created through the real flow, so the journey starts where a customer's would. It's in the testing doc as [row M24](testing.md#m24).

```text
python manage.py test
Found 444 test(s).
Ran 444 tests in 68.465s
OK
```

### 20 December 2026: when a payment goes wrong

The last entry got one payment through. This one, built mostly between 20 and 24 November, covers what happens when something fails along the way (4.32): a customer who pays twice, a webhook that never comes, a refund Stripe refuses, an email that won't send.

Paying twice is possible because a booking can have had more than one Stripe session. If a second payment arrives for a booking that's already settled, it's refunded against itself and the booking is left alone. Working on that turned up a worse case. A customer who pressed Pay, went back and changed their seats got a new session, but could still pay on the old one. That payment matched no booking, so the site would have kept the money with nothing to show for it. The webhook now falls back to the booking reference that every session carries.

Emails are no longer sent in the middle of other work. Each is written to an outbox in the same transaction as the change it reports, and sent once that has committed, so a mail server that's down can't undo a booking. An email that fails is tried up to five times.

A lost webhook is the failure I worried about most, since the customer has paid and the site doesn't know. The site can now ask Stripe directly whether a session was paid, and settles the booking through the same function the webhook uses. The booking's row is locked first, so a webhook arriving at the same moment can't confirm it a second time. Staff have a Check with Stripe button, and a scheduled job does the same for any payment that's been waiting between 10 minutes and a day.

That job is one management command, `reconcile_pending`, run when cron-job.org posts to a single address with a secret token. It also sends failed refunds and emails again, fills in any Stripe fee that wasn't ready when the booking was paid, and clears out old holds and abandoned bookings. Every step is safe to run twice. A refund keeps the same idempotency key however often it's sent, so it can't pay out twice. I'll run the job about once an hour and not at the pace of the `/health/` ping, because it uses the database and Neon's free plan limits how long that can be awake each month.

Whatever the job can't fix goes to a person. The needs-attention page lists payments with no word from Stripe, emails that wouldn't send, refunds that failed, open disputes, and second payments refunded in the last week. The staff home shows how many there are.

<img src="screenshots/attention/attention-desktop.png" alt="The needs-attention page: two payments with a Check with Stripe button each, an unsent email with Send again, a failed refund with Try again, an open dispute and a second payment refunded, each in its own table">

With real recovery in place, the admin's Mark as paid action from Phase 2 had to go. It confirmed a booking with no payment behind it and left no trace in the audit log.

Every way a payment can fail that I listed in 4.32 now has a named test, in the [failure modes table](testing.md#failure-modes). The last two already passed when I wrote them, so I ran the one for a confirmation that fails halfway with the database transactions switched off, to be sure it could fail. It did.

What none of this has had yet is a real payment from start to finish ([row M24](testing.md#m24)).

</details>

## Phase 4: Food and drink, membership and discounts

<details>
<summary>Phase 4</summary>

Planned scope: food and drink first, as the headline feature (4.3): the `concessions` app (`Product`, `OrderItem`) in checkout, ordering ahead with seat delivery or bar collection, the order cutoff, the sold-out switch and the staff service list; then the `membership` app (`MembershipTier`, `MembershipPurchase`, `Voucher`), including buying a gift voucher (4.26); and the discount and voucher order (4.10). This comes after payment works because there's no sensible way to test whether a discount applies correctly until a charge can already succeed without one.

### 21 December 2026: food and drink

Food and drink is ordered with the tickets and paid in the same Checkout (4.3). After choosing tickets the customer gets a food step, which is optional and has a Skip link. If nothing is on sale the step is left out altogether, since a page with nothing to order is only in the way. They choose once whether it's brought to their seats during the adverts or collected from the bar, and seat delivery can be switched off for a screening. Orders close 90 minutes before the start unless the venue sets another time. Anything age-restricted says that ID is checked on delivery or collection, here and everywhere the order appears.

<img src="screenshots/food-and-drink/food-step-phone.png" alt="The food step on a phone: brought to your seats or collect from the bar, then cola, craft beer with its ID note, and popcorn, each with minus and plus buttons around its number, Continue and Skip, no food" width="300"> <img src="screenshots/food-and-drink/order-check-phone.png" alt="The order check on a phone: one seat, then food and drink brought to your seats, two colas and a craft beer with its ID note, a link to change the food, and Pay £20.50" width="300">

<img src="screenshots/food-and-drink/food-step-desktop.png" alt="The food step on a desktop, each item on one row with its price and quantity buttons">

The quantity stepper is one of the Regal blocks, as LooseLeaf has nothing like it. Without JavaScript each item is a plain number box. With it, there's a button either side, each 44 pixels square, and a screen reader hears the new count. On a desktop the browser's own spinner arrows took up the box and cut off the digit, which my phone check had missed because phones don't draw them. The script now marks the stepper ready and hides the arrows, and without it the box is wider. While writing the form I also found that Python's `isdigit` accepts characters such as "²", which then crashed the conversion to a number, so the new code and two older places use `isdecimal`.

I measured the unselected radio buttons against the page, since a dark theme makes their edge easy to lose. The edge comes out at 4.26:1 at 390 pixels, 3.83:1 at 768, 4.21:1 at 1280 and 4.26:1 at 1920, all above the 3:1 that WCAG asks of controls (1.4.11). That was in Chromium only. Firefox and Safari draw radios their own way, so they need checking separately.

Pressing Pay checks the food again. If an item has sold out or orders have closed since the basket was made, it's taken off, the customer is told why, and they're back on the order check with the new total, so nobody pays for food that won't come. The booking's food then shows in My bookings, in the confirmation email and on the guest list and its spreadsheet.

<img src="screenshots/food-and-drink/my-booking-food-phone.png" alt="A booking in My bookings: four seats, one under 2, then food and drink brought to your seats with two colas and a craft beer, and the total paid" width="300"> <img src="screenshots/food-and-drink/confirmation-email-phone.png" alt="The confirmation email: the reference, the screening, the seats, then food and drink brought to your seats, with the craft beer's ID note, and the amount paid" width="300">

<img src="screenshots/food-and-drink/guest-list-food.png" alt="The guest list with a food and drink column: brought to your seats, two colas and a craft beer with its ID note">

Staff work from a service list for each screening, reached from the list of the day's screenings. Seat deliveries come in the order staff walk the room, the stalls front to back and then the circle, and bar collections by reference. Each item has Ordered, Preparing and Delivered buttons. Any of them can be pressed, not only the next one, so a wrong tap can be put back, and pressing the one already chosen does nothing. Every change writes an audit entry whose reason is the status reached, so nobody types anything mid-service.

<img src="screenshots/food-and-drink/service-list-seats.png" alt="The service list for a screening: two colas marked Preparing and a craft beer marked Ordered for a party in stalls seats 21 to 24, each with Ordered, Preparing and Delivered buttons, and nothing to collect from the bar">

<img src="screenshots/food-and-drink/service-list-bar.png" alt="The service list for another screening: nothing to take to the seats, and one popcorn to collect from the bar">

The list keeps itself current. Every 20 seconds the page asks for it again, and the server answers "not modified" unless something has changed, using an ETag built from one query. A quiet check costs five queries. Only the list is replaced, and focus and the scroll position stay where they were. Section 4.3 said the page should reload itself every 60 seconds without JavaScript, but a timed reload fails WCAG 2.2.1 (failure F41), and anything that updates itself needs a way to pause it (2.2.2). So there's a Pause updates button, and without JavaScript a Refresh the list link instead, and I changed 4.3 to match. I tested it with two staff sessions open: a change made in one appeared in the other within 20 seconds without a reload, focus stayed on the same button, nothing was asked for while paused, and a booking leaving the list was announced to screen readers.

<img src="screenshots/food-and-drink/service-list-paused.png" alt="The service list's controls while paused: Refresh the list, Pause updates, and the words Updates are paused">

Staff can mark an item sold out for the day, which takes it off the online menu until they put it back on sale. Food already paid for is still served. I didn't make it reset itself at midnight, because 4.3 says it stays off until it's switched back on. I also left it out of the audit log, since it only changes the online menu and moves no money.

<img src="screenshots/food-and-drink/sold-out.png" alt="The food and drink staff page: craft beer marked sold out with a Put back on sale button, and the others on sale with Mark sold out buttons">

Cancelling a booking cancels its food, and the voucher covers the whole total. Section 4.3 said food already being prepared needed a Manager's note, but code here checks a permission, never a role, so I added `cancel_started_food`, which Managers hold. I made it cover delivered food as well as food being prepared, since the venue has done the work either way. The note is logged on its own, apart from the note to the customer, which is emailed. Anyone without the permission sees that a Manager is needed and can still decline. There was a gap where a member of staff could mark an item Preparing at the same moment as someone approved the cancellation, and the approval would miss it. A status change now locks the booking before the item, the same order as approval, so one waits for the other.

<img src="screenshots/food-and-drink/cancellation-front-of-house.png" alt="A cancellation request as Front of House sees it: two colas Preparing and a craft beer Ordered, a line saying only a Manager can approve this, a note box and Decline" width="400"> <img src="screenshots/food-and-drink/cancellation-manager.png" alt="The same request as a Manager sees it, with a second box for a note about the food and both Approve, issue voucher and Decline" width="400">

Retaking the screenshots found a fault the tests hadn't. A booking's food had no set order, and PostgreSQL tends to return a row it has just updated later, so moving an item on could swap it with the next one, on the service list and anywhere else food was listed. Items now come back in the order they were ordered in. The first version of the test passed even without the fix, because the small test database happened to keep the order, so the test also checks that the query asks for one.

Fixed query counts now cover the service list: eleven for the page, nine for the list when something changed and five when nothing has. My bookings, the guest list and the cancellation queue each take one more query than before, for the food. The food step, the order check, the guest list, the service list, the sold-out page and the cancellation queue had no axe violations and no sideways scrolling at 390 and 1280 pixels. My bookings and the email were checked by eye in the screenshots only.

Still not checked, and not claimed: a real Stripe test payment with food in it, which waits for the other end-to-end payment checks, the radio contrast in Firefox and Safari, a real tablet at the bar, and the live site on Render. The stock ledger, which replaces the sold-out switch for products it tracks, is next. The suite stands at 1013 tests, all passing.

### 21 December 2026: the stock ledger

Stock is a ledger of movements, never a stored count (4.3). Each delivery, piece of waste or count is a `StockMovement` row, and what's left to sell is worked out every time: the movements added up, less food in paid bookings that aren't cancelled, less food in baskets whose seat holds haven't run out. Each part is its own subquery, so the online menu is still one query however many products and orders there are. A product with no movements isn't counted and keeps the sold-out switch. One that is counted comes off the menu by itself when none are left.

Writing it showed a case the plan hadn't covered. A customer holding the last craft beer in their own basket had it counted against them, so it disappeared from their food page and would have been taken off their order at checkout as sold out. The menu now leaves out the basket it's being shown for.

Two customers mustn't both buy the last one. A basket now locks the products it wants, in id order so two baskets can't deadlock, before counting what's left, and asking for more than there is gets "Only 3 Craft beer left." I tested it the same way as the seat race: two database connections, the first taking the last three and waiting before it commits. The second waits on the lock and is then told the beer isn't available. With the lock taken out the test fails and both customers get the beer, so it's testing the right thing.

Staff record stock on the Food and drink page. A delivery or waste is how many. For a count I had to decide what the number means, and went with what's on the shelf, since that's what staff can see. The ledger works out what should be there: the movements, less food that has left the shelf, either marked delivered or for a screening that has finished. Paid food not yet served is still on the shelf. The difference is recorded as the movement, and a count that matches records nothing, since a movement is never zero. Every movement writes an audit entry, for example "Craft beer -4, count: 20 on the shelf, 24 expected".

<img src="screenshots/stock/stock-count.png" alt="The Food and drink staff page after a count: a message reading Craft beer, counted 20, 4 fewer than expected, 19 left to sell, then the table with cola not counted, craft beer 19 left and salted popcorn 7 left, running low, the counted items showing Sold out at 0 in place of a button">

The stock column says "running low" in words at or below the product's threshold, so it isn't shown by colour alone. A counted product's Mark sold out button gives way to "Sold out at 0", except for one marked sold out by hand before its first count, which can still be put back on sale. A refused entry says what's wrong in words, keeps what was typed and marks the field. LooseLeaf's fieldset resets its own margin, which pressed "What happened" against the select above it, so the fieldset sits in a plain div that takes the form's spacing.

<img src="screenshots/stock/stock-refused.png" alt="The Record stock form after a refused entry: the message Enter how many, 1 or more, craft beer and waste still chosen, and the How many box marked with 0 in it" width="500"> <img src="screenshots/stock/stock-page-phone.png" alt="The Food and drink page on a phone: the stock column beside each item, then the Record stock form with item, what happened and how many" width="300">

On a phone the table's Online and Change columns sit to the right in its scrolling region, the same as every staff table. That passes, since the region can be scrolled by keyboard and is labelled, but it means scrolling sideways to reach a sold-out button. I've left it for the accessibility pass rather than change one table on its own.

Products running low are listed on the needs-attention page with a link to their row, and count towards the badge beside its link. The badge is still one query. A Manager can read the ledger in the admin but can't add, change or delete a movement there, because a mistake is put right by another movement and the page is what writes the audit entry. A data migration gives an existing Manager group permission to read it. On a copy where the group already existed, it gained the permission and Front of House didn't.

<img src="screenshots/stock/low-stock-attention.png" alt="Needs attention with one item under Running low: salted popcorn, 7 left to sell, order more at 10, with a Record a delivery link">

The Food and drink page takes seven queries whatever the number of products, one of them for the products with their stock, and a test holds it there. The page and the needs-attention list had no axe violations and no sideways page scrolling at 390 and 1280 pixels, and nor did a refused entry, a delivery and a count, which I checked at 1280 only. I updated 4.3, 4.9 and 4.32 to match what was built.

Still not checked, and not claimed: a payment confirmed after its basket's holds had run out, which could sell one more than the shelf holds if someone else bought the last one in between. The holds are extended to cover the Checkout Session, so it shouldn't happen, but nothing re-checks stock at confirmation yet. Membership is next. The suite stands at 1057 tests, all passing.

### 29 December 2026: membership

There are two tiers to start with, loaded by a `seed_tiers` command run by hand like `seed_seats`, never by a migration. A Friend pays £30 a year and books 48 hours before general sale. A Premium Friend pays £60, books 72 hours ahead, gets 10% off tickets and 10% off food and drink, and has two free tickets each membership year. A tier can be taken off sale without deleting it, because past purchases point at it.

<img src="screenshots/membership/tiers-desktop.png" alt="The membership page for a visitor: the Friend and Premium Friend cards side by side, each with its price, priority booking hours, discounts and free tickets in a list, and a Log in to join button, then the line One payment a year. Membership never renews by itself">

A customer pays once a year through Stripe Checkout, the same way as a booking, and nothing renews by itself. Renewing early adds the year to the end of the current one, so nobody loses the days they've already paid for. I didn't allow changing tier part-way through a year, since it would mean working out a fair credit for the rest of the old tier. A member sees when theirs ends, can renew the tier they have, and is told they can change tier once it ends.

<img src="screenshots/membership/member-page-phone.png" alt="The membership page for a Premium Friend on a phone: You're a Premium Friend until 27 December 2027, the Friend card with the line You can change tier once yours ends, and the Premium Friend card with a Renew Premium Friend button" width="300"> <img src="screenshots/membership/email-phone.png" alt="The membership confirmation email: Thank you for joining, your Premium Friend membership is paid and runs until 27 December 2027, you paid £60.00, nothing more will be taken" width="300">

As with bookings, only Stripe's webhook makes a membership paid (4.13), and the confirmation email is queued and sent after the transaction commits. Writing the tests for what can go wrong turned up three cases. A purchase paid twice, for example from two Checkout pages left open, keeps the first payment and refunds the second. A customer who bought one tier in one tab and the other tier in another gets the second refunded and an email saying why, since they can only hold one. And a payment that arrived after the customer had deleted their account crashed the webhook, because the purchase no longer had a user. It's now refunded in full. Purchases that are started and never paid are cleared by the nightly job after a week.

A booking copies the member's tier and both discount percentages when the customer reaches the order check, the same way it copies prices (4.4), so a later change to a tier never changes a past booking. The discount comes off each ticket and each food line, rounded to the nearest penny with halves up. A free ticket makes the cheapest seat in the booking free, never a Companion seat, which is free already. The booking records that it used one, and the allowance counts the paid bookings that did within the current membership year. Every line on the order check shows what is actually being charged, with a sentence underneath saying which discount applied.

<img src="screenshots/membership/order-check-phone.png" alt="The order check for a Premium Friend: stalls seat 17, Adult, Free; seat 18, Adult, £8.10; two colas £5.40 and a salted popcorn £4.05 brought to the seats; Includes 1 of your free tickets; Prices include your Premium Friend discount, 10% off tickets, 10% off food and drink; total £17.55" width="300"> <img src="screenshots/membership/my-account-member-phone.png" alt="The Your account section of My bookings: You're a Premium Friend until 27 December 2027, with a link to the membership page, then Download my data and Delete my account" width="300">

I checked the sums on the order check by hand. Each Adult seat is £9.00, so one is free and the other is £8.10. Two colas at £3.00 come to £5.40, and the popcorn at £4.50 comes to £4.05, which makes £17.55.

My bookings now says whether the customer is a member and until when, or when it ended with a link to renew. The data download includes the membership, every purchase and any refund, and each booking's copied discount. The privacy page says how long membership records are kept. Six years after a membership ends, the nightly job removes the customer from it and keeps the payment record, the same rule as bookings.

A Manager can refund an unused membership from the customer's page within the withdrawal period, 14 days by default, read through `get_settings()`. Unused means no paid booking in that year has taken its discount, a free ticket or a seat before general sale. If one has, the refund is refused and the booking is named. It needs the `refund_membership` permission, which a data migration gives the Manager group, a reason is required, and the audit log records it. The tier comes off the account, or goes back to the previous year's if this one was a renewal. Front of House can see the memberships but not the refund form.

<img src="screenshots/membership/customer-page-desktop.png" alt="The staff customer page as a Manager: a Memberships table with Premium Friend, £60.00, bought 27 Dec 2026, runs until 27 Dec 2027, paid, then a box for why it's being refunded, the rule about 14 days and no booking having used it, and a Refund £60.00 to the card button">

<img src="screenshots/membership/customer-page-foh-desktop.png" alt="The same page as Front of House: the Memberships table with no refund form underneath it">

The membership page, the order check, My bookings and both versions of the customer page had no axe violations and no sideways scrolling at the widths shown. The email was checked by eye only, and axe's landmark rules don't apply to an email. Query counts went up by one on My bookings and the customer page, for the membership, and by two on the data download, and each test now holds the new number. I updated 4.2, 4.4, 4.9, 4.18, 4.21, 4.22 and 4.32 to match what was built, and added paying twice to journey 8.

Still not done, and not claimed: sales at the box office don't take a member's discount yet, which belongs with the till (4.14). If a member has two bookings open in two tabs with one free ticket left, both can use it. I've written that down in 4.4 and left it, because the cost is one ticket and closing it would mean deciding what to do with a payment already taken at the lower price. A refund for part of a membership is left to the Stripe dashboard. Gift vouchers (4.26) are still to come in this phase. The fee and net from Stripe aren't stored on a membership purchase as they are on a booking. A real payment for a membership through Stripe's test mode waits for the other end-to-end payment checks. The suite stands at 1202 tests, all passing.

### 29 December 2026: spending a voucher

A customer can now spend a voucher on a booking (journey 5). Vouchers already existed, issued when staff approve a cancellation, but there was nowhere to use one. The order check has a voucher code field. The code is kept on the pending booking, so it survives going back to change seats, and it can be taken off again. Case, spaces and dashes don't matter, since a code is often read off an email or over the phone. A code that can't be used says why under the field, which is marked invalid, and keeps what was typed: no such code, nothing left on it, expired (with the date), or a bought voucher that hasn't been paid for. Entering codes is limited to ten tries every ten minutes, so a code can't be found by guessing.

<img src="screenshots/vouchers/code-refused-phone.png" alt="The order check on a phone with abcd efgh jkmn in the voucher code box, marked invalid, and the message There's no voucher with that code. Check it and try again" width="300"> <img src="screenshots/vouchers/part-voucher-phone.png" alt="The order check for a Premium Friend: one seat free and one at £8.10, Total £8.10, Voucher Q9ZP-G437-R7BV £5.00 off, nothing left on it after this booking, a Remove voucher button, To pay by card £3.10 and Pay £3.10" width="300">

The voucher comes off after any membership discount and free ticket (4.10), up to its balance, and the card pays the rest. The order check shows the total, what the voucher takes, what will be left on it and what's to pay by card, and the Pay button shows that amount. Stripe won't take a card payment under 30p, which the design hadn't allowed for, so where a voucher would leave between 1p and 29p to pay, it takes a little less and keeps the difference.

<img src="screenshots/vouchers/part-voucher-desktop.png" alt="The same order check on a desktop, with the voucher line between the total and the amount to pay by card">

Nothing comes off the balance until payment is confirmed (4.13). Pressing Pay looks the voucher up again, and one that has expired or been used up since it was entered comes off the booking, with the reason and the new total, before anything is charged. When the payment is confirmed, the voucher is locked and the booking takes its total less what the card paid, up to the balance left, all in the same transaction that sells the seats. A payment reported twice takes it once. If the same code was used in two checkouts at once, the known gap in 4.13, the second booking takes only what's left, so a balance never goes below zero. A voucher that expired during the 30 minutes on Stripe's page is still taken, because it was good when the customer pressed Pay and the card paid only the rest.

When the voucher covers everything, the button says Confirm booking, the test card warning goes, and the booking is confirmed straight away without Stripe, recorded as £0 charged. That also fixed a gap from membership: a booking made entirely of free tickets would have asked Stripe for £0, which Stripe refuses. The confirmation page, My bookings and the confirmation email all show what the voucher paid and what the card paid, from the amounts stored at confirmation, and the data download includes the code and the amount for each booking.

<img src="screenshots/vouchers/whole-voucher-phone.png" alt="The order check with a £10 voucher on an £8.10 booking: Voucher £8.10 off, £1.90 left on it after this booking, To pay £0.00 and a Confirm booking button, with no test card warning" width="300"> <img src="screenshots/vouchers/paid-by-voucher-phone.png" alt="Booking confirmed for the same booking: the seats, then Paid by voucher £8.10 and Total paid £8.10" width="300">

Three faults turned up while building it. After a refused code, the order check's log in and register links sent the customer back to the voucher form's address instead of the order check, because they used the current page's path. They now always point at the order check. And a first version of the voucher line borrowed the total's large style, which wrapped "£8.10 off" onto two lines on a phone and put the sum out of order. The voucher is now an ordinary price line, with the total before it and the amount to pay after it. The third I only found while checking this entry. A cancelled booking's voucher was worth what the card had paid, so a booking paid partly by voucher would have been cancelled for a smaller voucher, and one paid in full by voucher for nothing. It's now what was paid by card and voucher together, less any fee, in the voucher issued, on the customer's request page and in the staff queue, with a test for each. Two smaller gaps followed from it. The staff cancellation queue and the customer page showed only what the card paid, so they now give the total and how much of it was voucher. The open disputes list still shows the card payment alone, since that's what the bank is questioning. And a voucher that expired or was used up while the order check was open showed as taking nothing until Pay was pressed. The order check now takes it off as it loads and gives the reason under the voucher field, and the same check still runs at Pay.

I checked each state shown here in Chromium: no axe violations and no sideways scrolling at 390 pixels, and at 1280 for the part-voucher order check. The email was checked by eye. 4.10, 4.13 and 4.29 now describe what was built, and the known issue in the testing doc says what happens in the race.

Still not done, and not claimed: putting the voucher part of a refund back on the voucher. The only refunds of a booking so far are for a payment that arrived after the seats had gone, where the voucher was never spent, and for a second payment, where the booking keeps it. Staff refunds of a paid booking come later in this block, with partial refunds and cancelling a whole screening, and the voucher part goes with them. A real Stripe test payment with a voucher waits for the other end-to-end payment checks, and buying a gift voucher is still to come. The suite stands at 1250 tests, all passing.

### 30 December 2026: a booking matches what was paid

Going back over the payment code after vouchers, I found three ways a confirmed booking could differ from what the customer had paid for. First, an old Checkout page could still confirm a basket that had changed since. A customer who pressed Pay, went back and changed their tickets or food got a new session, but if they then paid on the old one in another tab, the webhook found the booking by its reference and confirmed whatever was in it now. Second, confirmation priced the seats again from the current ticket prices, so a price change made while the customer was on Stripe's page changed the sale and what came off their voucher. Third, the gaps I'd written down for vouchers and the member's free ticket: two checkouts open at once could both count on the same balance or the same free ticket.

I fixed all three from one rule: a confirmed booking must match the order and the amount that were authorised for payment. Pressing Pay now fixes the transaction. Each held seat keeps the price the session charges, the booking stores that session's amount, and it also stores a fingerprint of the basket: each seat with its ticket type and price, the food as charged and how it's handed over, the infants and the voucher. Confirmation sells the seats at the prices fixed at Pay, never at today's prices. A payment confirms the booking only if it's for the booking's current session, for that amount, and the basket still gives the same fingerprint. Anything else is refunded automatically with its own reason, and the booking stays pending so the customer can pay for what's in the basket now. A booking that has lost seats still takes the late payment refund from Phase 3, since that case already had an answer.

The session and amount checks came first, and a test then showed they weren't enough. Swapping a ticket for one at the same price, or changing the food without changing the total, kept both the session and the amount the same, so the old payment would still have confirmed the new basket. That gap is why the fingerprint exists. Pressing Pay again now expires the old session through the payments module whenever the basket or total has changed, so Stripe stops taking money on it at all, and a session that's already closed doesn't get in the way. Writing that turned up a bug of my own from earlier in the branch. Pay reused an open session for the same total without storing the new fingerprint, so a same-price swap followed by a payment would have been refunded instead of confirmed. Two tests now cover it, and both the reuse and the expiry follow the fingerprint.

The voucher and the free ticket are now reserved when Pay is pressed, not when payment arrives. Pay locks the voucher, works out what it can take after what other live checkouts have reserved, and stores that share on the booking, and confirmation takes exactly that share. Pay also locks the member's profile, so two tabs can't both see one free ticket left. A reservation lasts as long as its seats are held, and lapses with them. Each race has a test with two checkouts that failed on the old code. For the free ticket, the second checkout was charged the same as the first, as if the free ticket were still unused:

```text
AssertionError: Lists differ: [810, 810] != [810, 1395]
```

And for prices fixed at Pay, an Adult ticket raised from £9.50 to £12.00 while the customer was paying was sold at the new price:

```text
AssertionError: Lists differ: [750, 1200] != [750, 950]
```

A refund for a basket that changed after Pay is listed on the needs-attention page with the second payments, under the heading Payments refunded automatically, with a column giving the reason for each. The customer hasn't got a booking for that payment, so they may well get in touch. 4.2, 4.4, 4.8, 4.13 and 4.32 describe what was built, and the [failure modes table](testing.md#failure-modes) has a named test for each new case.

Still not done, and not claimed: two edges are left on vouchers, both in the testing doc's known issues. A payment that arrives after its voucher reservation has lapsed, and another checkout has spent the balance, takes only what's left, so the booking is underpaid by the difference rather than the voucher going below zero. And a code that other checkouts have fully reserved shows as £0.00 off, without saying why. The needs-attention screenshots from 20 December show the old heading and will be retaken at the next manual pass ([row M32](testing.md#m32)). The suite, run in two halves:

```text
Ran 596 tests in 293.585s
OK
Ran 674 tests in 189.235s
OK
```

That's 1270 tests, all passing.

### 30 December 2026: promo codes

A promo code takes money off tickets, never food and drink (4.4, journey 5). A code can be a percentage or a fixed amount off each ticket, and can be limited by dates, uses in all and per customer, one film or one showing, some ticket types, some days of the week, or to members. Each limit has its own refusal in plain words, such as "That code has expired" or "That code is only for Monday and Tuesday showings", and the code is entered on the order check, just above the voucher.

<img src="screenshots/promo-codes/checkout-refused-phone.png" alt="The order check on a phone for The Lighthouse Keeper, an Adult at £11.00 and a Child at £7.50, with oldcode typed in the Promo code field and the error That code has expired under it, and a total of £18.50" width="300"> <img src="screenshots/promo-codes/checkout-promo-phone.png" alt="The same order check with SPRING applied: the Adult now £8.25 and the Child £5.62, a line reading Promo code SPRING, £4.63 off tickets, a Remove promo code button, and a total of £13.87" width="300">

Promo codes and membership don't stack (4.10). Each ticket is priced both ways, with the member's discount or free ticket and with the code, and gets whichever is lower, so a member with 10% off who enters a 5% code keeps the 10% and the code takes nothing. A discount is worked out per ticket and rounded half up, which is why 25% off a £7.50 Child ticket comes to £5.62. A fixed amount never takes a ticket below £0, and a code for Child tickets is only refused when there are no Child tickets in the basket.

Counting uses was the part I got wrong first. My first version counted every pending booking with the code, so a customer who typed the last use of a code into the order check and then wandered off blocked everyone else until their hold ran out. Now entering a code reserves nothing. Pay reserves it, inside the same locked transaction that fixes the prices, so of two customers who both entered the last use, the first to press Pay gets it and the second is told the code has been used up and sees the full price before paying. A use counts from Pay for as long as the booking holds its seats, and stays counted once it's paid, and the count is always worked out from bookings, never kept as a number. The code is checked again each time the order check is shown and at Pay, so a code that stops applying comes off with its reason instead of quietly failing.

The discount is stored on the booking at Pay, and the confirmation page, My bookings, the confirmation email and the data download all read that stored amount.

<img src="screenshots/promo-codes/confirmed-phone.png" alt="A confirmed booking for Small Hours on a phone: two seats at £8.25 and £5.62, a line reading Promo code SPRING, £4.63 off tickets, and Total paid £13.87" width="300">

Managers add, change and switch off codes on their own staff page. Each change goes through one function that saves the code and writes an audit entry with the reason, and codes aren't in the Django admin, so there's no way round the log. A code that takes 100% off is allowed, and each booking it makes free is logged against the booking under the system user. Front of House can't open the page and don't see the link.

<img src="screenshots/promo-codes/staff-list-desktop.png" alt="The Promo codes staff page on a desktop: an Add a promo code button and a table of five codes with what each takes off, when it runs, what it's limited to, how often it's been used, its status and a Change link. OLDCODE, which ran to 30 Nov 2026, shows Ended, PREVIEW shows Switched off and SPRING shows 1 of 200 used">

<img src="screenshots/promo-codes/add-errors-phone.png" alt="The Add a promo code form on a phone after a bad submission: under Code, There's already a code called SPRING, under Amount, Enter an amount of 1 or more, and under Why (kept in the audit log), Say why, so the log explains it later" width="300"> <img src="screenshots/promo-codes/staff-list-phone.png" alt="The Promo codes staff page on a phone, with the table scrolling sideways inside its own box" width="300">

Two faults turned up in the browser. The staff list said "On" for a code past its end date, because it only read the on and off switch, while a customer typing that code was told it had expired. The status now says Ended, or when a code starts, using the same date checks as the code itself. The other was spacing: LooseLeaf's fieldset sets its margin to 0 in a layer that wins over the flow spacing, so the groups of radio buttons and checkboxes on the form sat right against the field above. One rule in the project's own stylesheet puts the gap back without editing the library. The food step's "How would you like it?" group gets the same gap.

I checked the staff list at 390 and 1280 pixels, the form with its errors, the order check with a refused and an applied code, and the confirmation, all at 390 except the desktop list, in Chromium: no axe violations and no sideways scrolling of the page. On a phone the seven-column table scrolls inside its own box, like the Food and drink table. 4.4 and 4.29 describe what was built, and the [failure modes table](testing.md#failure-modes) has rows for two checkouts on the last use and a code that stops applying before Pay.

Still not done, and not claimed: a code entered at the box office, which comes with in-venue booking. The suite, run in two halves:

```text
Ran 615 tests in 477.996s
OK
Ran 745 tests in 349.318s
OK
```

That's 1360 tests, all passing, 70 of them in `membership/tests/test_promo_codes.py`.

### To be completed during development

</details>

## Phase 5: Priority booking and venue features

<details>
<summary>Phase 5</summary>

Planned scope: priority booking logic and the greyed-out listing state (4.18); the `venue` app (`EnquiryRequest`, `VenueSettings`, private hire and screening visibility per 4.19, 4.23); and the static pages (About, Accessibility policy, Membership terms).

### 29 December 2026: priority booking

I built priority booking on the membership branch, since it's what a Friend pays for and needed the tiers to test against. A screening goes on general sale at its `public_onsale_at`, and a current member can book that many of their tier's priority hours sooner. A screening with no on-sale time is for members only.

That last rule clashed with the data already there. Every existing screening had no on-sale time, so the moment the rule went in, nothing was bookable except by members. I changed the field to default to now, so a new screening is on sale unless staff set a later time, and a data migration gave every existing screening the time it ran. Leaving the field blank still means members only, but it now has to be chosen. I changed 4.18 to match.

When a customer can't book yet, the seat page says when they can, in words, instead of showing the map, with a link to the membership page. Hiding the map isn't the protection: choosing tickets for that screening is refused on the server as well, and a test posts straight to it.

<img src="screenshots/priority-booking/seats-visitor-phone.png" alt="The seat page for The Paper Moon before it's open: a note saying Friends can book from Thursday 31 December at 09:00, open to all from Saturday 2 January at 09:00, and a See membership link, where the seat map would be" width="300"> <img src="screenshots/priority-booking/listing-visitor-phone.png" alt="What's on for Sunday 3 January on a phone: The Paper Moon with its 19:30 showtime in a dashed box reading Friends from Thu 31 Dec 09:00" width="300">

On What's on and the film page, a showtime that isn't open to this customer yet has a dashed border instead of a solid one, and says in words when it opens: "Friends only", "Friends from" a time, or "Open to all" a time once Friends can already book. The border isn't the only signal, since colour and line style alone wouldn't meet 1.4.1. It still links, to the membership page rather than the seats, and the film page adds a See membership link. The "Friends from" time uses the shortest priority of any tier on sale, so it's the time every member can book. The tiers are looked up once for the whole page, however many screenings it lists.

<img src="screenshots/priority-booking/listing-visitor-desktop.png" alt="What's on on a desktop with the same dashed showtime reading Friends from Thu 31 Dec 09:00">

<img src="screenshots/priority-booking/film-visitor-desktop.png" alt="The film page for The Paper Moon: the 19:30 showtime in a dashed box with Standard, Screen 1, then Friends from Thu 31 Dec 09:00 and a See membership link">

The seat page only looks up the customer's tier when the screening isn't on general sale, so its query count stays the same for everyone once it is. The pages above had no axe violations and no sideways scrolling, at 390 and 1280 pixels for a visitor and at 390 for a logged-in Premium Friend.

The screenshots showed a fault the tests hadn't. A Premium Friend can book 72 hours ahead, which for this screening is Wednesday 30 December at 09:00. But the label and the seat page told them the Friend time, Thursday at 09:00, a day late, because both used the shortest priority of any tier. A member still waiting is now given their own tier's time, and visitors and non-members still see the earliest time any member can book. Two new tests cover it, and on the scratch copy the seat page now says Wednesday.

Still to come in this phase: the `venue` app's enquiries and private hire, and the static pages. The suite stands at 1202 tests, all passing.

### To be completed during development

</details>

## Phase 6: In-venue and staff tooling

<details>
<summary>Phase 6</summary>

Planned scope: staff-assisted card-in-person bookings (4.14) and check-in at the door (4.2); the `staff` app (audit log, refunds, customer cancellation requests, sales dashboard per 4.9 and 4.22); the permission groups and the separate `/staff/` login (4.9, 4.12). This is last among the functional work because it depends on bookings, payments and discounts already existing.

### 20 December 2026: the staff area and my account

I brought this part of the phase forward, because the site could take a booking but nobody at the venue could do anything with one. In-venue booking, the sales dashboard and staff refunds are still to come.

The staff area has its own login at `/staff/`, and no customer page links to it. What someone can do there depends on permissions, one for each sensitive action, and never on a role name (4.9). A venue starts with two groups, Front of House and Manager, and can change what each one holds. Those actions write an audit entry with who did it and why, in the same step as the change, so the log can't be skipped.

<img src="screenshots/attention/staff-home-badge.png" alt="The staff home on a phone: links to check-in, screenings and guest lists, customer accounts, needs attention with a count of 6, cancellation requests, pausing online sales, venue settings and the admin" width="300"> <img src="screenshots/staff-area/check-in.png" alt="Check-in on a phone: the booking found by its reference, with the film, seats, ticket types, one under 2, and a button reading Check in 3 seats and 1 infant" width="300">

Check-in is laid out for a phone, since it's used at the door. It finds a booking by reference or by part of an email address, and forgives small letters, spaces and a missing RGL. I left out matching look-alike characters, because a reference never contains 0, O, 1, I or L. If one of those is typed, the page says so. The guest list covers the evening when the site is down: it prints without the menu and footer, and downloads as a spreadsheet.

<img src="screenshots/staff-area/guest-list.png" alt="A screening's guest list: four bookings, nine seats, one checked in, with each customer's seats and any proof to bring">

A customer asks for a cancellation from My bookings, up to 24 hours before the start unless the venue sets another limit. Staff approve or decline it with a note the customer is sent. Approving releases the seats at once and issues a voucher that lasts a year, and both the customer's page and the staff one say so before anyone presses a button.

<img src="screenshots/my-account/request-cancellation.png" alt="Request a cancellation on a phone: the booking, what happens next with a voucher for £16.50, an optional reason, Send request and Keep my booking" width="300"> <img src="screenshots/my-account/my-bookings.png" alt="My bookings on a phone: three confirmed bookings, a cancelled one with its voucher code, and links to download data or delete the account" width="300">

<img src="screenshots/staff-area/cancellation-requests.png" alt="The staff queue: one request waiting with its reason, a note box, Approve, issue voucher and Decline, and a table of recent decisions">

Whoever is on shift can pause online sales if something breaks, and has to say why. It has its own permission, so pausing doesn't mean being able to change prices. While sales are paused nobody can start a booking, but one already waiting for payment can still be paid for.

<img src="screenshots/staff-area/online-sales-paused.png" alt="The staff page while sales are paused, saying what customers can still do, with a reason box and Resume online sales" width="300"> <img src="screenshots/booking/sales-paused.png" alt="What a customer sees: online sales are paused for now, with the box office number" width="300">

The privacy page says what the site keeps, who else handles it and for how long (4.30). I didn't want it to promise anything the code doesn't do, so it stayed off `main` until the scheduled job enforced every period on it. A customer can download everything held about them, or delete their account. Deleting it keeps the bookings as sales figures, with no customer attached.

<img src="screenshots/my-account/delete-account.png" alt="Delete my account on a phone: what goes, what stays, a link to download the data first, and a password box" width="300">

Taking these pictures found more than the tests had. I measured every page at 320, 390 and 1280 pixels wide, and two staff pages scrolled sideways on a phone. My earlier fix for the same fault on the needs-attention page turned out to be wrong as well: I'd put all five scrolling wrappers around the first table, so the page stopped scrolling and looked right while four of its tables sat in the wrong section. A test now checks every table in every template. The staff page for pausing sales also said customers could still look at seats, which they can't, and I only noticed when I had pictures of both pages.

Running the dependency check again for the testing doc found 11 known vulnerabilities in Django 6.1.2, all published since the check on 24 November. The update to 6.1.4 went out the same day. I'd been treating that check as done once it passed, and it needs running again before every release.

The suite stands at 804 tests, all passing.

### 30 December 2026: refunding a cancellation to the card

A customer who asks to cancel gets a voucher when staff approve it (4.22). A card refund instead is the exception, for a Manager, and until now there was no way to make one. Each waiting request on the cancellation queue now has a Refund to card button beside Decline, for staff holding `refund_booking`, which is Managers by default. It uses the same note to the customer as approving and declining. Front of House see the queue as before, without the button, and a request they send to its address is refused.

<img src="screenshots/refunds/queue-manager-phone.png" alt="The cancellation queue on a phone as a Manager: a request for The Lighthouse Keeper, £18.50 paid with £8.50 of it by voucher, If approved: voucher for £18.50, If refunded: £10.00 back to the card and £8.50 back on their voucher, with no fee, then Approve, issue voucher, Refund £10.00 to card and Decline" width="300"> <img src="screenshots/refunds/queue-front-of-house-phone.png" alt="The same queue as Front of House: the same requests with only Approve, issue voucher and Decline, and no If refunded line" width="300">

What the card paid goes back in full. The cancellation fee is only ever taken off a voucher, and a refund is already a Manager's decision, so a refund takes no fee. The seats go back on sale at once, the booking becomes refunded, and the refund is logged under the Manager with their note. The customer is emailed what goes back where.

A booking paid partly with a voucher is refunded in two parts (journey 15, "Part-paid by voucher"). The card share goes back to the card through Stripe, and the voucher share goes back on the voucher, or on a new voucher if that one has expired. A booking the voucher paid for in full sends nothing to Stripe. A voucher that staff have deactivated still gets its share back but stays deactivated, so the refund doesn't quietly undo their decision.

<img src="screenshots/refunds/refunded-phone.png" alt="After refunding: Done, Refunded RGL-PRZJS: £10.00 goes back to the card and £8.50 is back on their voucher. One request is left waiting, and Recent decisions shows the refund with the note" width="300"> <img src="screenshots/refunds/refund-email.png" alt="The refund email: Your refund is on its way, the screening and reference, We're refunding £10.00 to the card you paid with, card refunds usually take 5 to 10 working days, the £8.50 paid by voucher has gone back on the voucher with its code, and the staff note" width="300">

Some bookings can't be refunded through the site. One paid at the venue went through its own card terminal, and one marked paid by hand has no Stripe payment behind it. For those, the button isn't offered, and a refund sent anyway is refused with nothing changed and a message to use the terminal or issue a voucher.

<img src="screenshots/refunds/queue-manager-desktop.png" alt="The cancellation queue on a desktop as a Manager, with the staff menu down the side and the three buttons in a row under each request">

One fault turned up in the browser. On the request paid partly by voucher, the button said "Refund £10.00 to card" and nothing else, so it read as though the customer would get £10.00 back out of £18.50. Staff who can refund now see an "If refunded" line under "If approved", saying what goes back to the card, what goes back on the voucher, that there's no fee and that the seats are released. It has a test for each wording.

I checked the queue as a Manager and as Front of House at 390 and 1280 pixels, and after a refund at 390, in Chromium: no axe violations and no sideways scrolling. My first desktop screenshot turned out to be the login's "Too many attempts" page, because the screenshot script had logged in too often, so the script now stops if it isn't on the queue. The email was checked by eye. 4.13 and 4.22 describe what was built, and the [failure modes table](testing.md#failure-modes) has a row for a refund the site can't make.

Still not done, and not claimed: staff cancelling or refunding any booking at any time, not only one the customer asked about, which needs a staff page for a single booking. The goodwill refund after a screening, refunding part of a booking and moving a booking's seats come with it. A refund through Stripe's real test mode waits for the other end-to-end payment checks. The suite, run in two halves:

```text
Ran 615 tests in 467.138s
OK
Ran 674 tests in 303.721s
OK
```

That's 1289 tests, all passing.

### 30 December 2026: reports

The staff home had a sales overview, but nothing a manager could use to check the money or see how a film did. The Reports page covers a date range, the last 30 days unless another is chosen, and sits behind the same `view_sales_dashboard` permission, so Managers see it and Front of House don't (4.9, 4.28). Every figure is worked out from the bookings, refunds and memberships themselves when the page loads. None of it is stored, so it can't drift from what was sold.

<img src="screenshots/reports/reports-desktop.png" alt="The Reports page on a desktop for 1 to 30 December 2026: From and To dates, Show the reports, a Download as Excel link, then Takings by day, week and month, Tickets by type, Food and drink, Discounts and vouchers, Reconciliation by day with Stripe fees and net, Refunds and disputes, Payment cost by month, order size and payment method, Attendance and Occupancy per screening, film and day">

The page holds these reports:

- Takings by day, week and month, by the day each booking was paid, including bookings refunded since. A refund is counted on its own date instead, so a refund in January doesn't change December's takings.
- Tickets sold by type, and the top-selling food and drink, at the prices they were sold for.
- Discounts and vouchers. Promo code discounts and voucher payments are stored on each booking, so they're shown in pounds. A member's ticket discount isn't stored as an amount, because a ticket keeps only the price it sold for, so those bookings are counted instead. I chose not to change the data model for one report line.
- Reconciliation by day, to check against Stripe: card takings, vouchers, Stripe fees and the net, with refunds, refunds of second payments, memberships and disputes underneath. A test checks that its totals equal the bookings it covers.
- Payment cost, the share Stripe kept, by month, by order size and by payment method.
- Attendance and no-shows, and occupancy against the seats each screening could sell, per screening, film and day. A closed circle comes off the seats, so a showing with only the stalls open counts against 30 seats in the pictures, not 40.

The whole page downloads as an Excel workbook with a sheet per report, written with openpyxl, which the README credits. Each sheet is built by the same function as its section of the page, and money is written as numbers in pounds, so the cells can be added up. The tests open the file and read every sheet back.

The browser found a fault the tests hadn't. axe flagged nine landmarks on the page that shared a name. Each section was labelled by its heading, and the scrolling table inside it was labelled by the same heading, while "By day", "By film" and "By month" were each used as a caption more than once. A screen reader's list of landmarks couldn't tell them apart. The sections no longer carry a label, and each caption names its report, such as "Attendance by film". I tried hidden text first, but an existing test rules that out inside a table, because it widens the page on a phone. A new test checks that no two table regions on a full page share a name.

<img src="screenshots/reports/reports-range-error-phone.png" alt="The Reports page on a phone with From 24/12/2026 and To 01/12/2026, the To field outlined in red and the error The end has to be on or after the start" width="300">

The page on a phone is [one long picture](screenshots/reports/reports-phone.png). Wide tables scroll inside their own boxes, as on the other staff pages. I checked it at 390 and 1280 pixels, and the range error at 390, in Chromium, on a database seeded with five December screenings and eleven bookings: no axe violations once the names were fixed, and no sideways scrolling of the page.

One commit in this work went in with the suite failing. The takings tables share a template, so the label's id came from a variable, and the test that checks every table's scrolling wrapper only accepted a written-out id. The next commit widened that test and says which commit it fixes. Since then I only commit once the whole suite has passed.

Still not done, and not claimed: the plain CSV ledger for an accountant, one row per ticket, food line and refund, which 4.28 describes but marks as not built. The suite, run in two halves:

```text
Ran 615 tests in 497.945s
OK
Ran 791 tests in 411.943s
OK
```

That's 1406 tests, all passing, 46 of them in `staff/tests/test_reports.py`.

### 31 December 2026: taking a booking at the till

Someone who walks up to the box office can now be sold a ticket by a member of staff on "Take a booking", behind the `create_in_venue_booking` permission (journey 14; architecture 4.14). The till has its own pages under `/staff/`, but every step calls the same services as the online booking: the seat map, the basket rules, the holds, the prices, member discounts, promo codes, vouchers, food and drink, and the one function that confirms a booking. 4.14 explains why one booking system gets two interfaces.

A sale goes: choose the screening, choose seats, choose a ticket type for each seat and any infants, then the order summary. From the summary staff can add food and drink, attach a member's account by email for their discount, take a promo code or a voucher, change the seats or tickets, or cancel the sale. Once the card terminal has approved the payment, "Card payment taken" confirms the booking as `card_in_person`, records who took it, and calls nothing at Stripe. Pressing it twice changes nothing. A walk-up sale sends no email, and a member's confirmation goes to their account's address.

<img src="screenshots/till/till-summary-complete-desktop.png" alt="The till's order summary on a desktop for Small Hours: two stalls seats, Adult and Child, two Colas and a salted popcorn brought to the seats, total £23.05, the member jo@example.com attached with 10% off tickets, promo code SPRING taking £3.40 off, a voucher field, and the buttons Card payment taken and Cancel this sale">

The till sells a screening until its advertised start plus the trailer time, 20 minutes by default, so someone arriving during the adverts can still buy. It ignores the online cut-off and a pause on online sales, and says so at the top of the list. Food and drink closes at the same 90 minutes before the start as online, and after that the summary says so and staff sell food over the bar.

<img src="screenshots/till/till-summary-food-closed-desktop.png" alt="The till's order summary for The Lighthouse Keeper, starting in 40 minutes, saying food and drink orders closed 90 minutes before the start">

#### The screening list on a phone

The first screenshots showed the list of screenings as a table, which on a phone scrolled sideways inside its box, as the other staff tables do. For the guest lists and the reports that's right, because staff compare rows. At the till it isn't: staff are choosing one screening to start a sale, and the seats left and online status were the columns pushed out of view. I measured four layouts at 320, 390, 768 and 1280 pixels in Chromium, on seven screenings including three long or unbroken film titles:

| Layout | Phone (320 and 390) | 768 and 1280 | Trade-off |
| ------ | ------------------- | ------------ | --------- |
| A: the table as it was | The table scrolls 410px at 320 and 343px at 390, with 28 of 42 cells out of view at 320. Page about 860px tall | Fits | Shortest page, but the seats left and online status are off screen |
| B: day and time merged into one column | Still scrolls, 394px at 320 and 327px at 390, with 28 of 35 cells out of view | Fits | One column less doesn't solve it |
| D: a list with a gold button on each screening | No scrolling. Page about 1800px tall | Table | Everything visible, but a long page and a second tab stop per screening |
| D2: a list grouped by day, each screening one link | No scrolling. Page 1507px at 320 and 1461px at 390 | Table | Everything visible, one tab stop per screening |

<img src="screenshots/till/layout-A-390.png" alt="Layout A at 390 pixels: the table with Day, Time and Film columns, film titles cut off at the right edge and the seats and online columns out of view" width="300"> <img src="screenshots/till/layout-B-390.png" alt="Layout B at 390 pixels: the table with day and time merged, still cut off at the right" width="300"> <img src="screenshots/till/layout-D-390.png" alt="Layout D at 390 pixels: each screening as a card with a large gold button" width="300">

I chose D2. Below 40rem the table gives way to a list with a heading for each day. Each screening is one link with the time in bold, the screen, the film as an underlined title, and the seats left and online status underneath, with a chevron showing it leads on. Seven screenings are seven tab stops on a phone, and eight on a wider screen, the table's scrolling region plus its seven links. The link's name reads like "Thursday 31 December, 15:48, Screen 1. The Lighthouse Keeper. 155 seats left. Online closed.", so two showings of one film can be told apart in a screen reader's list of links. Both versions come from the same rows and only one is shown, and a test checks there are no repeated IDs. Long titles wrap rather than widen the page. No other staff table changes.

<img src="screenshots/till/till-screenings-phone.png" alt="Take a booking on a phone: screenings grouped under Thursday 31 December, Friday 1 January and Saturday 2 January, each with its time and screen, the film title underlined, and seats left and online status, including a three-line film title and a Private badge" width="300"> <img src="screenshots/till/till-screenings-desktop.png" alt="Take a booking on a desktop: a table with Day, Time, Film, Screen, Seats left and Online sales columns">

#### Words for staff

The shared rules were written for customers, so at the till they told staff to call the box office about a large group, or asked them to collect food from the bar. Rather than copy the rules, each refusal from the basket, food and promo code rules now carries a short code beside the customer's message, and the till has its own words for the few that read wrongly. Anything without its own wording shows the customer's message. The food form was also copied in both food views, so it's now one function, and each view keeps its own permission, page and next step.

<img src="screenshots/till/till-food-error-phone.png" alt="The till's food and drink page on a phone with 11 Colas entered and the problem A booking can have up to 10 of each item" width="300"> <img src="screenshots/till/till-member-error-phone.png" alt="The till's order summary on a phone with the member discount email field showing an error that no customer account uses that address" width="300">

The rest of a phone sale: [seats](screenshots/till/till-seats-phone.png), [tickets](screenshots/till/till-tickets-phone.png), [the summary](screenshots/till/till-summary-complete-phone.png) and [the sale taken](screenshots/till/till-paid-phone.png). I checked every till page at 390 and 1280 pixels in Chromium on a seeded database: no axe violations and no sideways scrolling of the page.

One fault was fixed along the way: a member's free ticket showed as £0.00 on the till's summary, where the online checkout says Free. A later commit fixed it with a test.

Not done, and not claimed: complimentary tickets, which 4.14 lists, are left out of the till for now. The seats left on the list cost one query per screening, which is fine for a week's programme. The way food reaches the customer is still labelled "Brought to your seats" on the till, the same label as online. The suite, run in two halves at `b0dae9c`:

```text
Ran 720 tests in 383.402s
OK
Ran 923 tests in 301.701s
OK
```

That's 1643 tests, all passing, 100 of them in `bookings/tests/test_till.py`.

### 1 January 2027: the venue settings page

The venue settings were going to be edited in the Django admin, with only changes to the cancellation cutoff and the voucher limits logged. That left most of them changeable with no name or reason against the change, unlike every other sensitive staff action. They now have their own page, Venue settings, behind `manage_venue_settings`, which Managers hold and Front of House don't (4.9, 4.23). I amended 4.23 to match before building it.

<img src="screenshots/venue-settings/settings-desktop.png" alt="The Venue settings page on a desktop: a note that changes apply from now on and are logged, then five groups, Booking, Cancellations and refunds, Gift vouchers, Food and drink, and Venue details, each field with its value and a one-line explanation, a line saying online sales are on with a link to their own page, a reason field and Save settings">

The page follows wireframe 17: the settings in five groups, each with its value and a line saying what it does and in what unit. Saving needs a reason. One service function, `change_venue_settings`, locks the row, saves what changed and writes one `setting_changed` audit entry with every old and new value, so two Managers saving at once are logged one after the other. Saving the page above with three changes logged this:

```text
Seat hold length: 10 minutes to 12 minutes; Cancellation fee: £0.00 to £1.50; Opening hours: blank to "Daily 10:00 to 23:00". Reason: Longer holds for the festival weekend
```

<img src="screenshots/venue-settings/settings-saved-desktop.png" alt="The Venue settings page after saving, with the message Saved: seat hold length, cancellation fee and opening hours">

I changed four things from the wireframe. It said online sales close "minutes after the listed start", where the model and 4.23 mean minutes before. It showed seat delivery as a box for 1 or 0, which is now a checkbox. It left out the address and the most tickets in one booking, which are both settings, so they're on the page. And it had no reason field, though every other sensitive staff action asks for one, so there's one above Save. Pausing online sales stays on its own page, which Front of House can use in an emergency, and the settings page links to it.

Two settings could break booking if set wrongly, so the model now refuses them. A hold has to last from 1 to 30 minutes: past 30 the one extension at Pay couldn't cover a whole Stripe Checkout session (4.8), and 0 would let seats go at once. And a booking has to be able to have at least one ticket. The cancellation fee is typed in pounds and pence and stored in pence, and each number gets a plain message when it's missing or out of range.

<img src="screenshots/venue-settings/settings-errors-phone.png" alt="The Venue settings page on a phone after saving a 31-minute hold, a largest gift voucher of £5 and no reason: each field outlined in red with its message, A hold lasts from 1 to 30 minutes, The largest gift voucher must be at least the smallest, and Say why, so the log explains it later" width="300">

The admin now only shows the settings, with a link to the page, so nothing can change them without the log. Managers can still open it to look.

<img src="screenshots/venue-settings/settings-admin-desktop.png" alt="The venue settings in the Django admin as a read-only view, starting with a link to change them on the venue settings page and ending with the online sales state and a link to its page">

The page on a phone is [one long picture](screenshots/venue-settings/settings-phone.png): the groups stack in one column. I checked it at 390 and 1280 pixels in Chromium, along with the error state and the admin view: no axe violations and no sideways scrolling. The screenshots showed one wrong line: the opening hours said they appear on the cancellation page, when the footer shows them too. A later commit fixed the wording with a test.

Not done: if two Managers save at the same moment and their changes together break a rule, such as one raising the smallest voucher while the other lowers the largest, the second is shown the problem above the form. That path has no test of its own. The suite, run in two halves at `9c62fa3`:

```text
Ran 720 tests in 524.851s
OK
Ran 944 tests in 448.249s
OK
```

That's 1664 tests, all passing, 19 of them in the two new files for the settings page and its service.

### 2 January 2027: cancelling a screening

A screening can fail at the last minute: a projector fault, a print that doesn't arrive. Until now the only way to deal with one was to cancel every booking by hand. A Manager holding `cancel_screening` can now cancel the whole screening from its guest list, with a reason that goes in the audit log and in every customer's email (journey 16; 4.11).

<img src="screenshots/cancel-screening/cancel-screening-desktop.png" alt="The Cancel this screening page for Small Hours, Thursday 7 January at 17:30, Screen 2: 2 bookings will be cancelled, and 1 was paid at the box office, refund those at the card terminal; everyone who booked online gets an email asking them to choose a refund or a voucher, and after 7 days their card is refunded; a reason field and a Cancel this screening button">

The page says what will happen before anything does. Cancelling marks the screening cancelled, then cancels each booking in its own transaction, with its seats released and a cancellation record saying why. One booking failing doesn't stop the rest, and running it again only picks up what is left, so a failure can be tried again from the summary. Seats someone is holding are let go, and a customer's own waiting cancellation request is closed by it.

Each customer who booked online is emailed a link to choose a refund to their card or a voucher for everything they paid. The choice is made once, and it's confirmed by email. Anyone who hasn't chosen after seven days is refunded to their card by the scheduled job, which is safe to run twice. A booking paid at the box office went through the venue's own card terminal, so the site can't refund it. Its customer is pointed to the box office, and staff see it in the summary.

<img src="screenshots/cancel-screening/screening-cancelled-desktop.png" alt="The Cancelled screening summary after cancelling: Done, the screening is cancelled; a table of each booking with its reference, customer, what was paid and what happens, one waiting for the customer to choose and refunded to the card on 9 January if they don't, and one paid at the venue to be refunded at the card terminal unless they choose a voucher">

Once the screening is cancelled, the guest list links to this summary instead. It shows every booking as waiting, refunded, given a voucher, left for the card terminal or free, with the refund date for one still waiting. One line reads oddly: a walk-up sale has no account, so "unless they choose a voucher" can only mean choosing at the box office. I've left that for the polish week.

I checked both pages at 1280 pixels in Chromium: no axe violations and no sideways scrolling. The tests are in `test_cancel_screening.py` (36) and `test_cancel_screening_pages.py` (17).

Not done: a booking made free with a complimentary ticket isn't a payment method of its own yet, so it shows as free rather than complimentary.

### 2 January 2027: refunding part of a booking

A Manager can now refund single tickets or food lines of a paid booking: one ticket of a party that went home, or the drinks that never came (journey 15, "Part refund"; 4.32). Each paid booking the site can refund has a Refund part link on the guest list.

<img src="screenshots/part-refunds/part-refund-chosen-desktop.png" alt="The Refund part of RGL-TNR94 page for The Lighthouse Keeper, Tuesday 5 January at 19:30: £30.00 is left to refund, each line goes back at the price it sold for, to the card first and then on the voucher, the customer is emailed, and a refunded ticket's seat goes back on sale; checkboxes for two tickets and two food lines with their prices, the child ticket at £7.50 and 2 Cola at £7.00 ticked, and the reason Child felt unwell and went home before the film started">

The page offers each line not yet refunded at the price it sold for. Each refunded line gets its own `Refund` row linked to its ticket or food line, and the database allows one refund per line that hasn't failed. Before the screening a refunded ticket's seat goes back on sale. After it, the refund is goodwill and the seat stays sold. A reason is needed, and it stays in the audit log rather than going to the customer.

<img src="screenshots/part-refunds/part-refund-errors-phone.png" alt="The same page on a phone after pressing Refund with nothing chosen and no reason: a Problem notice saying Choose a ticket or food line to refund, and the reason field outlined with Say why, so the log explains it later" width="300">

The hard part wasn't the page. Once a booking can be refunded in pieces, every other refund has to know what is already gone. Before this, a customer's cancellation, a Manager's refund and a cancelled screening each worked from what the booking first cost, so any of them after a part refund would have paid the same money twice. I put the sum in one place, `refund_balance`, which works it out from what the card and the voucher paid and the booking's `Refund` rows, never a stored figure. Money goes back to the card first and then on the voucher, so neither ever gets back more than it paid. On a booking of £40, £25 by card and £15 by voucher, a £10 refund goes to the card, a later £20 goes £15 to the card and £5 on the voucher, and £10 of voucher is left. Every other refund, the cancellation previews, the cancelled-screening emails and the summary now read that balance. The receipt and My bookings keep the totals first paid.

A booking becomes refunded once every ticket and food line on it has been refunded, not when the money runs out. A free ticket with £8 of food, the food refunded, is still a booking for a seat. A refunded food line counts as cancelled: it leaves the service list, and food that wasn't delivered goes back into stock. Delivered food stays counted as gone.

<img src="screenshots/part-refunds/guest-list-refunded-desktop.png" alt="The guest list after the refund: Done, Part of RGL-TNR94 has been refunded; the booking now shows one seat, its food reads 2 × Cola. Refunded and 1 × Salted popcorn, and a Refund part link under its reference; the walk-up booking above has no link">

The customer is emailed which lines were refunded and where the money went, and My bookings marks each refunded line in words.

<img src="screenshots/part-refunds/part-refund-email.png" alt="The part refund email: Part of your booking has been refunded, The Lighthouse Keeper, Tuesday 5 January at 19:30, booking reference RGL-TNR94; Refunded: Stalls, row F, seat 6, Child: £7.50 and 2 × Cola: £7.00; We're refunding £14.50 to the card you paid with; The rest of your booking stands" width="400">

<img src="screenshots/part-refunds/my-bookings-refunded-phone.png" alt="My bookings on a phone: The Lighthouse Keeper, confirmed, with Stalls, row F, seat 6, Child. Refunded at £7.50 and 2 × Cola. Refunded at £7.00, the other seat and the popcorn unmarked, and Total paid £30.00" width="300">

Money going out twice is the failure that matters most here, so it has its own tests. A form sent twice pays once, and so does a repeat that adds a new line alongside one already refunded. Two Managers refunding from the same booking at the same moment, each on their own database connection, refund the same ticket once. When each refunds the last ticket left, the booking still ends up refunded, because the booking's row is locked while the refund is worked out. I checked each test by breaking what it guards: without the lock, the last-two-tickets test failed, and with a failed refund left out of the balance, two of the failed-refund tests did. A refund Stripe refuses stays marked failed and still counts as owed to the card, so the next line goes on the voucher instead of paying the card twice. It's sent again with the same idempotency key, by the scheduled job or by staff from the needs-attention page, and the fake provider shows it paid out once.

The screenshots found two faults. The Refund part link came out in the browser's own blue, because LooseLeaf only colours links with no class and I had put the print-only class on the link. And its address repeated itself, `/staff/bookings/bookings/<reference>/refund/`. Both are fixed, each with a test. I checked the pages at 390 and 1280 pixels in Chromium: no axe violations and no sideways scrolling.

One mistake of mine to record. The link first carried the booking reference as visually hidden text inside the table, which the table test refuses because hidden text can widen the page on a phone. My script for running the suite printed that failure above the total and still exited as if it had passed, and I read only the total. So six commits, from `5261bcb` to `4a7d602`, fail that one test. `6bcbdbe` moves the reference into the link's `aria-label` and the suite passes again. The script now fails outright when any test does.

Not done: the reports haven't been checked for how they show a part refund, which is on the list for the final docs review. The tests are in `test_part_refunds.py` (87), `test_part_refund_page.py` (12) and `test_refund_balance.py` (11), with two more in `test_concurrency.py` and four in `test_refunds.py`. The suite, run in two halves at `6bcbdbe`:

```text
Ran 891 tests in 727.584s
OK
Ran 944 tests in 474.509s
OK
```

That's 1835 tests, all passing.

### To be completed during development

</details>

## Phase 7: Accessibility, cross-browser and testing pass

<details>
<summary>Phase 7</summary>

Planned scope: the accessibility implementation (4.17) checked properly instead of assumed; cross-browser and responsiveness checks; and the structured testing pass in [section 7](testing.md), covering validators, Lighthouse and the manual and automated test matrix.

### 20 December 2026: the new look, and the first full checks

Until now the site used LooseLeaf UI's plain dark theme, and it had no look of its own. I gave it one before starting food and drink. It isn't one of the planned phases, but it's logged here because it ended with the first full run of the checks this phase is for. How the look was designed, and the decisions behind it, are on their own page: [How the look was designed](design_process.md).

The look is a theme over LooseLeaf: deep green, ivory and gold set once as tokens, Jost for the text and Josefin Sans capitals for page titles, both served from the site. None of the booking rules changed. Every time is now on the 24-hour clock, in the admin as well, because a 7:30 showing could be morning or evening and 19:30 can't be.

<img src="screenshots/catalogue/home-phone.png" alt="What's on before, on a phone: plain black, the days wrapping onto three rows, and times as plain text in 12-hour form" width="300"> <img src="screenshots/new-look/whats-on-phone.png" alt="What's on now, on a phone: green and gold, the logo, the menu links shown, the days in one row, and five film cards each with a picture and a time button" width="300">

On a phone the menu links now show in full instead of folding behind a Menu button, as the UX design always said they should, and the current page has a gold underline. The days sit in one row that scrolls sideways. Each film card has its poster, or the house picture until TMDb supplies one, and each time is a button that goes straight to choosing seats. On a wide screen the cards sit in a grid under the full logo.

<img src="screenshots/new-look/whats-on-desktop.png" alt="What's on on a desktop: the full Art Deco logo, a row of seven days, and five framed film cards side by side">

The seat map and its key now share one framed panel. Sold seats looked much like free ones, so now a free seat is rounded, a sold one square, dark and crossed, and a chosen one gold with a tick, and shape says it as well as colour. "Stalls" and "Circle" stay in view when the room scrolls sideways on a phone. Checkout lists each seat with its own price, and the confirmation makes the booking reference the largest thing on the page, because that's what people show at the door.

<img src="screenshots/seat-map/map-phone.png" alt="The seat map before, on a phone: plain squares on black, with a small key above" width="300"> <img src="screenshots/new-look/seats-phone.png" alt="The seat map now: the key and the room in one framed panel, two chosen seats in gold with ticks, and sold seats crossed through" width="300">

<img src="screenshots/new-look/checkout-phone.png" alt="Checkout on a phone: the two held seats with their prices, the total of £15.50, the time the seats are kept until, the test card warning and a gold Pay button" width="300"> <img src="screenshots/payments/confirmed.png" alt="The confirmation before: the reference in bold inside a sentence, and the seats as plain lines" width="300"> <img src="screenshots/new-look/confirmed-phone.png" alt="The confirmation now: the reference in large gold letters in its own panel, then each seat with its ticket type and price, one under 2 free, and the total paid" width="300">

The old confirmation also shows a fault I fixed along the way: its text is further in than the footer's. Every page with one centred column had two side margins, one inside the other, and on a 320 pixel phone that cost a sixth of the screen.

Staff pages have a quieter set of the same greens, since they're used for a whole shift, and a menu of their own that lists only what that person may use. The count beside Needs attention is now one query instead of five, which took the staff home from 10 queries to 6. The other staff pages gained one each, for the count in their menu.

<img src="screenshots/attention/staff-home-badge.png" alt="The staff home before, on a phone: a list of links with a count of 6 beside Needs attention" width="300"> <img src="screenshots/new-look/staff-home-phone.png" alt="The staff home now: the logo with the word Staff, Log out, and a row of menu links with Staff home marked" width="300">

<img src="screenshots/new-look/attention-desktop.png" alt="Needs attention on a desktop: the staff menu down the left with Needs attention marked and its count of 6, and five tables of payments, emails, refunds, disputes and second payments">

A page that doesn't exist used to get Django's bare "Not Found". It now has the site's header and a button back to What's on. A server error has a page of its own too, which works without the database, since that may be what failed. Writing it showed that the database driver would keep trying for up to 130 seconds, while the server gives up on a request at 30, so the error page would never have shown. Each try is now limited to 5 seconds.

<img src="screenshots/new-look/not-found-phone.png" alt="Page not found on a phone: the address may be wrong or the page may have gone, with a See what's on button" width="300"> <img src="screenshots/new-look/my-bookings-phone.png" alt="My bookings on a phone: three confirmed bookings in panels with their references in gold, a cancelled one dimmed with its voucher, and links to download data or delete the account" width="300">

With the look finished, I ran every check in [section 1 of the testing page](testing.md#1-checks-run-findings-and-how-each-was-resolved) for the first time, over 29 pages in Chromium, Firefox and WebKit at five widths. The HTML checker found a skipped heading level on Request a cancellation. Lighthouse gave SEO 91, because no page had a description. axe found no landmarks on the bare "Not Found" page. All three are fixed, and the second run found nothing. Checking every page that shows a booking reference also found two staff pages that could still break one at its hyphen.

My first runs in Firefox and WebKit gave me a scare: WebKit seemed to stop after the seats page. It was my script. It moved on before the browser had finished a step, so a few "account pages" it checked were really the login page. I changed it to stop whenever it lands on the wrong page and ran all 29 again in each browser. A check that passes on the wrong page proves nothing, so my scripts now confirm where they are before checking anything.

These were run on my own machine, so the live site still needs checking once this is deployed, along with Safari itself, real phones, 200% zoom and large text. The suite stands at 850 tests, all passing.

### 20 December 2026: refining the finish on What's on

Seen beside the approved mock-up, the new look was closer to LooseLeaf's dark theme in Regal's colours than to a picture house after dark. I refined it, starting with What's on, and only once that was right would the rest of the site follow. The decisions and the reasons for them are in [Refining the finish](design_process.md#refining-the-finish) and [Placing the insignia](design_process.md#placing-the-insignia). Nothing about booking changed.

<img src="screenshots/new-look/whats-on-desktop.png" alt="What's on before: a flat green page, a tall black header with the full logo, underlined gold titles and filled time buttons" width="400"> <img src="screenshots/refinement/whats-on-desktop.png" alt="What's on after: lamplight over the green, the insignia in a shorter header edged in brass, a champagne heading with a brass rule, and lit cards with ivory titles and rating marks" width="400">

The page is now lit, with the header in green going to ink, brass rules under the two headings and lit film cards. The materials are tokens in one file, [`material.css`](../static/css/global/material.css), and the rules are a Regal block, [`heading-rule.css`](../static/css/block/heading-rule.css), so the other pages can use them unchanged. Staff pages are untouched.

<img src="screenshots/refinement/whats-on-phone.png" alt="What's on on a phone: the name in the header, a champagne heading with a short brass rule, the days in one row, and film cards with the rating beside each title and dashed closed times" width="300"> <img src="screenshots/refinement/bookable-phone.png" alt="Tomorrow on a phone: lit time buttons that can be booked, two of them marked Audio described" width="300">

The film cards had to hold up with real data, so I tested them with a film whose title runs to four lines on a phone ("The Extraordinarily Long Misadventures of Christopher Featherstonehaugh"), with no poster, two times and several notes on each time. On a 320 pixel phone the last word split in half at first, because it was 150 pixels wide in a 144 pixel column. Making the poster a little narrower there gave the column 152 pixels. On wider screens the times line up across each row, so a long title in one card doesn't leave the others' times at a different height.

For the header I compared four arrangements and put the full insignia back on What's on at 240 pixels, which makes the header 175 pixels rather than the original 246. I also added three made-up menu links at 1024 and 768 pixels to check there was room for the links still to come. The whole menu dropped under the insignia, adding 70 pixels, so it now wraps its own links beside it.

<img src="screenshots/refinement/bookable-desktop.png" alt="Tomorrow on a desktop: the insignia header, and three lit film cards with bookable times in solid outlines">

Reviewing the page then found five smaller things, each now fixed with its own test: the current menu link's dark backing showed as a box on a phone, keyboard focus traced a long title line by line, the chosen day looked like any other in high-contrast mode, the space under the phone header was too large, and the brass logo was faint in a light high-contrast theme.

<img src="screenshots/refinement/focus-phone.png" alt="Keyboard focus on a phone: one ring round the whole film card, with its title gold and underlined" width="260"> <img src="screenshots/refinement/high-contrast-light-phone.png" alt="A light high-contrast theme: the name in black and the chosen day in the selection colour" width="260"> <img src="screenshots/refinement/high-contrast-dark-phone.png" alt="A dark high-contrast theme: the brass name on black and the chosen day in the selection colour" width="260">

Checks, on my own machine in Chromium, on a day with every time closed and a day with times to book:

- axe (WCAG 2.0 and 2.1 A and AA, and best practice) at 320, 390, 768, 1024, 1280 and 1440 pixels: no violations.
- No sideways scrolling at any of those widths.
- High-contrast mode, dark and light: the gradients and ornament go, and the underline, outlines, chosen day and logo stay clear.
- Keyboard: every card, time and day can be reached, and focus is visible on each.
- Contrast: tests check every colour in every gradient against the text, and the current menu link's gold at every point of its light. The lowest is 4.69:1.

The suite stands at 875 tests, all passing. What's still to do: applying the same finish to the other customer pages, then checking the live site, Safari, real phones, 200% zoom and large text.

### 20 December 2026: carrying the refinement through the site

With What's on approved, I took the same finish to the other customer pages: the film page, seats, tickets, checkout, confirmation, My bookings, the cancellation request, the account pages, privacy and the error pages. What changed and why is in [Carrying it through the site](design_process.md#carrying-it-through-the-site).

<img src="screenshots/new-look/film-phone.png" alt="The film page before: an ivory heading with no rule, a bordered Rated PG chip, and a bookable showing with its Choose seats button" width="260"> <img src="screenshots/refinement/film-phone.png" alt="The film page now: a champagne heading with the brass rule, the certificate mark, and dashed closed showings" width="260"> <img src="screenshots/refinement/confirmed-phone.png" alt="The confirmation now: a champagne heading with the brass rule above the reference and the seats" width="260">

Every customer heading is now champagne with the brass rule, and a test reads each of the 19 templates to check that every main heading has it. The film page has the programme's certificate mark, and its closed showings are dashed like the closed times on What's on.

<img src="screenshots/refinement/seats-desktop.png" alt="Choosing seats on a desktop: the film title in champagne with the brass rule, and the seat map in its lit panel">

Two faults only showed on these pages. On a 320 pixel phone the film page's heading split "Featherstonehaugh" mid-word, because in Josefin capitals the word is 12.6 times the font size wide. Part of the reason was the rule: it kept its gap beside the heading even when the heading ran over several lines, taking 33 pixels from the column. The rule now moves underneath when it hasn't 3rem beside the heading, and a heading with a word of more than 12 letters steps down on a phone. Both have tests.

<img src="screenshots/refinement/long-title-phone.png" alt="The long title on a phone with every word whole, and the rule underneath" width="260"> <img src="screenshots/refinement/login-phone.png" alt="Log in on a phone: the champagne heading with its rule beside it, and the form in a plain panel" width="260">

Checks, in Chromium on my own machine, over 14 customer pages (logged out and logged in) at 320, 390, 768 and 1440 pixels:

- axe (WCAG 2.0 and 2.1 A and AA, and best practice): no violations on any page at any width.
- No sideways scrolling, except on the made-up address used to reach the not-found page. That was Django's own debugging page, which the local server shows instead of the site's, so it isn't the site's page.

The suite stands at 886 tests, all passing. Still to do: the live site, Safari, real phones, 200% zoom and large text.

### 21 December 2026: zoom, large text, the seat map and the error pages

Before merging the refinement I checked the things the earlier runs hadn't: 200% zoom, larger text, narrow screens, the seat map on a phone, and the error pages as the live site would serve them. All of it was in Chromium on my own machine.

I checked eleven pages (What's on today and tomorrow, the long-titled film, an ordinary film, log in, register, seats, tickets, checkout, My bookings and a cancellation request) four ways: 200% browser zoom on a 1280 pixel window, text at twice its size on a desktop and on a 390 pixel phone, and a 320 pixel window. There was no sideways scrolling in any of them once two faults were fixed. With twice the text on a phone, the film cards on What's on and the poster on the film page took so much room that the details were squeezed and the page ran 42 to 46 pixels too wide. Both now stack the poster above the details when there is less than 16rem for them, which only happens with enlarged text, since an ordinary 320 pixel phone gives 17rem. Each has a test.

The step-down for headings with a very long word had to leave enlarged text alone. With page zoom the long title is the same size as any other heading. With twice the text on a phone it grows from 25 to 40 pixels, so it still gets bigger, only less than an ordinary heading, which goes from 30 to 56. On a desktop it doesn't apply at all. At twice the text on a phone, some ordinary headings in capitals also break inside a word ("bookings", "cancellation"). The browser hyphenates them and nothing is cut off, so I've left that as it is: a heading 56 pixels high on a 390 pixel screen has nowhere else to go.

For the seat map I used Chromium's phone emulation, with touch, at 390 pixels. The room is 1003 pixels wide in a 297 pixel frame, so it scrolls sideways and opens centred on the screen. Tapping a seat chooses it, every seat is at least 28 by 28 pixels, and each seat's name gives its area and row ("Circle, row B, seat 22, available"). With a keyboard, the map is seven Tab presses in, the arrow keys move between seats, Space chooses one, focus is always visible and the focused seat stays in view, and Tab leaves to Continue.

One fault: the circle's row letters sat in the first column, so they scrolled out of view and none showed in the opening view. They now pin to the edge of the frame, and a focused seat stops short of the letter rather than sliding under it. On the same phone all five letters are now in view at either end, and the first seat of each row clears its letter.

<img src="screenshots/refinement/seats-phone-start.png" alt="The seat map on a phone as it opens, centred, with the circle's row letters A to E pinned at the left edge" width="300"> <img src="screenshots/refinement/seats-phone-scrolled.png" alt="The same seat map scrolled to the right-hand end, with the row letters still pinned at the left edge" width="300">

For the error pages I ran the site with the production settings and debugging off, with the static files collected as they are on Render. The not-found page returned 404, a page that fails returned 500 (I added an address that raises an error, only for this check), and the eleventh log-in attempt returned 429. Each was the site's own page, with its styles, the champagne heading and the lit background, axe found nothing, and there was no sideways scrolling at 1440, 390 and 320 pixels (the 429 page at 1440 only). The 500 page has no menu or footer on purpose, since it has to work when the database doesn't.

One of my own scripts misled me here. The 429 check used up the log-in limit, and the limit is kept in the database, so the next run's account pages were really the log-in page. I cleared the limit and the script now stops if logging in fails.

Still not checked, and not claimed: Safari itself (WebKit was only checked at the earlier stage), real phones and tablets, the live site on Render, a browser's own text size setting (I enlarged the text from the page instead), and Windows contrast themes on real hardware rather than emulated. The suite stands at 889 tests, all passing.

### To be completed during development

</details>

---

[← 5. Core features](features.md) · [README](../README.md) · [7. Testing and quality assurance →](testing.md)
