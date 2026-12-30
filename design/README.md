# Design

> **This page is for people working on Wrennie's code.** To use Wrennie, see
> [what it does](https://zach7036.github.io/wrennie/) or [how to install it](https://zach7036.github.io/wrennie/install.html).

**Wrennie: bringing nature closer.** A calm, warm place to see who is singing in your yard. The
screens are quiet so the birds can be loud: cream paper, soft white cards, a forest green for what
you press, and one accent, gold, kept for what is new or waiting for you.

## Principles

1. **Say it in a sentence, show it in a chart, prove it with a recording.** A page opens with what
   happened, in words. The chart under it is there to back the sentence up, and a play button is
   never far away.
2. **One thing leads.** Each page has one headline, one main picture or chart, one main button.
   Everything else is smaller and quieter.
3. **Nothing twice.** A bird, a number or a finding has one home on a page. If it is already
   said, link to it.
4. **Sound is always one press away.** Any recording plays from its row or card, in the player at
   the foot of the app, and keeps playing as you move about. Sound never starts by itself.
5. **Plain words.** "Almost certain", not "0.93". "Heard 14 times", not "14 detections (events)".
   Labels say what pressing them does.
6. **Calm by default, depth on request.** The first screenful answers the question the page is for.
   Detail opens in place (a tab, a "How we know", a row that unfolds), not in a wall of cards.
7. **Careful with what can't be undone.** Anything that deletes or hides sits apart, behind its own
   "Manage" heading, and asks first.

## The frame

| Part | What it holds |
|---|---|
| Menu (left, 240 px) | The Wrennie mark and name; Today, Live, Journal, Birds, Insights; under "For you", Review with a gold count; at the foot, how the station is doing, which is also the way to the Station page. Nothing in it is boxed. |
| Top bar | Search (Ctrl K), "Listen live", the bell (what is new today, with a gold dot until looked at) and you (appearance, your account, sign out). |
| Player (foot) | Whatever was last played: a recording (its bird, a picture of the sound you can click to jump about in, stop and start, half speed) or the microphone, live. Dark in both themes. It stays as you go from page to page. |
| New-bird card | A bird heard for the first time is told once on each device by a card that rises in a corner, above the player: photo, name, when, its recording, "Meet it". It takes no focus, and waits wherever it would be in the way (a dialog, unsaved settings, Review) or would say what the page already says (Today's headline). |
| Phone | A slim top bar with the same four things, five tabs along the foot (Today, Journal, Live, Birds, More), and the player as a strip above the tabs. |

One thing does one job on a page: on Live, where the page has its own Listen button and is itself
the microphone's player, the top bar's button and the player at the foot step aside.

Pages are at most 1200 px wide, centered in what is left of the window.

## Color

Every color is a token in [`web/src/lib/styles/app.css`](../web/src/lib/styles/app.css); a page never
writes a color of its own.

| Token | Light | Dark | Used for |
|---|---|---|---|
| `--paper` | `#f4efe3` cream | `#0f1712` | The page |
| `--surface` | `#fffcf6` | `#172119` | Cards, fields, menus |
| `--sunken` | `#ece6d7` | `#0b110d` | Wells, tracks, the ground of a chart |
| `--line`, `--line-2` | `#e2dccc`, `#cfcab8` | `#25332a`, `#354439` | Hairlines; the edge of a field or a button |
| `--ink`, `--ink-2`, `--ink-3` | `#20291d`, `#4a5744`, `#5a6653` | `#f1ecdf`, `#c4ccba`, `#98a48f` | Words: main, supporting, quiet. All three read at 4.5:1 on paper, surface and sunken. |
| `--primary`, `--on-primary` | forest `#203d2b`, cream | cream `#f1ecdf`, `#17211a` | The main button; a chosen filter |
| `--moss`, `--moss-ink`, `--moss-soft` | `#2b5a3e`, `#25503a`, `#e3e8d8` | `#a6c790`, `#b4d19f`, `#213228` | What is on, chosen, confirmed or going well; links; chart marks |
| `--gold`, `--on-gold` | `#dfb51c`, `#20291d` | the same | The one accent as a fill: a count that is waiting, "New", the play of a live sound |
| `--ember`, `--ember-soft` | `#7a5a00`, `#f6ebc0` | `#e5c453`, `#3a3214` | Gold as words on a soft ground: new, returning, wants a look |
| `--danger`, `--danger-soft` | `#a1362b`, `#f7e1da` | `#f0a091`, `#3b1f1a` | Only what can't be undone, and what went wrong |
| `--deep`, `--deep-2`, `--deep-line`, `--on-deep`, `--on-deep-2` | `#14211a` … | `#1a2a20` … | Panels that are dark in both themes: the player, the live view, words over a photo |
| `--heat-0` … `--heat-4` | cream to forest | night to pale leaf | Five steps from "nothing" to "the most" in a heatmap |
| `--night` | a faint shade | a deeper one | The hours of darkness behind a day's chart |
| `--spec-bg`, `--spec-ink`, `--spec-grid` | sunken, forest | near-black, gold | A recording's picture |

Gold is rare on purpose. If a screen has more than two or three gold things on it, some of them
aren't news.

## Type

| Face | Where |
|---|---|
| **Instrument Sans** (`--sans`) | The app itself: page titles, headings, labels, buttons, numbers. Numbers that sit in columns use `.mono` (the same face, with figures of equal width). |
| **Newsreader** (`--serif`) | What the app is about: a bird's name (`.bird-name`), its scientific name (`.latin`, italic), the sentence a page opens with (`.headline`), a finding (`.finding-line`). |
| **DM Mono** (`--code`, `.code`) | Only logs, commands and addresses. |

Sizes: page title 30 px / 700 (`.page-title`); the line under it 16 px in `--ink-2` (`.lede`);
headline 32–48 px serif (`.headline`); section heading 21 px / 700 (`.section-title`); body 15 px;
small print 13 px in `--ink-3`; the label over a number 12.5 px / 600 (`.overline`: sentence case,
never capitals); a number that is the point of its box 30 px / 650 (`.figure`).

## Building blocks

All in `app.css` unless a component is named.

- **Buttons** are pills, 44 px tall (`.btn`; `.sm` 36, `.lg` 52). `.btn-ink` is the main one
  (forest); `.btn-line` the ordinary one; `.btn-quiet` the least; `.btn-gold` only for listening;
  `.btn-danger` only for what can't be undone. One main button to a page.
- **Chips** (`.chip` with `-moss`, `-ember`, `-quiet`, `-new`, `-danger`) label a state. `.chip-new`
  (solid gold) is for a bird new to the station and nothing else.
- **A choice of views** is `.seg` (a few, one chosen); **filters** are `.pills` (any number, with
  counts); **parts of one page** are `.tabs` (an underline under the chosen one).
- **Cards** are `.card` (20 px corners, a hairline, no shadow at rest). A page is not a grid of
  equal cards: at most a handful, of clearly different weight.
- **The top of a page** is `.page-top` (title and `.lede` on the left, `.page-tools` on the right).
  **A section** is `.page-section` with a `.section-head` (`.section-title`, and a `.more-link` to
  the whole thing). **Where you are** inside a page of pages is `.trail`.
- **A list of things and their values** (settings, facts, the station's state) is `.kv`: one line
  each, the value at the end, an `.icon-tile` in front if it helps.
- **How sure** is `components/Meter.svelte`: five small bars and the words ("Almost certain", "Very
  likely", "Likely", "Possible"). A bare percentage is never shown as the answer; the model's score
  is in the tooltip and on the detection's own page.
- **Play** is `components/PlayButton.svelte` on a row or card (it plays in the player at the foot,
  `$lib/nowplaying.svelte`), and `components/Spectrogram.svelte` where the recording's picture is
  the point of the page.
- **Birds' pictures** are `components/BirdArt.svelte`: the photo when there is one, always framed
  on the bird. Where there is none, a plain sage tile with Wrennie's mark holds its place, the
  same for every bird (never a drawing of the bird: a made-up likeness beside real photos reads
  as a mistake), and a soft light crosses the tile while a photo is still on its way.
- **Icons** are `components/Icon.svelte`: one weight, drawn on a 24 px grid.

## Shape, space and motion

Corners: 20 px cards, 16 px inner panels, 12 px fields and tiles, pills for anything pressed.
Space comes in steps of 4: 8 and 12 inside a part, 16–24 between parts, 40 between sections.
Hairlines instead of shadows; a shadow (`--shadow-lg`) only for what floats (menus, the player).
Motion is short (0.16–0.22 s), eases out, and is switched off for people who ask for less.

## Accessibility

Real buttons, links and form controls; a label on every icon-only button; text contrast of at least
4.5:1 in both themes; touch targets of at least 44 px (40 in the phone's top bar); charts with a
text alternative; nothing that relies on color alone; everything reachable and usable from the
keyboard, with a visible focus ring. Checked on every page by the browser tests (axe, WCAG 2.2 AA).

