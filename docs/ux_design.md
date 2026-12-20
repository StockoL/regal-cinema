# 3. UX design strategy (the five planes)

This section follows Jesse James Garrett's five planes (strategy, scope, structure, skeleton, surface), moving from the most abstract decisions to the most concrete.

## Wireframes

The brief for each wireframe, and the wireframes themselves once they're drawn, are in [Wireframes](wireframes.md). It lists the screens in build order, what each has to show, and the questions each drawing has to answer.

## I. Strategy

- User goals: customers want an easy way to see what's on, book the seats they want, and add food and drink if they like. Staff want a simple way to manage screenings and see bookings without a developer.
- Site goals: encourage food and drink add-ons, and build repeat custom through the membership scheme.
- Target audience: local film-goers who want a more comfortable, hospitality-led experience than a multiplex. That includes families and older customers (served by discounted showings such as Family Super Saver and Silver Screen), students, and people hiring the venue privately.

## II. Scope

### Feature summary

| Area           | In scope                                                                                                                                           | Out of scope (for now)                               |
| :------------- | :------------------------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------- |
| Booking        | Seat selection on an interactive seating plan (stalls and circle), a ticket type for each seat, free infant tickets, going back to amend a booking | Split payments between several people on one booking |
| Food and drink | Pre-ordering linked to a booking                                                                                                                   | Live in-seat ordering during a screening             |
| Membership     | Paid, tiered Friend membership (priority booking, ticket and food discounts), gift vouchers                                                        | Automatic recurring renewal and billing              |
| Staff          | Permission-based staff tools for films, screens, screenings, bookings, cancellations and enquiries                                                 | Automated pricing based on historical sales data     |

### Design principles

I'm not using a frontend framework. The interface is plain, semantic HTML and CSS, with no React or Vue and no build step, organised with Andy Bell's CUBE CSS: composition, utility, block and exception. CUBE CSS uses _Every Layout_ as its composition layer, so adopting it extends the no-framework decision instead of adding a competing one. The layers, the common compositions and blocks, and the form styles come from LooseLeaf UI, a CUBE CSS design system I built as a separate project and install as a Django package. This project adds a theme and its own blocks, such as the seat map, into LooseLeaf's layers.

