# Wrennie web app

> **This page is for people working on Wrennie's code.** To use Wrennie, see
> [what it does](https://zach7036.github.io/wrennie/) or [how to install it](https://zach7036.github.io/wrennie/install.html).

The app people use: Today, Live, Journal, Birds, a page for every bird, Review, Insights and Station
(with its Settings, and each person's account).
A single-page app built with [SvelteKit](https://svelte.dev/docs/kit) and Svelte 5. The engine serves
the built files itself, so a station is one process on one port. Fonts are bundled; nothing loads
from the internet.

## Develop

Needs Node.js 22 or newer. Start the engine first (from `engine/`), then:

```bash
npm ci
npm run dev        # http://localhost:5173, API calls go to the engine on :8390
```

Point it at another engine with `WRENNIE_API=http://host:port npm run dev`.

## Build

```bash
npm run check      # types and Svelte diagnostics; warnings fail
npm run build      # writes build/, which `wrennie serve` and `wrennie up` pick up automatically
```

## Layout

| Path | What it holds |
|---|---|
| `src/routes/` | One folder per screen. The journal route takes an optional date (`/journal/2026-09-27`) |
| `src/lib/api.ts` | Typed client for `/api/v2`; shapes mirror `engine/src/wrennie/store/queries.py` |
| `src/lib/components/` | Bird plates, spectrograms (recorded and live), meters, and the building blocks pages share |
| `src/routes/+layout.svelte` | The frame round every page: the menu down the side (`Sidebar`), the bar along the top (`TopBar`: search, Listen live, the bell, the account), a phone's bar and tabs (`MobileBar`, `TabBar`), search (`SearchEverything`), the new-bird card (`NewBirdMoment`) and the player at the foot (`PlayerBar`) |
| `src/lib/nowplaying.svelte.ts` | The one recording that is playing: every `PlayButton` hands its recording here, and `PlayerBar` plays it from page to page |
| `src/lib/news.svelte.ts` | The day's news for the bell (`NewsBell`) and the new-bird card, and which of it this device has shown |
| `src/lib/*.svelte.ts` | Shared state: the station, who is signed in, settings being edited, the live detection feed, the theme |
| `src/routes/station/settings/` | Settings: a list of its pages, each line saying what is set there (`SettingsList`), and one page per section. `+layout.svelte` gives every page the same top (the trail Station › Settings › page, its name and one line) and, on a wide screen, the list of pages down the side; `SaveBar` saves a section and shows when the station has taken it up |
| `src/lib/components/SettingGroup.svelte` | What a settings page is made of: a card for each group of settings (`SettingGroup`), in it a row for each setting (`SettingRow`: its name, a line about it, its control, and under it "When you save: …" while a change that alters what the station does waits) or a list where one of a few is chosen (`OptionList`). Detection opens with "Current settings", what the station goes by as saved; Notifications draws the alert as a phone shows it (`PhoneAlert`), beside its cards on a wide screen and inside "What an alert says" on a narrow one |
| `src/routes/station/` | The Station page: one answer in words about how it's doing (with pause and restart, and what the check-up found), five parts that open their details in place (microphone, BirdNET, storage, the computer, updates), the Settings list, and restart or shut down standing apart; with `checkup/` and `logs/` |
| `src/lib/liveaudio.ts` | Streams the microphone from the engine and plays it on this device, with its listening aids |
| `src/routes/live/` | Live: one dark panel with the microphone's moving picture and each bird named on its sound, the Listen button, and `SoundMenu` for what changes the sound heard; `ListenElsewhere` makes the address other apps play |
| `src/routes/display/` | Display mode: the station on a wall, with nothing of the app around it: the bird last heard, large, and the day's birds in a band along the foot |
| `src/lib/csv.ts` | A spreadsheet (CSV) made in the browser from what a page shows: quoting, timestamps on the station's clock, the download |
| `src/lib/components/ComingOver.svelte` | Coming from BirdNET-Pi, in the setup wizard and in Settings → Advanced: the ways in (a BirdNET-Pi on the same computer, its backup file, its files one at a time), with `HistoryImport` for what is being brought in and `MovingOver` for its settings, looked through before any is taken |
| `src/routes/+page.svelte` | Today: the date line, the headline and one sentence; the latest bird beside live activity; "The day so far" with one chart of the last 24 hours; "Worth a look"; "Heard today" as one table, shown as a list or a heatmap |
| `src/lib/components/LastDayChart.svelte` | Today's chart of the last 24 hours: a thin bar for each quarter hour up to now, yesterday's paler than today's, the nights shaded and the sun's rising and setting marked; read by pointing or with the arrow keys, with a table for a screen reader |
| `src/lib/components/LastDaySpark.svelte` | One bird's last 24 hours in the width of a table cell, in each line of "Heard today" |
| `src/lib/components/HourGrid.svelte` | "Heard today" as a heatmap: a table of birds by the day's hours, the count in every square |
| `src/routes/journal/` | The Journal: the days of the chosen day's week, the day's story with "Play the day", and the day hour by hour, a line for each bird and a bar for each visit. A picked visit plays in the player at the foot and comes up in a slim bar under the chart, where it opens to each of its detections; the day's other sounds are last |
| `src/lib/components/HourBars.svelte` | A day's hours as small bars: each day of the Journal's week, each of a day's other sounds, and in "Heard today" a bird's hours from midnight where its last 24 hours aren't known |
| `src/routes/detections/` | A detection's own page: what was heard and when, what can be done with it at the top (a note, download, share, pin), the question about it in a card, the recording's picture, the visit it belongs to, the facts, the answers and notes, and deleting last and apart |
| `src/routes/recordings/` | Recordings: a list narrowed with pills and a line of filters, each line playable and opening to its picture and what can be done with that one; a bar at the foot of the window when lines are checked; By bird and By day. `deleted/` is Recently deleted: what waits thirty days, to put back or remove for good |
| `src/lib/components/DeleteChoice.svelte` | Asking what to delete, on Recordings and on a detection's page: the detection with its recording, or only the recording. Either waits thirty days in Recently deleted |
| `src/lib/components/insights/Finding.svelte` | One finding, read from the top: the finding as a sentence, the plain words under it, its chart or photo (`FindingFigure`) and a recording to hear, then how sure it is, with "How we know" opening in place. The same finding is drawn large as a page's lead, as a card, or as a line in a list |
| `src/lib/components/insights/InsightsTabs.svelte` | The tabs across the top of every Insights page (`routes/insights/+layout.svelte`): the overview, each topic, Reports and Explore the data. The list of them is `INSIGHTS_PAGES` in `src/lib/insights.ts` |
| `src/lib/components/insights/TopicLead.svelte` | What a topic's page leads with: its strongest finding, large, with what else it has found beside it |
| `src/routes/insights/+page.svelte` | The overview: the week's strongest finding first and largest, the next two side by side under it, the rest smaller, then where each topic stands. `src/routes/insights/news/` leads here |
| `src/lib/connectivity.svelte.ts` | Whether the station is answering: the banner when it isn't, the knock that finds it back, and the new version waiting |
| `src/lib/components/Logo.svelte` | The mark (the wren, in the color of the words around it), with the name beside it in `Wordmark.svelte`; the same bird is `static/favicon.svg` and, cream on a forest tile, the app icons in `static/icons` |
| `src/lib/note.ts` | Reads a station's note (plain text with a little Markdown) into parts that `Note.svelte` draws; never HTML |
| `src/lib/styles/app.css` | Design tokens (cream and forest in the light theme, forest night in the dark) and the shared building blocks, which [design/README.md](../design/README.md) lists |

## Screen tests

With a station running (the demo: `uv run wrennie demo --data ../.data/demo` then `wrennie serve`):

```bash
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci   # no browser download: tests use the one you have
WRENNIE_BROWSER=msedge npm run test:e2e      # or chrome
```

Every screen (the setup wizard's too) at 1440 px, in dark mode and at 375 px: nothing runs off the side, nothing errors in
the console, and axe finds no serious accessibility problems.

## The installable app

`src/service-worker.ts` keeps the app and the last Today, Birds, Insights and Station answers for
offline use (never sign-in, live audio, recordings or settings), shows a Reload prompt for a new
version, and shows alerts sent to this browser. `static/manifest.webmanifest` and `static/icons`
make it installable.

The design (its principles, colors, type and building blocks) is in [design/README.md](../design/README.md).
