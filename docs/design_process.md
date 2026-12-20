# How the look was designed

This page covers the visual design pass in December 2026 that gave the site its green, ivory and gold look: what I decided, why, and how each decision shows in the site. I directed it at every stage and used ChatGPT to produce the options, the mock-ups and the artwork. The finished look is summed up in the [Surface section of the UX design strategy](ux_design.md#v-surface).

The quotes are my own messages from the design conversation. I've picked the ones that changed something, so this isn't a full transcript. The mock-ups are ChatGPT's images, with made-up films and times, and are labelled to keep them apart from screenshots of the site.

## The brief

Regal is a boutique independent cinema in an Art Deco building, and until this point it had no look of its own. I wanted something that felt like a picture house after dark and couldn't be mistaken for a multiplex.

It also had to work with what was already there. The site is built on [LooseLeaf UI](https://github.com/StockoL/looseleaf-ui), my own design system, so the new look is a theme over it with a few Regal blocks, and none of the booking rules changed.

## Keeping clear of another cinema

An early option called After Dark had the right mood, but it was too close to a real cinema.

> The After Dark option looks particularly classy and high end, in my opinion, although it closely resembles the Tivoli style (cinema in cheltenham). The marquee is also OK, but I don't like the other option

**In the site:** the dark, high-end feel stayed, and I chose deep green, ivory and champagne gold to give Regal its own colours. They're set once, as LooseLeaf tokens in [`design-tokens.json`](../static/theme/design-tokens.json), so every page follows. Staff pages use a quieter set of the same greens, because they're worked in for a whole shift.

## Making the logo say cinema

The first emblems were neat Art Deco shapes that had nothing to do with film.

> I'm unsure. I like the style, but its current use is not convincing me. I think the word "Regal" belongs itself inside the geometry of the emblem, because the emblem is otherwise a disconnected bit of geometry that, on its own, could belong to anything, anywhere

With the name inside the frame, I asked for parts of two versions to be joined.

> maybe option B's cinema/curtains illustration inside the triangle, with option A's top and bottom decoration

![Mock-up of the emblem: the name Regal Cinema in a stepped frame, with curtain lines in the corners and fans above and below](design/emblem-combined.webp)

_Mock-up: the two versions combined, before the lettering was changed._

That left the lettering.

> It's SO close. Keep everything, but I'm unsure of the "Regal" styling at the moment. I feel this could be refined a little more - the L in particular is a bit lumpy for me, I don't feel the extra shape on top of the L's bottom adds anything. Let's have a look at a few examples of typography

![Mock-up of four emblems marked A to D, the same but for the lettering of the name](design/lettering-options.webp)

_Mock-up: the four sets of letters. I chose D._

I also wanted to know whether the word could stand alone.

> I wonder whether there might be instances where only the word "regal" will be required - a wordmark or something where the full geometrical version would be inappropriate, and if it is taken from D it retains enough of a style on its own

**In the site:** phones and staff pages show the name alone, and wider screens add "Cinema" beneath it. The browser downloads only the one it shows. The full emblem is kept for later, such as gift vouchers.

## Choosing a heading font

Jost suited the text but was too plain for a page title. Some of the decorative fonts suggested cost money, which I ruled out, and the free ones weren't right either.

> hmm. Still not there in my opinion, but agreed it's a bit better. Going the other way, how about something like Josefin Sans in capitals?

**In the site:** the main heading on each customer page is in widely spaced Josefin Sans capitals, and everything else is in Jost. The capitals come from CSS, so screen readers get ordinary words. Both fonts are free and served from the site itself.

## Getting the finish right

The first What's on mock-up was flat, and the emblem was missing from it.

> It's pretty good! I don't see the ornate emblem anywhere though in the prototype, and my feelings are that the golds should have more of a shine to them? I'm not convinced JUST yet, the background could be a little more gradiented etc. That bit of polish, you know? Just my initial thoughts

![Mock-up of What's on, with the emblem in the header, a row of dates and five framed film cards](design/whats-on-mock-up.webp)

_Mock-up: What's on after those changes, with the new heading font._

![Screenshot of What's on, with the emblem in the header, a row of dates and one framed film card](design/whats-on-built.webp)

_Screenshot: the same page in the site on 20 December 2026, with test data. A film with no poster yet gets a house picture._

**In the site:** the main buttons and the chosen day are brushed gold. Film cards have a thin gold edge with stepped corners, which never covers the poster. The page itself is a flat green.

## Lighting the current page

I suggested marking the current page in the menu as though it were lit from just below.

**In the site:** the current link has a gold underline with a soft light rising from it. The underline and `aria-current` carry the meaning, so nothing is lost when high-contrast mode takes the light away.

## Planning for bigger groups

The mock-up of the booking confirmation looked good with two seats on it, so I asked about more.

> I like it! Worth thinking about bookings that have more than 2 on a ticket though, it should not spoil the design and be easy

**In the site:** each seat has its own line with its ticket type and price, so ten seats read the same way as one. The booking reference is the largest thing on the page, because that's what people show at the door.

## Correcting the ornate frame

The most ornate frame, meant for gift vouchers, had a fault in its first version.

> There’s an odd overlapping of elements in the corner stylings of the ceremonial version (steps within the frieze?) that don’t quite look right as is, but I appreciate its a mock up

![Mock-up of the ornate corner before and after: crossing lines on the left, clean steps on the right](design/ornate-corner.webp)

_Mock-up: the corner before and after it was redrawn._

**In the site:** this frame isn't used yet. It's waiting for gift vouchers, the first thing grand enough to need it.

## Where the site differs from the mock-ups

- On a phone, the poster sits beside the film's details, as in the [wireframes](wireframes.md). The mock-up's tall cards are for wider screens.
- The mock-up's film cards sit in a row that scrolls sideways. In the site they wrap onto new rows, so no film is hidden off the edge.
- The mock-up has the full emblem in the header, and at first so did What's on on a wide screen. Once it was live, the emblem made the header a third of a laptop screen and twice the height it was on every other page, so the header now uses the smaller lockup everywhere.
- The mock-up shows menu links and a discounted row for parts of the site that aren't built yet. They'll appear when there's something behind them.

## What ChatGPT produced

ChatGPT drew these files to my direction, and they're used in the site:

- the logo in its three forms, in [`static/img/brand/`](../static/img/brand/)
- the browser and phone icons, in [`static/img/icons/`](../static/img/icons/)
- the stepped corners on the film cards, in [`static/img/frames/`](../static/img/frames/)
- the picture for a film with no poster, [`poster-unavailable.webp`](../static/img/poster-unavailable.webp)

It also made the mock-ups on this page. The fonts are credited in the [README](../README.md#credits).

---

[← 3. UX design strategy](ux_design.md) · [README](../README.md)
