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
7. Create an admin account. The free plan has no shell on Render, so run `createsuperuser` from your own machine with `DATABASE_URL` set to the Neon string for that terminal session only. Real environment variables take priority over `.env`.

   ```powershell
   $env:DATABASE_URL = "your-neon-connection-string"
   .venv\Scripts\python manage.py createsuperuser
   Remove-Item Env:DATABASE_URL
   ```

8. On [cron-job.org](https://cron-job.org), create a job that requests `/health/` every 10 minutes. Render's free service sleeps after 15 minutes without traffic, and `/health/` makes no database query, so the ping doesn't use Neon's compute allowance.

Every push to `main` deploys automatically. The Stripe keys, webhook secret and TMDb API key will be added to Render's environment settings when those features are built. None of them are committed.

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

5. Create the tables, load the demo seat plan for Screen 1, and make an account for the admin.

   ```text
   python manage.py migrate
   python manage.py seed_seats
   python manage.py createsuperuser
   ```

   `seed_seats` is demo data for this fictional venue, so it's run by hand and is safe to run again: it does nothing if the screen already has seats. To load a changed plan, run `python manage.py seed_seats --replace`. That's refused once Screen 1 has any screenings, and from then on the plan is edited in the admin. The reasons are in the [development log](docs/development_log.md#4-november-2026-demo-data-and-reference-data).
6. Start the server with `python manage.py runserver` and open http://127.0.0.1:8000/. The admin is at http://127.0.0.1:8000/admin/.
7. Run the tests and the checks recorded in the [testing doc](docs/testing.md). The style and vulnerability checks need the development requirements, which Render never installs. The tests use a fake payment provider, so they never call Stripe, whatever `.env` holds.

   ```text
   pip install -r requirements-dev.txt
   python manage.py test
   flake8
   pip-audit -r requirements.txt
   ```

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
- flake8 for the Python style check and pip-audit for known vulnerabilities, in development only
- Planned: The Movie Database (TMDb) API for film details, and the View Transitions API between pages

Exact versions are pinned in [`requirements.txt`](requirements.txt).

This product uses the TMDB API but is not endorsed or certified by TMDB.

### Design references

- Andy Bell, CUBE CSS
- Heydon Pickering and Andy Bell, _Every Layout_
- Alla Kholmatova, _Design Systems_
- Jesse James Garrett, _The Elements of User Experience_
- The three Dribbble concepts linked in [Research](docs/research.md#modern-cinema-booking-interfaces-dribbble)

### Visual design

The visual design is my own direction: I set the brief, chose the colours and fonts, decided what to change in each version and approved the result. ChatGPT produced the mock-ups and drew the artwork from my ideas, including the logo, the icons, the corners on the film cards and the picture for a film with no poster. [How the look was designed](docs/design_process.md) goes through each decision. This note covers the visual design only.

### Code from other sources

- [LooseLeaf UI](https://github.com/StockoL/looseleaf-ui) is my own design system, a separate MIT-licensed project installed from PyPI as `django-looseleaf`. Its stylesheet, scripts and templates aren't copied into this repository. The Regal theme in [`static/theme/`](static/theme/) is compiled from [`design-tokens.json`](static/theme/design-tokens.json) with LooseLeaf's command-line tool.
- LooseLeaf's fluid type and space scales are generated with [Utopia](https://utopia.fyi), by James Gilyead and Trys Mudford. The Regal theme sets body text from 18px to 20px.
- The fonts are [Jost](https://github.com/indestructible-type/Jost), by the Jost Project Authors, and [Josefin Sans](https://github.com/ThomasJockin/JosefinSansFont-master), by the Josefin Sans Project Authors. Both are under the SIL Open Font License 1.1, and each licence sits beside its font in [`static/fonts/`](static/fonts/). Jost is cut down to Latin letters, and Josefin Sans is unaltered apart from compression.

### Repository layout

To be completed once the structure settles.