- Composition is the _Every Layout_ patterns: a stack for consistent vertical spacing, and a switcher for elements that sit side by side on desktop and stack on mobile without manual breakpoints. The Reel is a horizontally scrolling, snap-aligned row for browsing screenings by category (see [2](research.md)), which LooseLeaf provides as `.reel`. It uses native `overflow-x` and `scroll-snap` instead of a JavaScript carousel library, so touch scrolling and keyboard access come with the browser. These patterns control arrangement, not appearance.
- Utility is small single-purpose classes for common needs. A `.visually-hidden` class holds text that a screen reader announces but sighted users don't see, and I use it for the seat map's accessible seat names ([4.17](architecture.md#417-accessibility-implementation)). Spacing utilities are built on the same CSS custom properties as the design tokens, such as `var(--space-m)`.
- Block is the reusable components, each with its own scoped styles: `.seat-map`, `.film-card`, `.nav`, and the pill-shaped showtime picker beside a date strip. This is where the film poster cards from the Surface plane are built, as a named self-contained block.
- Exception is a scoped override for a component in an unusual state, applied through data attributes instead of more classes. It maps directly onto the seat map's states ([4.8](architecture.md#48-core-flow-seat-selection-and-holds)). Each seat carries a single `data-seat-status` attribute, and the exception layer defines what changes for each value, so the styling for every state lives in one place. LooseLeaf has no separate exception layer: each state's rules sit in the block's own file, after its base rules.

Beyond keeping the CSS organised, this gives the project a consistent naming convention. "Why is this class named like that?" has a one-word answer: which of the four layers it belongs to.

Navigation between pages uses the browser's native View Transitions API to soften the change into a brief crossfade. It borrows the feel of a single-page app without its architecture, which would conflict with the server-rendered approach.

- Palette: dark greens, ivory text and a gold accent for interactive states, to evoke an auditorium instead of a typical light-mode web app. The detail is in [Surface](#v-surface).
- Media framing: posters and trailers sit at fixed aspect ratios so the layout doesn't jump as images load.
- Pages that don't exist: a wrong address shows "Page not found" with the usual menu and a button to What's on. I chose not to send people there automatically. That would hide what went wrong, and a sudden change of page can confuse someone using a screen reader.
- Links to other sites open in a new tab and say so in the link, so nobody loses their place in a booking.

### Data and security principles

- Double-booking is prevented at the database level with a unique constraint, not just in the interface, so it holds even if two requests arrive almost together.
- No card details or passwords are stored by me. Payments go through Stripe and only a payment reference is kept locally.

## III. Structure

### Interaction model

Actions that need a live check against the database, most importantly reserving a seat, use a JavaScript fetch request instead of a full page reload. The page can then show an inline error such as "that seat was just taken" without losing the customer's other selections.

```text
User selects seats, clicks "Continue"
   │
   ▼
JS sends a fetch request with the chosen seat IDs
   │
   ▼
Server checks seat availability
   ├── available → holds are created, checkout proceeds
   └── conflict  → affected seats are returned and marked unavailable in the UI
```

Every later step is an ordinary server-rendered page, so the browser's back button works and a customer can return to an earlier step and change their choices (see 4.8).

### Site map

```text
Home (what's on)
  └─ Film detail (synopsis, trailer, showtimes)
        └─ Screening (seat selection, ticket types)
              └─ Checkout (add food/drink → pay)
  My bookings (history, cancellation requests)
  Membership / account (profile, vouchers)
  About / private hire (static content, enquiry form)
```

## IV. Skeleton

- Booking page layout: the seating plan and order summary sit side by side on wide screens and stack on narrow ones, using the switcher pattern instead of a breakpoint for each screen size.
- Navigation: a simple top nav bar (the cluster pattern) that wraps onto a second line on small screens instead of switching to a separate mobile menu. The full design is below.
- Content spacing: long text such as synopses and policies uses consistent vertical spacing from CSS custom properties, so I don't repeat one-off margin values.

### Main navigation

The site name links home, followed by the same short menu on every customer page, defined once in `base.html`:

- Logged out: What's on, Membership, Private hire, About, Log in, Register.
- Logged in: What's on, Membership, Private hire, About, My bookings, Account, Log out.

Six or seven links fit on one line at desktop width and wrap cleanly on a phone, which is why I don't need a hamburger menu. Where the menu shares the header with the logo, it wraps its own links beside the logo rather than dropping beneath it. Log out is a small form with a button, since logging out changes state and shouldn't happen from a plain link. The current page's link carries `aria-current="page"`, styled so it's visible without relying on colour. A "Skip to main content" link comes first on every page and appears when focused.

The footer holds the venue's phone number and opening hours, the accessibility policy and the membership terms. The phone number is there because it's the route for a cancellation inside the cutoff (4.22).

The staff area has its own navigation in its own base template: Screenings, Films, Bookings, Enquiries, Sales, Audit log and Settings. A link only appears if the staff member holds the permission that area needs, but hiding it is a convenience. The view still checks the permission on the server (4.9). Nothing in the customer navigation links to `/staff/`.

## V. Surface

The look is an Art Deco picture house after dark: deep green, ivory and champagne gold, with the film artwork as the brightest thing on the page. It's a theme over LooseLeaf UI, set through LooseLeaf's own tokens, with a few Regal blocks where the library has nothing suitable. [How the look was designed](design_process.md) goes through the decisions behind it, with the mock-ups.

- Palette, customer pages: a deep green page (`#061f1a`) with lighter green panels (`#10342b`), ivory text (`#f5e9d4`) and champagne gold (`#e5c38a`) for links and the one main action in each panel. Staff pages use a flatter, quieter set of the same greens, because they're worked in for a whole shift.
- Atmosphere: the customer pages are lit, not flat. Lamplight falls from the top left over green that darkens towards the edges, the header runs from green to ink with a brass line along its foot, and film cards are lit panels. All of it is lighting set as tokens, so text is checked against every colour it passes through, and staff pages, printing and high-contrast mode go without it.
- Meaning: success, warning and danger each have their own colour and always say so in words too. Gold means the way forward. It's never used for a warning, or for an action that can't be undone.
- Type: Jost for everything that's read or pressed, and Josefin Sans in widely spaced capitals for a page's main heading only. Both are free fonts, served from the site itself. The capitals come from CSS, so screen readers get ordinary words.
- Masthead: What's on has the full insignia at 240 pixels, the other pages the lockup with "Cinema" beneath the name, and phones and staff pages the name alone. At its usual 320 pixels the insignia made the header a third of a laptop screen, so it's smaller here on purpose ([Placing the insignia](design_process.md#placing-the-insignia)). In a light high-contrast theme each one is shown in black. It's an original drawing and isn't the real cinema's logo.
- Headings: every customer page's main heading is in champagne with a brass rule ending in a diamond, and a section heading on a browsing page is smaller with a rule of its own. Where the heading fills its line, the rule goes underneath, and a heading with a very long word steps down on a phone so the word stays whole. Staff headings stay ivory with no rule.
- Frames: three, from plain to ornate. A plain panel is for tasks and forms. A thin gold edge with stepped corners is for film cards and dialogs, and never covers a poster. A double edge with fan corners is kept for rare moments, such as a gift voucher. Where space is short, the ornament goes before any content does.
- Notices: a plain panel like the others, with a line down the left in the status colour, and the status in words first: Note, Done, Warning or Problem. The words carry the meaning, so it doesn't rest on the colour.
- Current page: the menu link for the page you're on has a gold underline with a soft light rising from it, like a wall lamp, over a darker centre that fades into the header. The underline and `aria-current` carry the meaning, so nothing is lost when the glow isn't shown.
- Focus: a clear outline that looks different from the current page and from a chosen seat. Where a whole card is the link, the outline goes round the card rather than tracing a title over several lines.
- Media: trailers and posters keep fixed shapes (16:9 for video, 2:3 for posters), so they scale without distortion or layout shift.
- Times: the 24-hour clock everywhere (14:00), so an evening showing can't be mistaken for a morning one.

---

[← 2. Research](research.md) · [README](../README.md) · [4. System architecture and data model →](architecture.md)
