> [!IMPORTANT]
> **Not released yet.** Wrennie 1.0 is nearly ready and is still being tested. There is nothing to
> install yet, and the links to its website start working when it is out.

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

Wrennie listens to your yard around the clock, names the birds it hears with
[BirdNET](https://birdnet.cornell.edu/), and keeps their songs. You see who is singing now, look back
over any day, and learn when each bird comes, sings and leaves. It all runs on your own Pi: no
account with anyone, no subscription, and what it records stays at home.

## What it does

- **Today** says what is new, with the birds singing now and their photos.
- **Live** shows the sound as it comes in, and plays it.
- **Journal** is every detection, day by day, each with its recording.
- **Birds** has a page for every bird you've heard: when it comes, when it sings, its best recordings.
- **Insights** finds the arrivals, the dawn chorus, the records and the year in birds, and says how
  each was measured.
- **Review** asks about the few detections worth a listen. Your answers teach it.
- **Alerts** go to your phone, your browser, email, Home Assistant and a hundred other places.

It names birds with BirdNET+ V3.0, the newest BirdNET model, which knows nearly 10,000 of them. It
also knows which birds are reported near you: a likely one counts right away, and a new one that is
less likely waits for your yes. If one bird keeps being wrong, that bird alone can need a higher
score. ([More about that](https://zach7036.github.io/wrennie/features.html#sure).)

| The Journal | A bird's page |
|---|---|
| <picture>  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/journal-dark.webp">  <img src="docs/pictures/journal.webp" alt="The Journal: a week of days to choose from, the day in a sentence, and its birds hour by hour"></picture> | <picture>  <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/bird-dark.webp">  <img src="docs/pictures/bird.webp" alt="The Northern Cardinal’s page: its photo, its best recording, and when it was heard"></picture> |

The pictures are of a demo station. [Who took the photos in them](https://zach7036.github.io/wrennie/credits.html#photos).

## Install

You need a Raspberry Pi 4 or 5 with 2 GB of memory or more (4 GB is better), 64-bit Raspberry Pi OS
(Bookworm or newer), and a microphone: one on USB, or a camera on your network. It has been run on a
Raspberry Pi 5; other 64-bit Debian computers should do as well.

On the Pi itself, over SSH, or in your browser with
[Raspberry Pi Connect](https://www.raspberrypi.com/documentation/services/connect.html):

```bash
curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash
```

It shows what it will do and asks before doing it (type `y`, then Enter). When it is done it gives you a
link to open on your phone or computer, on the same network as the Pi. Your setup code is already in it,
and the setup takes a few minutes there. If the link doesn't open, your device may not find the Pi by its
name: type `hostname -I` on the Pi, and put the first number it answers in place of the name in the link
(like `http://192.168.1.20:8390/…`). New to this? Follow it
[step by step](https://zach7036.github.io/wrennie/install.html), or read
[everything the installer does](deploy/README.md).

## Coming from BirdNET-Pi or BirdNET-Pi Enhanced

The same line moves the station you have. Your history, your recordings, your reviews and your
settings come over; the old app is stopped, never removed; and Wrennie takes the microphone and the
address you already use. **Going back** is one button in Wrennie's settings, whenever you like.

On BirdNET-Pi Enhanced v2.9.0 or newer you don't need a terminal: use its **Move to Wrennie** page.

[How the move works, and where everything you knew is now](docs/BIRDNET_PI_PARITY.md).

## Updates

Wrennie looks for a new version each night and installs it by itself, or only tells you, as you
choose. Each one is checked for Wrennie's signature, a backup is made first, and an update that
doesn't start well is taken back by itself.

## Privacy

- What it hears is worked out on the Pi, and stays there unless you share it.
- A moment in which it hears a voice isn't recorded, unless you turn that off. (It goes by BirdNET's
  ear, which can miss a faint one. Live plays the microphone as it is, to the people you let in, unless
  you turn that off too.)
- It looks a few things up: photos and a few words about each bird (Wikipedia), the weather at your
  place (Open-Meteo, told your place to about a kilometer), and whether a new version is out
  (GitHub). Each has its own switch.
- Nobody can open your station without an account you made, or a link you shared.

## Help

- **Station → Check-up**, in the app, finds the usual troubles and fixes many of them.
- The [help page](https://zach7036.github.io/wrennie/help.html) has the rest.
- [Report a problem](../../issues), with the diagnostics file from the foot of the check-up. It leaves
  out your place, your addresses and your passwords. A security problem goes
  [somewhere private](SECURITY.md).
- [Ask or suggest something](../../discussions).
- To remove Wrennie: `sudo bash /opt/wrennie/uninstall.sh`. It asks first, and keeps what your
  station heard unless told otherwise.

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

Birds are named by BirdNET+ V3.0 (Apache 2.0), made by the K. Lisa Yang Center for Conservation
Bioacoustics at the Cornell Lab of Ornithology and Chemnitz University of Technology. Wrennie is not
made or endorsed by the BirdNET team. It is a new codebase, not a fork of BirdNET-Pi, whose authors
([mcguirepr89](https://github.com/mcguirepr89/BirdNET-Pi),
[Nachtzuster](https://github.com/Nachtzuster/BirdNET-Pi) and many others) showed what a bird station
on a Raspberry Pi could be.

[NOTICE](NOTICE) lists everything Wrennie works with that belongs to others, with its license; the
full texts are in [licenses/](licenses).
