# How the look was designed

This page covers the visual design pass in December 2026 that gave the site its green, ivory and gold look: what I decided, why, and how each decision shows in the site. I directed it at every stage and used ChatGPT to produce the options, the mock-ups and the artwork. Once it was live I refined it, which is covered in [Refining the finish](#refining-the-finish) and [Placing the insignia](#placing-the-insignia). The finished look is summed up in the [Surface section of the UX design strategy](ux_design.md#v-surface).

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

## Refining the finish

With the look live, I put What's on beside the approved mock-up and the design system and went through them point by point. The layout was right, but the page read as LooseLeaf's dark theme in Regal's colours rather than the picture house in the mock-up: a flat green page, flat panels, underlined titles, and headings that all seemed equally important. I treated it as a refinement, not a new design. LooseLeaf stayed the base, the changes went in as Regal tokens and blocks, and I did What's on first so I could judge it before changing any other page.

<img src="screenshots/new-look/whats-on-desktop.png" alt="What's on before the refinement: a flat green page, the full logo in a tall black header, underlined gold film titles and filled time buttons" width="400"> <img src="screenshots/refinement/whats-on-desktop.png" alt="What's on after the refinement: lamplight over the green, the insignia in a shorter header with a brass line under it, a champagne heading with a brass rule and diamond, and lit film cards with ivory titles and rating marks" width="400">

_Screenshots: What's on before and after, with test data. Every film shows the house picture here, as it would with no poster._

**In the site:**

- The page is lit from the top left and darkens towards the edges. The header runs from green to ink with a brass line along its foot, and the footer closes the page in ink under a fine gold line. The gradients are tokens in [`material.css`](../static/css/global/material.css), and a test checks that text keeps a contrast of 4.5:1 on every colour they pass through.
- Film cards and the day buttons are lit panels with a faint highlight along the top edge. Posters have a hairline edge, so a dark poster doesn't sink into its card.
- "What's on" is in champagne, with a brass rule ending in a diamond. The day's heading is a step smaller with a rule of its own, so the two don't compete. On a narrow screen the rules shorten rather than push the headings, and high-contrast mode and printing leave them out.
- Film titles are ivory at the design system's film-title size and aren't underlined until you point at the card. The browser never hyphenates them, because a hyphen the title doesn't have misspells it. On the smallest phones the poster is a little narrower, so a long word in a title fits whole.
- The rating is a square certificate mark beside the title, and the running time is smaller and muted. On wider screens the times line up across each row, however long the titles are.
- A time you can book is lit and turns brass under the pointer. One you can't book has a dashed outline as well as its words.
- Menu links are regular weight, and only the current page's link is medium.

Reviewing the page at six widths, in high-contrast mode and by keyboard, I found five smaller things to fix:

- The dark backing behind the current menu link was a flat tile, which showed as a dark box on a phone. It now sits only under the brightest part of the light and fades into the header. A test checks the gold text against every point of the light, and the lowest is 4.69:1, the same as before.
- Keyboard focus on a long title traced it line by line, a jagged shape over four lines on a phone. The card is the link, so focus now rings the whole card, and the title turns gold and underlined.
- In high-contrast mode the chosen day looked like every other day. It now takes the system's selection colours.
- On a phone there was more space between the short header and the heading than the page needed, so the first section starts a step closer.
- In a light high-contrast theme the brass logo was faint on white, so the site switches to the black versions of the same drawings there.

<img src="screenshots/refinement/focus-phone.png" alt="A film card in keyboard focus on a phone: one gold ring around the whole card, and the four-line title in gold and underlined" width="260"> <img src="screenshots/refinement/high-contrast-light-phone.png" alt="What's on in a light high-contrast theme: the name in black, and the chosen day filled in the system's selection colour" width="260"> <img src="screenshots/refinement/high-contrast-dark-phone.png" alt="What's on in a dark high-contrast theme: the brass name on black, and the chosen day filled in the system's selection colour" width="260">

## Placing the insignia

The mock-up has the full insignia in the header. The first version of the site did too, on What's on, but at its full 320 pixels it made the header 246 pixels tall, a third of a laptop screen, so I moved every page to the smaller lockup. That fixed the height but left What's on without its emblem. I tried four arrangements on the live page:

1. The lockup in the header, with the full insignia beside "What's on" from 1280 pixels up. That put two full logos on one screen.
2. The name alone in the header on What's on, with the insignia at 320 pixels beside the heading. The header drops to 93 pixels.
3. The insignia centred in the footer of every page. It's tidy, but it's below the fold, so it does nothing for the programme.
4. The original arrangement, insignia on the left and menu on the right, with the insignia smaller.

<img src="screenshots/refinement/masthead-option-2.png" alt="Option 2: the name alone in a short header, and the full insignia to the right of the What's on heading and the days" width="400"> <img src="screenshots/refinement/masthead-option-4.png" alt="Option 4: the full insignia at 240 pixels on the left of the header and the menu on the right" width="400">

_Screenshots: option 2, mocked up by changing the live page in the browser, and option 4 as built._

Option 2 gave the shortest header, but the insignia beside the heading looked like a separate decoration, and with the name above it the identity appeared twice. The original problem had been the header's height, not where the insignia sat, so I chose option 4.

**In the site:** What's on has the full insignia at 240 pixels, with the header's padding trimmed, so the header is 175 pixels rather than 246. The logo guidelines give 320 pixels as the insignia's usual width. Going below that is deliberate: at 240 "CINEMA" is still readable, finest on an ordinary screen and sharp on a high-density one, and it's the only size that keeps the original arrangement without the height. Other pages keep the lockup and phones the name alone, so the logo still steps down with the space. The menu wraps beside the insignia rather than under it, so the links still to come, such as membership and gift vouchers, won't add a row beneath it.

## Carrying it through the site

Once What's on was right, the rest of the customer pages followed. The page light, header, footer and menu were already shared, so what was left was the type and the ornament. Every customer page's main heading is now in champagne with the brass rule, as the approved designs for the film page, seats, confirmation and My bookings show. The film page uses the same certificate mark and dashed closed times as the programme, and My bookings' sections take the smaller section rule.

<img src="screenshots/refinement/film-phone.png" alt="A film's page on a phone: the title in champagne with the brass rule beneath, the certificate mark, and two closed showings with dashed edges" width="260"> <img src="screenshots/refinement/checkout-phone.png" alt="Checkout on a phone: the champagne heading with its rule, then the held seats in a plain panel and the gold Pay button" width="260"> <img src="screenshots/refinement/my-bookings-phone.png" alt="My bookings on a phone: the champagne heading with its rule, and Upcoming with the section rule above the booking panels" width="260">

**In the site:** the forms, checkout and booking panels keep the plain frame. The design system allows quieter panels on pages where people are getting something done, and the ornament stays on the headings rather than the controls. Two things only showed up on these pages. A long film title as a page heading split mid-word on a phone, so a heading with a word of more than 12 letters now steps down there to fit it whole. And a heading that fills its line now has its rule underneath rather than squeezed beside it.

<img src="screenshots/refinement/long-title-phone.png" alt="The long film title on a phone, every word whole across four lines, with the brass rule underneath" width="260">

## Where the site differs from the mock-ups

- On a phone, the poster sits beside the film's details, as in the [wireframes](wireframes.md). The mock-up's tall cards are for wider screens.
- The mock-up's film cards sit in a row that scrolls sideways. In the site they wrap onto new rows, so no film is hidden off the edge.
- The mock-up has the full emblem in the header at 320 pixels. At that size it made the header a third of a laptop screen, so What's on has it at 240 pixels and every other page has the lockup. [Placing the insignia](#placing-the-insignia) covers the options I compared.
- The mock-up's current menu link sits on a flat dark tile under its light. In the site the dark part fades into the header, so on a phone it doesn't show as a box. The gold text keeps the same contrast.
- On the smallest phones the poster is a little narrower than in the wireframes, so a long word in a film's title isn't split.
- The mock-up shows menu links and a discounted row for parts of the site that aren't built yet. They'll appear when there's something behind them.

## What ChatGPT produced

ChatGPT drew these files to my direction, and they're used in the site:

- the logo in its three forms, in brass and in black for light high-contrast themes, in [`static/img/brand/`](../static/img/brand/)
- the browser and phone icons, in [`static/img/icons/`](../static/img/icons/)
- the stepped corners on the film cards, in [`static/img/frames/`](../static/img/frames/)
- the picture for a film with no poster, [`poster-unavailable.webp`](../static/img/poster-unavailable.webp)

It also made the mock-ups on this page. The fonts are credited in the [README](../README.md#credits).

---

[← 3. UX design strategy](ux_design.md) · [README](../README.md)
