<div align="center">

# Wrennie

### Bringing nature closer

Hear which birds are singing in your yard, day and night, on a Raspberry Pi of your own.<br>
Wrennie is the next version of [BirdNET-Pi Enhanced](https://zach7036.github.io/BirdNET-Pi-Enhanced-Version/).

[Website](https://zach7036.github.io/wrennie/) · [Install](#install) · [Coming from BirdNET-Pi](#coming-from-birdnet-pi-or-birdnet-pi-enhanced) · [Get help](#help)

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

## What it does

- **Today** shows what's new and which birds are singing now, with their photos.
- **Live** shows the sound from your microphone and lets you listen in.
- **Journal** lists every detection by day, each with its recording.
- **Birds** has a page for every bird you've heard, with its best recordings, when it's here and
  when it sings.
- **Insights** covers arrivals, the dawn chorus, your station's records and the year in birds. Each
  page explains how its results were measured.
- **Review** asks you about the few detections that are worth a second listen, and Wrennie learns
  from your answers.
- **Alerts** go to your phone, email or computer, or to Home Assistant and more than 100 other
  services.

Wrennie uses BirdNET+ V3.0, the newest BirdNET model, which can recognize nearly 10,000 bird species.
It also knows which birds are reported near you. A likely bird counts right away, and a new one that's
unusual for your area waits for your approval. If one bird keeps being detected by mistake, you can
raise the minimum score for just that bird.
([Read more](https://zach7036.github.io/wrennie/features.html#sure).)

| The Journal | A bird's page |
|---|---|
| <picture>  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/journal-dark.webp">  <img src="docs/pictures/journal.webp" alt="The Journal: a week of days to choose from, the day in a sentence, and its birds hour by hour"></picture> | <picture>  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/bird-dark.webp">  <img src="docs/pictures/bird.webp" alt="The Northern Cardinal’s page: its photo, its best recording, and when it was heard"></picture> |

The pictures are of a demo station. [Who took the photos in them](https://zach7036.github.io/wrennie/credits.html#photos).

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
