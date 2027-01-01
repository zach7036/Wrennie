<div align="center">

# Wrennie

### Bringing nature closer

Hear which birds are singing in your yard, day and night, on a Raspberry Pi of your own.<br>
Wrennie is the next version of [BirdNET-Pi Enhanced](https://zach7036.github.io/BirdNET-Pi-Enhanced-Version/).

[Website](https://zach7036.github.io/wrennie/) · [Features](#highlights) · [Install](#install) · [Coming from BirdNET-Pi](#coming-from-birdnet-pi-or-birdnet-pi-enhanced) · [Get help](#help)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/today-dark.webp">
  <img src="docs/pictures/today.webp" alt="Wrennie’s Today page: a new bird heard this morning, the bird singing now with its photo, and the latest visits">
</picture>

</div>

> **On a Raspberry Pi 3B+ or a Zero 2 W?** Wrennie's model needs more memory than they have.
> [BirdNET-Pi Enhanced](https://github.com/zach7036/BirdNET-Pi-Enhanced-Version) runs on them, and
> [still gets updates](https://zach7036.github.io/BirdNET-Pi-Enhanced-Version/staying.html).

Wrennie listens to your yard around the clock, identifies the birds it hears with
[BirdNET](https://birdnet.cornell.edu/), and saves recordings of them. You can see which birds are
singing now, look back at any day, and learn when each bird arrives and leaves. Everything runs on
your own Pi. There's no online account or subscription, and your recordings stay at home.

## Highlights

- **Listens day and night** and identifies birds with BirdNET's newest model, which can recognize
  nearly 10,000 species
- **Shows the sound live,** with each bird's name above its call
- **Keeps a journal of every day,** with recordings you can play
- **Has a page for every bird,** with its photo, its best recordings, and when it's here and when it sings
- **Shows you the patterns,** including arrivals, the dawn chorus, records and your year in birds
- **Sends alerts** to your phone, email or computer, with no app to install
- **Reduces false detections.** A new bird that's unusual for your area waits for your approval
- **Works with several microphones** and network cameras at the same time
- **Can be shared.** Give each person an account, or send friends a link
- **Backs itself up every night** and can install updates automatically
- **Works on any screen.** Use it on a phone, tablet, computer or TV, in light or dark
- **Is private.** There's no online account or subscription, and your recordings stay at home

## What it does

The picture at the top is **Today**, the first page you see. It shows what's new, which bird is singing
now, and every bird heard so far. These are the other main pages.

### Live

- See the sound as it comes in, with each bird's name above its call.
- Listen from any page, or in other apps and speakers.
- Play high notes lower, if they're hard for you to hear.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-live-dark.webp">
  <img src="docs/pictures/page-live.webp" alt="The Live page: the sound of the last 20 seconds as a picture, with a White-throated Sparrow’s song marked and other birds calling after it">
</picture>

### Journal

- Look back at any day, with every visit on a timeline.
- Press a bar to hear that visit, or **Play the day** to hear the clearest recording of each bird.
- See sunrise, sunset and the weather next to the birds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-journal-dark.webp">
  <img src="docs/pictures/page-journal.webp" alt="The Journal: a week of days to choose from, the day in a sentence, and its birds hour by hour">
</picture>

### Birds

- Every bird you hear gets its own page, with its photo and best recordings.
- See the hours it sings, the weeks it's here, and your own notes.
- Choose its alerts, or raise the score it needs if it's often detected by mistake.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-bird-dark.webp">
  <img src="docs/pictures/page-bird.webp" alt="The Northern Cardinal’s page: its photo, its best recording, and when it was heard">
</picture>

### Insights

- Read the week's most interesting findings in plain language.
- See which birds are arriving, which have gone quiet, and which sing first each morning.
- Chart any bird over any dates, and download the numbers.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-week-dark.webp">
  <img src="docs/pictures/page-week.webp" alt="This week, in Insights: a new Evening Grosbeak, two birds that are back, a big night and a busy day">
</picture>

### Review

- Listen to a few recordings and say whether each bird is right. It's optional.
- A new bird that's unusual for your area waits here for your approval.
- Wrennie learns from your answers, including which sounds aren't birds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-review-dark.webp">
  <img src="docs/pictures/page-review.webp" alt="The Review page: a recording to play, the question “Do you hear a Pileated Woodpecker?” and four answers">
</picture>

### More pages

Select a picture to see it larger.

<table>
  <tr>
    <td width="50%" valign="top">
      <b>All your birds</b><br>Search, sort and filter every bird you've heard<br><br>
      <a href="docs/pictures/page-birds.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-birds-dark.webp"><img src="docs/pictures/page-birds.webp" width="100%" alt="The Birds page: a card with a photo for every bird heard"></picture></a>
    </td>
    <td width="50%" valign="top">
      <b>Seasons</b><br>Birds arriving, gone quiet, and to listen for next<br><br>
      <a href="docs/pictures/page-seasons.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-seasons-dark.webp"><img src="docs/pictures/page-seasons.webp" width="100%" alt="The Seasons page: three lists of birds"></picture></a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Daily song</b><br>Who sings first, and the best time to listen<br><br>
      <a href="docs/pictures/page-daily-song.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-daily-song-dark.webp"><img src="docs/pictures/page-daily-song.webp" width="100%" alt="The Daily song page: when each bird starts singing, measured from sunrise"></picture></a>
    </td>
    <td width="50%" valign="top">
      <b>Year &amp; records</b><br>Your bird list, streaks and records<br><br>
      <a href="docs/pictures/page-year.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-year-dark.webp"><img src="docs/pictures/page-year.webp" width="100%" alt="The Year and records page: the bird list growing over a year, and eight records"></picture></a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Weather</b><br>How rain, wind and temperature affect birdsong<br><br>
      <a href="docs/pictures/page-weather.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-weather-dark.webp"><img src="docs/pictures/page-weather.webp" width="100%" alt="The Weather and song page: how much quieter birds are in rain and wind"></picture></a>
    </td>
    <td width="50%" valign="top">
      <b>Reports</b><br>Any week, month or year, ready to print<br><br>
      <a href="docs/pictures/page-reports.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-reports-dark.webp"><img src="docs/pictures/page-reports.webp" width="100%" alt="A weekly report: its numbers, and the birds heard each day"></picture></a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Recordings</b><br>Find, play, download or pin any recording<br><br>
      <a href="docs/pictures/page-recordings.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-recordings-dark.webp"><img src="docs/pictures/page-recordings.webp" width="100%" alt="The Recordings page: a list of recordings with filters"></picture></a>
    </td>
    <td width="50%" valign="top">
      <b>Check-up</b><br>Finds common problems and can fix many of them<br><br>
      <a href="docs/pictures/page-checkup.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/page-checkup-dark.webp"><img src="docs/pictures/page-checkup.webp" width="100%" alt="The Check-up page: “Everything is working.” and a list of what was checked"></picture></a>
    </td>
  </tr>
</table>

The pictures are of a demo station. [Who took the photos in them](https://zach7036.github.io/wrennie/credits.html#photos).

### And everything else

- **Listening.** Use several USB microphones and network cameras at the same time. When someone is
  talking, birds heard at that moment aren't counted and no recording is saved.
- **Fewer false detections.** Wrennie knows which birds are reported near you each week. A detection log
  shows every score and whether it counted. ([Read more](https://zach7036.github.io/wrennie/features.html#sure).)
- **Alerts.** Choose which birds and how often, set quiet hours, and get a daily summary or a weekly
  report. Alerts can also go to Home Assistant and more than 100 other services.
- **Sharing.** Give each person an account and choose what they can change. Share one page or the whole
  station with a link.
- **Wall display.** Show the latest bird full screen on a TV or a spare tablet.
- **Your data.** Save your detections as spreadsheets, share them with BirdWeather, or use the API in
  your own programs.
- **Your way.** Choose light or dark, Fahrenheit or Celsius, and bird names in more than 30 languages.
- **Backups and updates.** Backups are made every night. Updates are signed, and the station goes back to
  the old version if one fails.

The website [shows more of each feature](https://zach7036.github.io/wrennie/features.html).

## On your phone

Every page works on a phone too. You can add Wrennie to your home screen, and it opens like an app.

<p align="center">
  <a href="docs/pictures/phone-today.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/phone-today-dark.webp"><img src="docs/pictures/phone-today.webp" width="24%" alt="Today on a phone"></picture></a>
  <a href="docs/pictures/phone-bird.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/phone-bird-dark.webp"><img src="docs/pictures/phone-bird.webp" width="24%" alt="The Northern Cardinal’s page on a phone"></picture></a>
  <a href="docs/pictures/phone-journal.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/phone-journal-dark.webp"><img src="docs/pictures/phone-journal.webp" width="24%" alt="The Journal on a phone"></picture></a>
  <a href="docs/pictures/phone-week.webp"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/pictures/phone-week-dark.webp"><img src="docs/pictures/phone-week.webp" width="24%" alt="This week on a phone"></picture></a>
</p>

## What's new compared with BirdNET-Pi Enhanced

| | BirdNET-Pi Enhanced | Wrennie |
|---|---|---|
| **BirdNET model** | V2.4, with more than 6,000 species | BirdNET+ V3.0, with nearly 10,000 species |
| **Listening** | 15-second recordings, one after another | Continuous |
| **A new bird that's unusual for your area** | Left out, or counted like any other bird | Waits for your approval |
| **Alerts** | Through Apprise | On your phone, by email or on your computer in a few steps, plus Home Assistant and Apprise |
| **Who can open it** | Anyone on your network, with one password for the settings | Only people with an account, or with a link you shared |
| **Updates** | With a button, or automatically | The same, and the old version comes back if an update fails |
| **Future updates** | Fixes and small additions | New features and improvements |

Most of what you used in Enhanced is here too. See [where to find everything](docs/BIRDNET_PI_PARITY.md),
or read the [full comparison](https://zach7036.github.io/wrennie/compare.html).

## Get an alert when a new bird visits

When your station hears a new or unusual bird, your phone tells you moments later, wherever you are.
Setting it up takes about a minute, and there's no app to install. In Wrennie, open **Settings →
Notifications** and choose **My phone**, then point your phone's camera at the code on the screen. It
works on iPhone and Android.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/phone-alerts-dark.webp">
  <img src="docs/pictures/phone-alerts.webp" alt="Wrennie’s Notifications page with a code to scan, and in front of it a phone with two alerts: Cedar Waxwing is new here, and Rose-breasted Grosbeak is back after 221 days">
</picture>

## Install

You need a Raspberry Pi 4 or 5 with 2 GB of memory or more (4 GB is better), 64-bit Raspberry Pi OS
(Bookworm or newer), and a USB microphone or a camera on your network. Wrennie has been tested on a
Raspberry Pi 5. Other 64-bit Debian computers should also work.

On the Pi itself, over SSH, or in your browser with
[Raspberry Pi Connect](https://www.raspberrypi.com/documentation/services/connect.html):

```bash
curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash
```

The installer shows what it will do and asks before it starts. When it's done, it gives you a link with
your setup code already filled in. The setup takes a few minutes. New to this? Follow the
[step-by-step guide](https://zach7036.github.io/wrennie/install.html), or read
[everything the installer does](deploy/README.md).

## Coming from BirdNET-Pi or BirdNET-Pi Enhanced

The same command moves your existing station. Your history, recordings, reviews and settings come with
you, and BirdNET still identifies your birds. Wrennie uses the same microphone and web address. The old
app is stopped, but it isn't removed. You can **go back** at any time with one button in Wrennie's
settings.

On BirdNET-Pi Enhanced v2.9.0 or newer, you don't need a terminal. Use its **Move to Wrennie** page.

[How the move works, and where to find everything in Wrennie](docs/BIRDNET_PI_PARITY.md).

## Updates

Wrennie checks for a new version every night. It can install updates automatically, once they've been
out for a day, or just tell you about them. Before installing one, it checks Wrennie's signature and
makes a backup. If the new version doesn't start properly or gets no sound from your microphone, the
station goes back to the old one.

## Privacy

- Sound is analyzed on your Pi and stays there unless you share it.
- Moments when someone is talking aren't recorded, unless you turn this off. It can miss a faint voice.
- Wrennie gets a few things from the internet: bird photos and descriptions (Wikipedia), local weather
  (Open-Meteo, which only gets your approximate location), and whether there's a new version (GitHub).
  You can turn each one off.
- No one can open your station without an account you created or a link you shared.

## Help

- **Station → Check-up**, in the app, finds common problems and can fix many of them.
- The [help page](https://zach7036.github.io/wrennie/help.html) covers the rest.
- [Report a problem](../../issues), and attach the diagnostics file from the bottom of the check-up. It
  doesn't include your location, addresses or passwords. Please report security problems
  [privately](SECURITY.md).
- [Ask a question or suggest something](../../discussions).
- If the app doesn't open anymore, you can
  [restore a backup from a terminal](deploy/README.md#restoring-a-backup-by-hand).
- To remove Wrennie, run `sudo bash /opt/wrennie/uninstall.sh`. It asks first, and it keeps your
  station's data unless you choose to delete it.

## For developers

[Helping with Wrennie](CONTRIBUTING.md) comes first. You need [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer.

```bash
cd web && npm ci && npm run build && cd ..
cd engine && uv sync
uv run wrennie demo --live --data ../.data/demo
```

That makes **Maple Lane**, a demo station with a year of made-up history and birds that keep singing,
at <http://localhost:8390>; it prints the name and password to sign in with.

| | |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | How it is built, and why |
| [How Wrennie measures](docs/INSIGHTS.md) | The method behind every insight |
| [Engine](engine/README.md), [web app](web/README.md), [installer](deploy/README.md) | Working on each |
| [Design](design/README.md) | How the screens look and read |

## License and credits

Wrennie is source-available: its code, design and drawings are under the
[PolyForm Noncommercial License 1.0.0](LICENSE).

- **Free for any noncommercial purpose.** Personal and hobby use, study and research, and use by
  charities, schools, public research, public safety or health and environmental protection
  organizations, and government. You may change Wrennie and share it, changed or not, as long as
  whoever gets it from you also gets the license and the notice below.
- **Anything commercial needs the owner's permission first.** That means selling Wrennie, or using
  it in a business or as part of a paid product or service. Ask by opening an issue here.

Required Notice: Copyright 2026 Zach Waddle (https://zach7036.github.io/wrennie/)

Birds are identified by BirdNET+ V3.0 (Apache 2.0), made by the K. Lisa Yang Center for Conservation
Bioacoustics at the Cornell Lab of Ornithology and Chemnitz University of Technology. Wrennie is not
made or endorsed by the BirdNET team. It is a new codebase, not a fork of BirdNET-Pi, whose authors
([mcguirepr89](https://github.com/mcguirepr89/BirdNET-Pi),
[Nachtzuster](https://github.com/Nachtzuster/BirdNET-Pi) and many others) showed what a bird station
on a Raspberry Pi could be.

[NOTICE](NOTICE) lists everything Wrennie works with that belongs to others, with its license; the
full texts are in [licenses/](licenses).
