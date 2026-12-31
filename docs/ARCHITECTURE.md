# Architecture

> **This page is for people working on Wrennie's code.** To use Wrennie, see
> [what it does](https://zach7036.github.io/wrennie/) or [how to install it](https://zach7036.github.io/wrennie/install.html).

How Wrennie is built, and why it is built so. For whoever works on it, or wants to know what a station
does with what it hears.

## Overview

```
USB mic · RTSP camera · network mic
          │ raw PCM
          ▼
┌─────────────────── wrennie-engine ───────────────────┐
│ capture ─► ring buffer (minutes of audio per source)│
│   ─► sliding windows ─► model runtime (LiteRT)      │
│   ─► event builder (merge windows into one event)   │
│   ─► filters: range · privacy · noise · rules       │
│   ─► calibration ─► counted, asked or set aside     │
│   ─► SQLite (WAL) + Opus clips ─► outbox            │
│   ─► event stream (local socket)                    │
└─────────────────────────────────────────────────────┘
          │                         │
          ▼                         ▼
┌──── wrennie-web ────┐     ┌──── outbox worker ────┐
│ REST /api/v2       │     │ BirdWeather · MQTT/HA │
│ SSE  /api/v2/stream│     │ push · Apprise · hooks│
│ static web app     │     └───────────────────────┘
└────────────────────┘
          │ JSON + live events
          ▼
Installable web app — phone · desktop · TV · e-ink
```

Two supervised services instead of today’s twelve: **wrennie-engine** (capture, analysis, storage)
and **wrennie-web** (API, live events, the app). If the web side crashes, recording never stops.

## Stack

| Layer | Choice | Why |
|---|---|---|
| Engine and API | Python 3.12+, FastAPI, uvicorn | The machine-learning ecosystem (calibration, embeddings, small custom classifiers) is Python-native; inference itself runs in native code, so speed is fine on a Pi |
| Model runtime | LiteRT (TFLite), which BirdNET+ V3.0 ships as; ONNX Runtime or OpenVINO later for models that need them | Proven on a Pi, arm64 wheels exist, and one runtime keeps installs small |
| Data | SQLite in WAL mode, numbered migrations, rollup tables | Zero administration, fast, safe for many years of data |
| Web app | SvelteKit (static build) + TypeScript + design tokens | Small and fast on phones; the Pi serves only JSON and files |
| Charts and audio | Custom SVG, uPlot for long time series, Web Audio for playback | Light, themeable, accessible |
| Packaging | Pinned lockfile (uv), signed release bundles, an installer that checks them | Reproducible installs, no dependency drift |

## The engine

**Capture.** Each source is a child process that emits raw PCM: `arecord` or PipeWire for local
microphones, `ffmpeg` for RTSP and network microphones (the system's, or the one the `ffmpeg` extra
brings on a computer without it). HTTP streams reconnect by themselves, any stream that stalls for 15
seconds is restarted, and a stream's known delay (a BirdNET-Pi's Icecast stream runs a few seconds
behind) is taken off its timestamps. PCM lands in a per-source ring buffer holding a
few minutes of audio in RAM (`engine.RING_SECONDS`: 3 minutes, about 35 MB for 48 kHz mono). Nothing
is written to the SD card until there is something worth keeping. Where sound is missing (a microphone
that cut out, a computer that couldn't keep up), no recording reaches across: it stops there.

**Which microphone.** A source says `default`, a device, or a stream. On a station set up from 1.0.2 on
(`Settings.usb_first`), `default` is a microphone plugged in over USB before the computer's own, unless
someone has said on the computer what its default microphone is and that one gives sound
(`soundcards.automatic`). A station from before keeps the computer's default. Settings → Listening
lists the connected ones by name (`GET /settings/microphones`). One that gives nothing but silence for
10 minutes (a stream: an hour) is reported as `silent_minutes`, and the check-up says so.

**Windows and inference.** Windows slide over the buffer with overlap (3-second windows every 1.5
seconds). A station records at 48 kHz, which is what people play back and what the spectrograms
show; each window is brought down to the model’s rate on its way in (32 kHz for BirdNET+ V3.0,
which runs one window at a time). The runtime runs at a lower CPU priority than capture, and a
bounded queue reports backpressure instead of silently falling behind. When about 20 seconds behind,
the engine checks every 3 seconds until it has caught up (`engine.BEHIND_S`): every second is still
heard once, where it would otherwise be lost.

**Nothing ends the listening.** A detection that can't be saved (the database held by another piece of
work for more than ten seconds, a full disk) waits in memory with its recording and is saved in its
turn (`Engine._keep`). An engine that ends for any other reason is started again within seconds
(`runtime.Listener`): the app shares its process, so systemd would see nothing wrong. And marking or
deleting a very common bird's whole history is done some thousands of detections at a time, with a
pause in which others can write (`Repository.breathe`). Settling the bird at the end, with its daily
counts, is one step, so that the counts are never half done: 1.3 s for 100,000 detections of one bird
on a PC, and a detection that has to wait for it is saved right after.

**Events.** A per-species builder opens an event on the first confident window, extends it while the
species keeps being heard, and closes it after a quiet gap (10 seconds, `detection.gap_seconds`, in
full: a song that starts within it belongs to the same event). A bird that sings on without a pause
is given a new event every 5 minutes (`longest_seconds`). What several microphones and streams hear
goes through one builder (`detect/joining.py`), so a bird they all hear is one event with the
clearest recording, whether it counts being decided by what any one of them heard alone;
`detection.count_together` turns that off for microphones far apart. When the computer's clock is
changed, what was singing is finished and what sings on is a new event, since neither its length nor a
pause could be told across the change. An event is clear by itself with two
windows, or with one very sure one (0.85 or more); a bird the station knows counts on a single
window (see "Standing and calibration" below). One event per vocalization bout replaces today’s one
row per 3-second chunk; visits group events further for the UI.

**Filters.**
- *How likely a bird is here* (`wrennie/likely.py`, Settings → Detection → "Which birds count").
  BirdNET's location model (Geomodel V4.1, `models.birdnet3.GeoModel`) gives every bird a number
  from 0 to 1 for the station's place in each week of the year, on the 48-week calendar
  (`(month − 1) × 4 + min(3, (day − 1) ÷ 7) + 1`): how often people there report it then. It is
  not the chance that the bird is there (0.5 is a bird on about one checklist in 45), and it is
  built from birdwatchers' lists, so it underrates what they seldom write down, night birds above
  all. The app shows it as 0 to 100, always with words. The station keeps the numbers for its
  place (`expected_species`; the birds the model knows at all in `placed_species`) and draws two
  lines through them (`settings.detection.counts_from`, 0.5, and `aside_under`, 0.1):
  from the first up a bird is *likely* and counts as soon as it is heard clearly, new to the
  list or not; under the second it is *unlikely*, and what is heard of it is **set aside**: kept,
  but not counted, not asked about and not told of, however sure the sound was; between the two
  it is *possible*: it counts if it is on the station's list already, and a new one waits for its
  owner's yes. Which side a detection fell is written on it as it is heard (`events.flags`:
  `out_of_range`, `less_likely`), by the week it was heard in, not today's. A bird the model
  doesn't know at all has no number and counts as before. A bird the model knows and expects
  nowhere within about 1,500 miles of the station (`likely.NEAR_KM`, 2,400 km) in *any* week of
  the year is **not listened for** at all (`settings.detection.leave_out_absent`, on as a
  station comes; `likely.absent`): no detection, no recording, nothing set aside. V3.0 names
  some twelve thousand birds from all the world, and most of what a station set aside was a bird
  of another continent, named in the wind or in another bird (in eight days, one station in North
  America set aside 1,034 recordings of 299 birds, a Tawny Owl, a Common Quail and an Australian
  Boobook among the commonest). Those aren't worth filing, but a bird from a few states away
  could wander in and has to be heard: so the rule goes by distance, not by the station's own
  place alone. When the station works out its numbers
  (`Engine.refresh_expected`, once for a place and a model) it also asks the model about some
  thousand places on eighteen rings around it (none of the area is sixty miles from the nearest), in
  sixteen weeks of the year, and keeps every bird expected at one of them (`near_species`). It asks
  a little at a time, in moments when the listening has nothing to do (`Engine._go_on_with_survey`:
  some minutes in all on a Pi 5); until it is done no bird is left out, and an update, which has three
  minutes to show that the station listens, doesn't wait for it. That happens on the station and nothing of it is
  sent anywhere. Such a bird is listened for as before, and set aside when it is heard. A bird
  its owner has said yes to, or put on Always allow or Listen only for, is listened for
  whatever the model says; the engine reads which birds those are with its other rules, every
  minute. A station told to set no bird aside leaves none unheard either, and so does one the
  model expects fewer than thirty birds near (it is no guide there). What was set aside before
  the rule stays where it was. When the numbers or the lines change,
  everything heard before is gone through again a bird at a time (`likely.look_again`, the
  `likely` job): history brought over from BirdNET-Pi Enhanced included. Raising the first line
  leaves the birds on the list there; lowering it counts what waited between the two.
- *Privacy gate.* The model also names human voices. A window with one in it, and the windows on
  either side, count no birds, and no recording holds any of it. A voice's score is taken as the
  model gave it: the station's sensitivity, which bends every score for the birds' sake, can't turn
  the filter down with them. (With the sensitivity turned up, a voice whose bent score falls short
  of the bar leaves the birds counted and only the sound out.) It is as good as the model: a faint
  or distant voice can be missed, and what the app says of it says so.
- *Noise gate* for wind, rain and clipping, reported as station health.
- *Rules*, one per bird (`species_prefs`): **never** counted; **always** counted, however unlikely it is here
  (always listened for, never set aside, never made to wait); or one of the birds the station listens **only** for (with any such bird, every other is
  ignored, and "never" still wins). A bird can also be counted from a score of its own in place of
  the station's (`min_conf`). Admins set them on a bird's page ("Manage this bird", last on it) or all together in Settings →
  Detection → Which birds, for any bird BirdNET knows, heard here yet or not; the engine takes a
  change up within seconds.
- *A bird's own score and what was heard before it was set* (`species_prefs.score_past`). A score
  holds for what is heard from then on: a sound under it isn't recorded. An admin can have it hold
  for earlier detections too, on the bird's page, where how many that is about is said first
  (`queries.under_own_score`). `Repository.resettle` then holds back what the station itself heard
  that nobody has answered and that scored under it: `unconfirmed`, with `under_score` in
  `events.flags`. Nothing is deleted, those recordings keep their protection from tidying, Review
  doesn't ask about them, and they don't make their bird known here. Taking it back, or giving the
  bird the station's score again, gives each exactly the standing it had
  (`tests/test_own_score.py` does so for made-up histories of every kind of detection). What came
  over from a BirdNET-Pi is left as it was counted there: another model scored it.
- *Other sounds* (on as a station comes; a switch): BirdNET's classes that aren't birds (dog, engine, siren, fireworks,
  gun, power tools) are noted in `other_sounds` when they clear the same bar a bird must. They are
  kept in a table of their own, so nothing that counts birds can include them. The three
  clearest of each kind in each hour are recorded (`engine._keep_sound_recording`, files under
  `clips/sounds/`, apart from the birds' own), so the station's owner can hear what it took for a
  dog: the Journal's bars open the hour (`GET /days/{date}/sounds`, `GET /sounds/{id}/clip`).
  Two hours running stand side by side there, each narrower than a fingertip: so the open hour has
  full-size Earlier and Later buttons to its neighbors, and a sound's strip is one stop for the Tab
  key, with the arrow keys to go along it (`HourBars.svelte`).
  Those recordings are cleared after 30 days by the `trash` job, and none is made while
  recordings aren't being kept. The human classes are never noted or recorded, with or without
  this, and a recording of another sound stops short of a window with a voice in it.

**Standing and calibration.** What a bird has shown of itself, and what its owner has said of it,
shape what counts (`store.queries.species_standing`). A bird is *established* once it has been
heard clearly on two days (a detection that was clear by itself: enough windows, or one very
sure), or confirmed: a yes to one of its recordings, or its owner's word that it's here ("Is
this bird here?", stored per species in `species_verdicts`). It then counts on one detection.
(Detections held back for how likely the bird was don't count toward that.) Asking two windows of
a known bird too was tried and dropped before any station had it: a call of a second
lies whole in one window two times out of three, so birds that call now and then (owls, hawks, a
kingfisher) would go missing on many days, while most false birds marked by ear on one station
had two windows or more (8 of 10). What tells a gate from a bird is the *sound check*, below.
A bird is *on the list* once it has been heard clearly when it was likely here, or its owner has
confirmed it. A bird that is only possible in the week it is heard counts if it is on the list,
and otherwise waits for a yes. A bird that is unlikely that week counts only on its owner's
word ("It was here" in Review → Set aside, or a yes): given within `SEASON_DAYS` (30) of that day
in the year, in any year; or at any time of year when the location model knows no season for the
bird (it never calls it likely, `SEASONAL_FROM`, in any week). Being heard never does that for a
bird: it was three clear days once, earned for good, and a cuckoo and a wood thrush heard in
summer were then counted in December on BirdNET's word. And a bird its owner has left out
("Never count this bird" on its page, or a no to each recording Review played of it)
counts for nothing, however sure the model is, until that is taken back or a yes says
otherwise. That is its owner's word alone: **a no is about one recording**, and says nothing
of the bird. `Repository.resettle` re-applies a bird's standing to every detection no review
has decided, both ways, whenever its reviews or its owner's word change; the engine looks the
standing up again within five minutes, and counts what was held back of a bird that has come
to be known or let past since its last look. What it heard of a bird between its owner's word
on it and that look was settled by the old word, so it is settled again then: a bird said never
to be here stops counting, and one that has had its yes counts. So an answer can reach further
than the detection it was given to, and the app says how far: it comes back with `changed`, how
many of the bird's other detections count now and how many no longer do (see *Review, in its
own words* below). A database from before a rule changed is settled afresh once
(`Repository.reapply_standing`): by the `likely` job, a bird at a time, while the station listens.
Station accuracy measures the
station from the same answers: per-bird estimates pooled toward the station's share once a bird has
10 answers, and how often you agreed at each level of the model's confidence (see
[INSIGHTS.md](INSIGHTS.md)). Changing the model's scores from them (Platt scaling or isotonic
regression) stays a later, opt-in step: every adjustment logged, one switch back to the raw model.

**Answers.** The latest answer nobody took back stands for a detection (`queries.STANDING`), and
"can't tell" hands it back to the station to settle. *Undo* steps back one answer, to the one before
it; *take back* (Review → Your answers) leaves the detection with no answer at all. Three kinds of
answer go beyond yes and no (`Repository.record_review`, `review_visit`):

- **A different bird** ("No, another bird", which asks which: the one it may be mixed up with, any
  from the list, or "I don't know which", which only drops it) moves the detection to the bird
  named, as one a person identified, and keeps what the model said (`original_species_id`), so
  undoing puts everything back. Several birds are often heard at one moment, so the bird named may
  have its own detection there already. Then it counts once: had the model named it rightly, the two
  would have been one (the same microphone, no more than ten seconds apart), so the moved one is
  marked `counted_already` and left out of every count (`Repository._count_once`). It stays a yes to
  the bird (`queries.yes_sql`), and counts again if the bird's own stops counting: answered no,
  taken back or deleted. What was moved on a BirdNET-Pi stays as it was counted there. Detections
  moved before this was so are gone through once, after the update (`count_once`).
- **Not a wild bird** (a recording, a pet, the TV) takes the detection out of every count without a
  mark against the bird or the model: it is flagged `not_wild`, which keeps it out of the bird's
  standing and out of every accuracy figure. BirdNET-Pi's "Hide from statistics" is imported as this.
- **For the whole visit** gives the same answer to every detection of the bird's visit that no
  person has decided yet, never writing over an answer already given, and counts each day it
  touches once. Only the detection someone listened to is an answer of its own; the rest are marked
  as following it (source `visit`), so one listen is one check of the model however many detections
  it settled, and taking it back takes it back from them all.

**What Review asks** (`store/reviewing.py`). Review asks about a bird, not a detection, and only
about two kinds of bird:

- **One that waits for a yes**: it was only possible here when it was heard clearly, and it isn't
  on the list yet. Nothing of it counts until its owner says yes; then all of it does, from the
  day it first showed up.
- **One new to the list**: it was likely here, so it counts already (many owners can't tell calls
  apart and never review; their list mustn't wait on them). It is offered once, to be confirmed.
  The Birds page says of every bird whether its owner has confirmed it ("Confirmed by you") or
  not ("Identified by BirdNET").

Each is asked with its clearest recording. **Yes** confirms the bird, heard
alone or among others. **No, another bird** and **No bird at all** drop that recording only, and the next clearest is played, three at most (`TRIES`); said no to each,
the bird is dropped: nothing of it counts, and it is asked about again only when a clearly better
recording has come (`BETTER_BY`), a month later at the soonest (`AGAIN_AFTER_DAYS`). **Can't
tell** changes nothing and the bird isn't asked about again. Every answer comes back with what it
changed, and can be undone (`POST /reviews/{id}/undo`); undoing the no that dropped a bird gives
back what it had. A bird's own page can leave it out for good ("Never count this bird") or bring
it back; Review never does that.

Birds that are unlikely here are never asked about. They are listed apart (Review → Set aside,
`GET /review/aside`): what was set aside in the last 30 days (`PENDING_DAYS`), each with "It was
here", which counts it from then on in that season; and the birds dropped by their answers.

A new station asks nothing of a bird for being new in its first four weeks (`CALM_DAYS`): every
bird is new then. What came over from BirdNET-Pi Enhanced is judged by the same two lines, by
the week each detection was heard in: a bird only ever possible when it was heard waits for a
yes like any other, and since no recording of it may be left, Review lists those under the
questions ("less usual birds from BirdNET-Pi Enhanced") with "I have this bird" and "Leave it
out" (`reviewing.without_recording`).

**Birds BirdNET may be mixing up** (`wrennie/alike.py`; the `sound_alikes` job, and at the end of
an import). When one bird's sound is given two names, the two turn up at the same moment far more
often than chance would have it. For each bird heard on twenty occasions or more in the last
year, the job finds the other bird most often named within half a minute of its detections, and
keeps the pair (`sound_alikes`) when that is usual (half the time, at four times the rate for
any detection) or less often but far beyond chance (three times in ten, at ten times the rate),
and the other bird is heard at least three times as often. It finds pairs like a Eurasian Collared-Dove
beside a Mourning Dove, or a Red-headed beside a Red-bellied Woodpecker. It is a
reason to listen and never a verdict, since some birds do keep company, and it changes nothing
that counts: the question about such a bird says "This may be a mix-up" and puts the other
bird's recording beside its own (a question about one recording also has "No, …" naming that
bird among its answers), the list has it near the top, and its page says so.

**Spot checks** (`store/reviewing.py`, the `spot_checks` job at 00:20; off unless turned on in
Settings → Detection). Review asks about the doubtful detections, so the share of its answers that
are "yes" can't say how often the station is right. Each night the station picks a few of the
detections it counted the day before, each as likely as any other among those with a recording and
no answer, and asks about them at the end of a round (two at most, and none older than two weeks).
From twenty answers, Insights gives the share that were right with its likely range (see
[INSIGHTS.md](INSIGHTS.md)).

**The sound check** (`wrennie/soundcheck.py`, `models/sounds.py`; the `sound_check` job; off until
an admin turns it on at Station → Sound check). Most false detections are not one bird taken for another but no bird at all: a dog, a gate, brakes, the wind. Scores can't
tell them apart (the ones marked by ear on one station scored 0.85 and more), so each of the station's own
recordings is listened to again, and two things are asked:

1. *BirdNET itself* knows mammals and sixteen sounds of people's making. It says so when one of them
   scores at least 0.5 and no less than the bird.
2. *Its owner's answers.* BirdNET's own description of a sound (1,280 numbers) is kept for each
   recording. Once five recordings are marked "No bird at all" and five as birds, a recording nearer to
   the first kind than to any of the second is said to be like them. How much nearer it has to be is
   set by the answers themselves, each held against the others but never against one within the same
   hour, so that no more than one marked bird in fifty is taken for something else.

**It only labels.** A label changes no status and no count, sends or stops no alert, and shows on
Recordings and the detection's page with what it sounds like. The page asks for about 150
recordings to be marked by ear, in an order that is random and fixed (so what is marked is a fair
sample, whatever the check thinks, which is told only after the answer), and shows how many false
detections would have been caught and how many real birds lost. Setting detections aside by it
waits on those numbers. The answers are ordinary reviews: "No bird at all" and "another bird" are
reasons for a no (`reviews.reason`), and a plain no, which says only that it isn't that bird, is
no evidence either way.

**A bird that is often wrong is better helped by a score of its own.** Most of a
station's false detections tend to be of a few birds, so that is what the app recommends: in the pop-up (`scoretip.py`), in
Settings → Detection, and on this page. The labels go on as labels.

**Why a label is there is said where it shows.** "Might not be a bird" is easily taken for a
verdict, and it isn't obvious that a yes teaches it as much as a no: mark seven owls "No bird at
all" and no real one, and every owl is nearest to a false one. So a detection's page names the recording it is most like (`reasons[].like`) and
says when its bird has no yes to be held against (`real`); the Sound check page says what each kind
of answer teaches, and lists the birds with two or more "No bird at all" and no yes
(`soundcheck.without_a_yes`), with a way to look for a real one; and Review says under yes, as it
did under "No bird at all", that the sound is learned. (Not for a recording that came over from a
BirdNET-Pi: those aren't checked.) None of it changes how a label is worked out.

It runs in a process of its own, at a low priority and first in line to be stopped if memory runs
out, and only with memory to spare, so listening is never held up; what it has done is kept as it
goes. Where the database is taken for longer than SQLite waits (a memory card
putting away hundreds of megabytes), a run waits up to ten minutes to save, and one that still
can't ends there and goes on within the hour (`store.db.patiently`). Downloads of models are put on
the card 8 MB at a time, so they hold nobody up for long. A run that fails for another reason waits
a day before the next. `wrennie sound-check` runs it by hand. The page shows how long a recording
takes and the most memory it needed.

*A second model was tried and dropped*: Google's Perch 2, for one trial version. It is
408 MB, on stations that are often short of room and memory. On the first 249 recordings an owner
marked it caught none of the 16 that weren't birds. (Its limits were first guesses that it could
never meet; ones fitted to those same answers would have caught 12, against the 12 that the owner's
answers caught without it.) Its files are removed from a station that has them
(`models/install.py`: `RETIRED`).

**Clips.** An event's recording is its clearest window with as much sound before and after as the
station asks for (`storage.clip_seconds`, 3 to 15 seconds in all; 6 by default). It is cut from the
ring buffer only once every window that reaches into it has been scored, and cut short of any
window a voice was heard in, so no saved audio comes from a moment speech was detected, however
long the recording is. Where windows start less than half a window apart (an overlap of more
than 1.5 seconds, which a BirdNET-Pi may bring along), a voice two or more windows away can still
reach into the clearest one: the bird counts, and that window isn't kept. An event that closes sooner (a restart, the end of a file) gets what has
been scored so far, never audio no window has heard. Recordings are stored as Opus, which is much
smaller than today’s MP3-plus-PNG pair; spectrograms are drawn in the browser, so no images are
stored. A recording is kept only while there is room for it (see Storage, retention and backups).

**Outbox.** Everything that talks to the network — BirdWeather, MQTT, Apprise, webhooks — is a row
in an outbox drained by a worker with retries, backoff and pausing (see Notifications and
integrations). Capture never waits on the internet.

## Data model

| Table | Holds |
|---|---|
| `species` | Stable ids, scientific names, and each one's common name in the station's language (all renamed when the language changes); `kind` tells birds from other sounds. `species_names` is kept for names in several languages at once and holds nothing yet |
| `sources`, `models` | Audio sources; model name, version, checksum and parameters |
| `events` | UTC start/end in milliseconds plus the local offset, date and hour; species, source and model; best and mean confidence, how many windows agreed and where the clearest moment is; a second opinion's score, when there is one; what the station decided (`auto_status`) and what stands now (`status`); flags; whether it was heard live or imported; and the bird BirdNET first named, when someone has said it was another |
| `clips` | Path (named after the event's number, so renaming a bird never touches files, with letters no other file has), codec, length, pinned/protected; and a copy of its event's bird, time, day and confidence (kept right by triggers), so the Recordings library reads a page of recordings without walking every detection |
| `deleted_events`, `deleted_clips`, `deleted_reviews`, `deleted_note_links`, `deleted_legacy` | Recently deleted: detections taken out of `events` altogether, with everything needed to put them back for thirty days; `deleted_legacy` stays afterwards, so a BirdNET-Pi re-import doesn't bring them back |
| `reviews` | Answers: yes, no or can't tell, with a request id so a retried answer is recorded once; a no can name another bird or say why (`reason`: not a wild bird, not a bird at all, another bird nobody could name); who answered; and what ties a whole visit's answers together (`batch`). An answer taken back is marked, not removed |
| `review_birds`, `spot_checks` | What became of a bird's question in Review: dropped after a no to each recording played (with what it had before, so undoing gives it back), or left out of the list of birds with nothing to play; counted detections picked at random each night for someone to listen to, with how many each day's picks were drawn from |
| `species_verdicts` | Its owner's word on a whole bird: here ("Yes, I have this bird"), not here ("Never count this bird") or not sure |
| `sound_alikes` | For a bird BirdNET may be naming in place of another: the other bird, how often the two are named within half a minute, and how far beyond the usual that is |
| `sound_checks` | What the sound check heard in a recording: BirdNET's score for the bird and for the likeliest thing that isn't one, its best birds, its description of the sound (kept a month, or for good once the recording is answered), and the label with its reasons |
| `species_prefs` | Per bird: favorite, alerts (when it's news, every visit, the first of each day, only the first time ever, never), whether it is on the list of birds to hear about, its rule (auto, always, never, only), its own score to count from and whether that holds for earlier detections too |
| `other_sounds` | Sounds that aren't birds, when the station is asked to note them: what, when, how surely. Apart from `events`. The three clearest of a kind in an hour have a recording (`clip_path`), for 30 days |
| `deleted_recordings` | Recordings deleted on their own (their detections stay and still count), waiting thirty days like deleted detections |
| `daily_species`, `hourly_species`, `listening_hourly` | Rollups that keep every statistics page instant: each bird's counts by day and by hour, and how long each source listened in each hour |
| `near_species` | The birds the location model expects somewhere within about 1,500 miles of the station in some week of the year. A bird it knows that isn't among them is not listened for |
| `expected_species`, `placed_species` | How likely each bird is at the station's place in each week of the year, as BirdNET's location model has it (0 to 1; birds under 0.01 aren't kept), and which birds the model knows at all: one it doesn't has no number, and isn't held to the two lines |
| `notes`, `photos` | Notes on a bird or a detection; each bird's photo, with its author, license and source |
| `legacy_detections` | Which BirdNET-Pi rows have been brought in, so an import can be repeated without doubling anything |
| `weather_hourly` | Observations and their source, and which of an hour's fields the station's own sensors gave (`own`): those are never written over |
| `notify_targets`, `push_subscriptions` | Where alerts go, each with its level, quiet hours, wording and choices (addresses and tokens are in `secrets.json`); the browsers that asked for alerts |
| `outbox` | Pending network work |
| `job_state`, `insights_snapshots` | The background jobs' schedule, and the Insights pages they worked out |
| `users`, `sessions`, `api_tokens`, `share_links`, `audit_log` | Accounts, access and what was done with them |
| `user_prefs` | Each person's own choices: theme, units, clock, numbers, listening aids |
| `meta` | Small facts the station keeps about itself: what the listening engine last said, which job is leading, when setup was finished |

Rules: timestamps are UTC with the local offset stored beside them, so daylight-saving changes are
never ambiguous. Visits aren't stored: they are worked out when asked for, as a bird's detections
with no gap longer than the visit gap, so changing the gap changes every page at once. The
schema's version is SQLite's own `user_version`; migrations run when Wrennie starts, after a copy of
the database is set aside (`VACUUM INTO`, the two newest kept), and never inside a web request.
Reviewed false positives are excluded through one shared query layer, so every page agrees.

## Storage, retention and backups

- **Keeping recordings in check** (`wrennie/retention.py`). Three things can remove a recording,
  each only when its own setting says so, and the preview (`GET /storage/tidy`) says what each
  would remove now:
  - *Tidying* (off until an admin turns on "Tidy every night", beside what it would remove right
    now): every recording from the last 90 days stays; older ones are thinned to the best 3 of
    each bird in each month. It runs at 04:00, after the backup.
  - *A limit for each bird* (none unless one is set): each bird keeps its best recordings up to the
    limit, applied at 04:00 as well. Its pinned and noted recordings count toward it and always stay.
  - *Making room* (only when the station is set to thin old recordings when the disk is nearly
    full): the `space` job looks every five minutes, and with less free space than asked for
    (2 GB) it tidies as above, then thins the oldest months to one recording of each bird, then the
    recent months, stopping as soon as there is room (and a little to spare).

  "Best" means the same everywhere: confirmed by a person first, then the clearest, then the
  newest. Pinned recordings, ones with a note and a BirdNET-Pi's linked recordings are never
  touched, and detections always stay. Nor, by tidying or making room, are each bird's three
  best of all time (`retention.always_kept`: the three its page plays as "Best recording",
  "Runner-up" and "Also good"): the highest score isn't always the best to listen to, and with
  three kept the one that is has stayed. Only a limit for each bird can take one of those,
  being its owner's own word on how many. Settings → Recordings & photos gives each of the three a
  card of its own ("Tidying old recordings", "A limit for each bird", "When the disk is nearly
  full") and says the preview's count under the setting it belongs to. The station counts by
  what is saved, so tidying's count and the limit's are shown only while their settings stand as
  saved; changed, the card says to save first, and that nothing is removed before 04:00.
- **Room for new recordings.** Set the other way (the default), a nearly full disk removes
  nothing: the engine stops keeping new recordings while there is less free space than asked for,
  and starts again when there is room (`Engine.keeping_recordings`, looked up every half minute).
  Below 256 MB free no recording is kept whatever the setting, because a full disk would stop the
  database too. Detections are stored either way, and the Station page says which it is.
- **Deleting** (`wrennie/recordings.py`): a deleted detection leaves `events` for the `deleted_*`
  tables, so nothing that counts or lists detections can include it by mistake, and its recording
  moves to `<data>/trash/` (a BirdNET-Pi's own file is only unlinked, never moved). Recordings →
  Recently deleted puts it back, with its answers and notes, for thirty days; the 04:10 job then
  removes it for good. A new detection never takes the number of one still waiting there. A
  recording can be deleted on its own, too (one, several, or all of a bird's except its pinned
  ones): the detection stays and still counts, and the recording waits in `deleted_recordings` for
  the same thirty days. Put back after its detection was deleted, it joins that detection in
  Recently deleted. "Delete everything heard of it", under "Manage this bird" on a bird's page, moves all its detections there.
- **Other forms of a recording**: `GET /clips/{id}?format=wav|mp3` converts on request, and
  `?pitch=-12` gives the same recording an octave lower at the same speed (a phase vocoder in numpy,
  `audio/pitch.py`; a few tenths of a second per clip), for ears that have lost the high notes.
  Converted copies are kept in `<data>/cache/clips/` for two weeks (300 MB at most), each under a name
  that belongs to the very file it was made from. A browser may keep a recording too, but asks each
  time whether it is still the same (`ETag`): after a restore, a number can be another bird's.
  `/recordings.zip?ids=` streams several recordings with a list of what they are.
- **Backups** (`wrennie/backup.py`): nightly at 03:15 (weekly on Sundays), a consistent copy of the
  database made with `VACUUM INTO` while listening carries on, plus the settings and, only if asked,
  `secrets.json`, in one `.tar.gz` readable only by the station's user, with a manifest listing each
  file's SHA-256. Kept: 3 nightly, 2 weekly, 2 before updates, 2 before upgrades (the copies
  migrations make), 5 made by hand. One that is waiting to be restored, or is being restored, is never tidied away. A
  backup that won't fit is skipped and the Station page says so. The Backups page says which ones
  contain passwords.
- **Passwords after a restore** (`wrennie/passwords.py`). A backup without `secrets.json` leaves the
  station's own in place, and those are kept by a stream's name or by the number of the place an
  alert goes to, which every station counts from 1. So only what still fits is kept: a place's when
  it is the same place (its number, kind and the moment it was made, and its mail server or broker),
  a stream's or a camera's when its address is the same, and the station's own keys when the backup
  is of this station. The rest is taken out before anything else is moved, and nothing is sent to a
  place that has lost its password: the Notifications page and the check-up say to set it up again.
- **Restoring** checks every hash and the database's `integrity_check` first, refuses a backup
  made by a newer Wrennie than the station runs, and backs up what it replaces. `wrennie backup
  restore <file>` does it while Wrennie is stopped; from the app, a restore is staged and done at
  the next start, before anything opens the database. Files that are damaged, and what is left of a
  station whose database is gone, are kept as they are (`backup.keep_what_was`); when that can't be
  done, nothing is replaced. A backup whose passwords are damaged is restored as one without any.
- **Taken away stays taken away** (`auth/access.py`). People who were removed or turned off since
  the backup, share links and tokens that were turned off, and browsers that were signed out don't get
  their access back when it is restored, whichever kind it is. A station always keeps an admin, and
  with another station's backup everyone in it comes back.
- **An ordinary backup holds no recordings**, so restoring one turns the lists of them back and leaves
  the files. They then follow the lists (`recordings.follow_lists`, last thing in `backup.restore`): one
  deleted since the backup goes back from `trash/` and plays again, and one that is in Recently deleted
  again goes there. What is in `trash/` and in no list any more (made and deleted after the backup) is in no
  full backup, can be found again by undoing the restore, and is removed for good thirty days
  after it, or at once by "Remove all for good" (`recordings.purge_leftovers`).
- **The full backup** (`wrennie/fullbackup.py`) holds the recordings too: `GET /backups/full.tar`
  writes one ordinary `.tar` straight to whoever is downloading it, piece by piece, so nothing as
  large as a station's recordings is kept twice on its disk (only the database, the settings and
  the passwords are copied first, so that what is sent is one moment, whatever is saved meanwhile). In it, in order: a manifest with the hashes of the database
  and settings, those files, every recording the database knows, of birds and of other sounds and in Recently deleted (not
  whatever lies in the folder, nor what only plays from a BirdNET-Pi's own folder: the Backups page
  says how many those are, and where to keep copies of them first), the pictures, and last a list of each of those files
  with its size and SHA-256, worked out as it went past. A recording that is gone, or that can't be
  read to its end, doesn't stop the backup: that list names it as `missing`. A list of recordings
  that can't be read does: a backup without it would pass for a small station's. The recordings are
  read until the last moment of the download, so a full backup and starting over wait for each other
  (`FULL_LOCK`), and so do an ordinary backup and starting over.
- **Restoring from a file** (`POST /backups/upload`, the file itself as the body): one of the
  station's ordinary backups is kept beside the others; a full backup is read as it
  arrives, each file written into a folder of its own and nowhere else. Nothing in an uploaded file
  is trusted: only plain files with the names Wrennie writes are taken (no links, no folders, no
  path that climbs out), and every one must match its hash before the backup is called good. Until
  then nothing else changes: a restore that was already waiting stays. The recordings it holds are
  then compared with what its own database knows of: how many are missing, and how many are damaged
  (empty, or shorter than the size noted when they were saved).
- **Nothing is restored before someone has seen that.** A file that checks out is only offered
  (`restore-offered`, for the Backups page to show), and stays so however often Wrennie restarts.
  `POST /backups/restore/accept` stages it; `wrennie backup restore` asks. Each upload has an `offer_id`
  that the choice names: when another backup was sent meanwhile, the answer is 409 and nothing is
  restored or removed until that one has been seen. An incomplete backup can
  still be restored: the detections are all there. It then takes the station's place at the next
  start: database, settings and recordings (the recordings it replaces are not kept: a disk rarely
  has room for both).
- **Starting over** (`wrennie/startover.py`) is all or nothing too. In one transaction, during which
  no detection can be saved, the folders of recordings are moved out of the way and every table is
  emptied; only then are the folders removed. If the database can't be written to, they go back where they were. If the power
  goes in between, the next start finds what was moved, and removes it or puts it back by whether
  that transaction was done (`startover.emptied`).
- **A number is never given twice** (`repo.NUMBERED`: detections, recordings and answers), not even
  after a detection is deleted for good or the station starts over (`events.highest` and the others
  in `meta`): Recently deleted keeps rows under their numbers, and alerts, and the pages someone has
  open, go by the number of the last detection they were told of. Restoring an older backup does turn
  the numbers back with the database; so a recording's file is never found by number alone, and no
  recording ever takes another's place on the disk (`repo.recording_name`).
- **A restore is done whole or not at all** (`backup.put_back`). The room for it, with the copy of
  what it replaces, is asked about before it is staged, and before a full backup is sent. At the
  start, everything is put in place by renaming; whatever goes wrong, what was moved is moved back,
  Wrennie starts on the station as it was, and what was sent stays, with why it couldn't be done
  (`restore-problem`) for the Backups page. It is tried again only when asked for
  (`POST /backups/restore/again`): a restart weeks later mustn't put the station back by itself.
  A power cut part of the way through is different: `restore-pending` says it is `underway`, and
  the next start finishes it. (It used to forget the restore before doing it: one that failed
  stopped Wrennie from starting, and at the start after that, deleted the upload.) The tests break
  it at every rename there is, once by an error and once by a power cut.
- **A restore and an update wait for each other.** An update that is undone puts back the database it
  began with, but not the recordings a full restore would have replaced in between. So the updater
  refuses while `restore-pending` is there (asked again just before it changes over), the app and
  the nightly job don't ask for one, and no restore can be chosen while one is being installed
  (`releases.underway`; for two hours at most, and never past a restart of the computer, so a power cut in the middle doesn't block it).

## API and live updates

- **REST** under `/api/v2`, described by an OpenAPI document generated from the code, with a typed
  client generated for the web app. One error envelope, cursor pagination everywhere. The routes live
  in `engine/src/wrennie/api/routes/`, one module per part of the app, sharing an `AppContext` (the
  station's settings, the clock, a small pool of database connections, the Insights caches).
- **Server-sent events** at `/api/v2/stream`, resuming via `Last-Event-ID`; today they carry
  `detection` messages, with `visit.updated`, `review.changed`, `health` and `weather` planned. One
  idle connection replaces polling. A single reader per process fetches new detections once and hands
  them to every open page; under `wrennie up` the engine rings it as each detection is stored.
- **Today** (`routes/today.py`): `/now` is the whole of the Today page in one answer: the latest
  bird (`hero`), the day's numbers (`today`), each bird heard (`species`, with its hours, its day
  a quarter hour at a time and its latest recording of the day), the day from midnight to
  midnight a quarter hour at a time with the sun's times (`day`), the latest visits
  (`activity`), the day's `stories` (four at most) and every bird that is news today (`news`:
  a new bird, a rare visitor, one unusual for here, the biggest news
  first), what Review asks, and yesterday and last night for the hours before the
  day's first bird. `/events` is the detections themselves, newest first: all
  of them, only what counted (`counted`), or only what didn't (`held`), which is what the
  detection log reads.
- **Recordings and detections** (`routes/recordings.py`): `/recordings` pages through the library
  by time or by confidence (keyset cursors), filtered by bird, dates, confidence, pinned or answer;
  `/detections/{id}` is one detection with its visit, answers and weather; `/recordings/pin`,
  `/events/{id}/species` (a different bird, recorded as an answer so it can be undone) and
  `/detections/delete` with `/deleted/restore` and `/deleted/purge` are what people can do with them;
  `/recordings/delete` and `/deleted/recordings/restore|purge` do the same for recordings on their own.
- **Review** (`routes/review.py`): `/review/queue` is what Review asks about: `items`, each a bird
  with its clearest recording (`kind` "waiting": not counted until a yes; "new": counts already,
  offered once to confirm; "again": a dropped bird with a clearly better recording), which of its
  recordings this is (`recording`: `n` of `of`), how the bird has been heard, how likely it was
  here that week (`likely_then`, 0 to 100) and the bird it may be mixed up with (`like`); `total`;
  and `others`, the birds that wait for a yes with nothing left to play (`PUT` and `DELETE
  /review/left-out/{id}` leave one out of that list and bring it back).
  `POST /reviews` answers (`question` for an answer to a bird's question, `visit` for the whole
  visit, `reason` for a no) and says what the answer did: to the bird's other detections
  (`changed`) and to the question (`question`: confirmed, the next recording, dropped, and on how
  many days the bird counts now); `/reviews/{id}/undo` steps back and `DELETE /reviews/{id}`
  takes the answer back for good. `/review/answers` is the answers given, a line for each bird;
  `GET /reviews` the answers that stand, by what was said or by the day the bird was heard.
  `/review/aside` is what was set aside lately for being unlikely here, with the birds dropped by
  their answers; `POST /review/aside/{id}` is "It was here". `/review/spot-checks` is the counted
  detections picked to listen to. `POST` and `DELETE /species/{id}/verdict` give and take back
  an owner's word on a whole bird.
- **Reports and the year** (`routes/insights.py`): `/insights/reports?period=week|month|year&day=`
  is the report for the period that day is in (`insights/reports.py`), and `/insights/year?year=`
  a year with its months and the birds that stood out (`insights/year.py`). Both are worked out on
  request and kept until the next snapshot. The weekly alert is written from the same report.
- **Which birds** (`routes/birds.py`, admins): `/rules` lists the birds with a rule or a score of
  their own and sets one by scientific name; `/species/{id}/prefs` does it from a bird's page (a
  member may still favorite a bird or choose its alerts); `/species/{id}/delete` removes a bird's
  recordings or everything heard of it; `/expected` is what the location model expects this week,
  down to a 1% chance, so Settings can show what the filter lets through at any strictness, with
  how many birds the model knows and how many of them it never expects here (`known`,
  `never_expected`: the ones not listened for).
- **Compression and timing.** JSON is gzipped (audio, images and the event stream are not), and every
  API response carries a `Server-Timing` header; requests slower than half a second are logged.
- **Times and numbers each reader's way.** A sentence the station writes ("First heard at 6:12 AM",
  "1,204 hours compared") can't be written once for everyone, so times, large numbers, temperatures
  and wind are written as tokens (`{{t|06:12}}`, `{{n|1204}}`, `{{c|21.4}}`, `{{w|5.2}}`;
  `wrennie/fmt.py`) and filled in as the answer leaves (`FormatsMiddleware`), from the choices the
  app sends with each request (`X-Wrennie-Formats: clock=24;numbers=comma;temperature=c;wind=kmh`).
  A program that sends none gets the station's own choices. Stored Insights keep the tokens, so one
  stored page serves every reader; alerts are filled in with the station's choices as they go out.
  Everything else travels as data (timestamps, Celsius, meters a second) and the app formats it
  (`web/src/lib/format.ts`, `weather.ts`).

## Settings and live changes

- **Where they live.** `<data>/wrennie.json` holds the typed, validated settings with a *revision*
  number, written atomically. Passwords for streams live in `<data>/secrets.json` (readable only by
  the station's user): an address typed as `rtsp://user:pass@camera` is split on save, and the app
  only ever learns that a password is set. Every error message, log line and status is scrubbed of
  credentials (`config.redact`): names and passwords, everything of a camera's address after its
  host (many cameras keep a key there), and whatever in any address is called a user, a password or
  a key. What ffmpeg says of a stream is kept without the stream's address.
- **Saving.** `PUT /api/v2/settings` carries the revision the change started from. If someone saved
  in between, the answer is 409 with the newer settings; invalid values get 422 with a plain message
  per field. The answer lists what the change will redo, in order: the app only (name, live
  listening), the place (sunrise times, local dates and expected birds worked out again), what
  counts (visits, returns and rarities, counted the new way everywhere), recordings (new format for
  new clips), bird names, the detector's thresholds, the model, the sources.
  `POST /api/v2/settings/sources/test` listens to a microphone or stream for three seconds and says
  how it sounds, or what's wrong, in plain words.
- **Taking a change up.** The engine checks both files every two seconds and applies a change between
  windows (`Engine.reload`): new thresholds finish the events under way and carry on; a new model
  that fails to load leaves the old one listening and reports why; only the sources whose settings
  changed restart, each with its own stop, while the others keep capturing. The heartbeat carries
  the revision in use, so the app can say "Saved. The station is using these settings."
- **Said before it is saved.** Settings → Detection opens with "Current settings": what the station
  goes by at this moment, read from the saved settings and never from the controls under it (the
  score a bird counts at and in how many windows, from how likely a new bird counts by itself,
  under how likely a bird is set aside, how many birds have rules of their own, whether voices
  are left out and other sounds noted). Under it, "Which birds count" draws the scale from 0 to
  100 cut at the station's two lines, says each part in words, and shows how many of this week's
  birds are likely and how many possible at the lines being tried (`ExpectedBirds.svelte`,
  `GET /expected`). A control moved away from what is
  saved says under itself what saving will do ("When you save: a bird counts from 0.70 instead of
  0.75. The station catches more, and makes more mistakes."), so the consequence is read before
  Save is pressed, not found out after. Listening says it of turning the live sound off, and
  Recordings & photos of tidying every night. Two things don't wait for Save, and say so where
  they are: Which birds, last on Detection, where a rule applies at once; and Notifications,
  where a switch or a choice is kept as it is made and only a wording has a Save of its own.

- **Appearance and units.** `settings.appearance` holds the station's choices for everyone: theme,
  12- or 24-hour clock, how numbers are written, °C or °F, the wind's unit. Each is optional;
  "automatic" follows each person's device in the app, and the customs of the station's place (from
  its time zone's country) in what the station writes itself. The station's are set in Settings →
  Appearance & units, which shows how an alert will read. Each person can choose differently for
  themselves in Your account, and light or dark from the account menu on every page (`user_prefs`,
  `GET/PUT /api/v2/me/prefs`; `/auth/me` carries both, so the app has them before it draws
  anything); a share link's visitor keeps theirs on the device.
- **What counts.** `settings.counting` holds what the station means by three words, each with one
  meaning everywhere: a *visit* (detections of a bird with no gap longer than 5 minutes), *back*
  (heard again after 14 days away) and *rare here* (heard on 3 days or fewer in all the time the
  station has listened). Today, the Journal, each bird's page, alerts and Insights all read
  these (`store/queries.py`, `notify/news.py`, `insights/year.py`), so a change shows everywhere
  at once.
- **At once, not at the next round.** Changing which birds count (a bird's page, or Settings) bumps
  a counter the engine checks every two seconds, so the rule applies within seconds instead of at
  the next minute's reload. Moving the station, changing what counts or changing the language of
  bird names changes what Insights say, so the save asks for a fresh snapshot straight away and
  stored pages stop being served (`insights.basis` is part of their version). A change of language
  renames every bird, those heard long ago too.

## Finding things

- **Search everything** (Ctrl/⌘K, the search field in the bar along the top, or a phone's Search
  button) opens a panel in the middle of the window (`SearchEverything.svelte`): birds, days
  ("yesterday", "May 12"), pages, every setting (landing on its part of the page, marked for a
  moment), a few things to do, and what BirdNET-Pi called things, each kind under its own
  heading, with the keys that move, open and close along its foot. Before anything is typed it
  offers the places people go most. The places are listed in `web/src/lib/search.ts`. A bird's
  name finds any bird the BirdNET model knows, not only the station's own: each says where it
  stands beside its name ("On your list", "Not heard here yet", "Heard, not counted"), the
  station's own birds first (see "Birds never heard here" below).
- **Coming from BirdNET-Pi.** `web/src/lib/data/birdnetpi.json` lists what BirdNET-Pi called each
  setting, page, feature and tool, and where it is in Wrennie, or why it was left out and what to
  use instead. Search reads it, and [the guide](BIRDNET_PI_PARITY.md) is written from it
  (`engine/scripts/parity_doc.py`); a test keeps the two in step and checks that every place it
  points to exists.
- **The frame round every page** (`routes/+layout.svelte`). On a computer: a menu down the side
  (`Sidebar.svelte`: the mark, then Today, Live, Journal, Birds and Insights, then Review under
  "For you" with the number waiting, and at its foot the station, which says whether it is
  listening, its name and the weather, and opens the Station page; between the two, on every
  page but Today, which shows it itself, "Live activity": the day's latest visits a
  line each, as many as the window's height leaves room for and eight at most, each opening its
  bird, from one store the pages share, `lib/activity.svelte.ts`), and a bar along the top
  (`TopBar.svelte`: search, "Listen live", the bell, and the account's menu). The bar is beside
  the page and not part of it: the page's own content starts under it, which is where "Skip to
  content" lands. On a phone or tablet the bar along the top holds the mark, the station's
  name, and the same four things as round buttons (`MobileBar.svelte`), and five tabs run along
  the foot (`TabBar.svelte`: Today, Journal, Live, Birds, and More, which has everything else
  and wears the number waiting in Review). Sign-in, the first-run steps, a share link's first
  page and Display mode stand outside the frame.
- **The menu fits the window.** The menu down the side is as tall as the window. It holds few
  enough things to show whole, with no scrollbar and nothing squashed, in any window an
  ordinary laptop gives: about 736 px on a 1080p screen at 125%, 650 on 1366 × 768, 600 on
  1080p at 150%. Its rows are 42 px tall, 38 in a window of 645 px or less, and the empty
  stretch above the station is what gives way. The shortcut in the search field along the top
  is drawn as a key, tall enough to look like one and clear of the field's edges.
- **What was asked to play stays in reach** (`PlayerBar.svelte`, `lib/nowplaying.svelte.ts`,
  `PlayButton.svelte`). A play button anywhere in the app hands its recording to one player at
  the foot of the window, which stays from page to page until it is closed: the bird and when,
  a button to stop and start it, the recording's picture (a click jumps about in it), the time,
  half speed, and the way to the detection. One recording plays at a time, and a second press
  of the button that started it stops it. The microphone has no bar of its own: while it plays,
  the button along the top that started it is green and says "Stop listening", and that is all
  there is of it on any page but Live (the station's owner found a bar across every page too
  much for a sound that is simply on). The page keeps room for the
  bar under its last line (`--player-room`), and on a phone the bar is a slim strip above the
  tabs. It is dark in both themes, so it reads as one thing apart from the page.
- **The bell** (`NewsBell.svelte`, `lib/news.svelte.ts`) holds the day's news: a bird heard for
  the first time, one back after time away, a rare visitor, a regular gone
  quiet. A dot on it says there is something this device hasn't shown; opening it lists the
  day's stories, each a link to its bird or its detection, the unseen ones marked. What has
  been seen is remembered on the device by story, so a quiet day's old news isn't counted
  again. Its foot leads to the week's findings in Insights and, for whoever runs the station,
  to where alerts are set up.
- **A new bird, once** (`NewBirdMoment.svelte`). When the station hears a bird it has never
  heard before, the next person to open the app on each device is told by a card that rises in
  a corner of the window, above the player: its photo, its name, when it was first heard, its
  recording, and "Meet it". It is a card and not a dialog: it takes no focus and the page under
  it goes on working. It waits while a dialog is open, while a page has unsaved changes to ask
  about (a bar marked `data-asking`), and while the person is in Review, whose answers are in
  that corner; and it is put away with its button or Esc. On Today, whose headline is this
  very news with the bird's recording under it, the card doesn't rise: whoever opens the app
  there has been told. Each device is told of a bird once (remembered on the device); the news
  itself stays under the bell and on Today. The screen
  tests start as a device that has been shown it (`playwright.config.ts`), and one test starts
  as a new one.
- **Back returns to the same spot** (`lib/address.svelte.ts`). What a person chose on a page
  is in the page's address: the filter, the order, what was typed in a find box, the tab, a
  list opened to all of it, the day and the bird picked. `choices(usual, allowed)` gives a page
  its choices read from the address and a `set()` that writes them back (a choice at its usual
  value is left out, so a plain address is the page as it opens; typing replaces the address
  rather than adding a step to Back for every letter). The same file keeps how far each page was
  scrolled, by address, and puts it back when Back or Forward returns there, once the page's
  content has arrived. A link can so open a page already filtered (`/birds?show=unconfirmed`),
  and Back from a bird's page lands on the list as it was left. A link to one part of a page
  (`/birds/12#data`) waits for that part, and follows it while the pictures and charts that arrive
  above it push it down, until the reader scrolls (`land`).
- **Review, in its own words.** Three pages headed "Review", with a line under that saying what
  the page is for and the way to the other two (`ReviewTop.svelte`): To check, Your answers and
  Set aside. To check asks one question at a time: the bird ("Do you hear a Purple Finch?", and
  under it "Answer yes even if you also hear other birds or noises.", as most recordings have several), a
  chip saying where it stands ("Waits for your approval", "Counts already", "Not counted"), why it is
  asked in a line under that, its recording with which of the bird's recordings it is ("1 of
  3"), and four answers, each with what it does written under it (`ReviewAnswer.svelte`):
  "Yes, I hear it", "No, another bird" (which asks which one, or takes "I don't know which"),
  "No bird at all" and "Can't tell". Under them, quietly, the last one there is: it wasn't a wild
  bird (a recording, a pet, the TV). A no is about that recording alone: it is taken
  out, and the bird's next clearest plays. After three, the bird is set aside (nothing of it
  counts), not blocked: it is asked about again only when a clearly better recording comes, and
  at most once a month. Every answer says what it did ("Confirmed. 4 detections of it count
  now, on 3 days."), with Undo beside it (and the Z key), which gives back exactly what was
  there. Where the bird's number on the location model's scale is said, what it means comes
  first and the number follows with its scale ("people near you report it only now and then
  (31 on a scale of 0 to 100)", `lib/review.ts`): a bare "31 of 100" read as a count of
  something. Under the question, birds that wait for a yes with no recording left to play
  (imported history, mostly) are listed with "I have this bird" and "Leave it out". Spot checks
  (counted detections picked at random each night, for the station's accuracy) are the same
  page at `?show=spot`. The number beside Review in the menu is how many birds are asked about.
- **Your answers** (`review/answers`) lists the birds a person has answered about, what the
  answers came to for each, and, opened (`?bird=`), each recording with what was said of it:
  an answer can be changed or taken back there. **Set aside** (`review/set-aside`) lists the
  birds heard clearly in the last 30 days at a time of year when they are unlikely here (under
  the second line of Settings → Detection → Which birds count), with when, how often, and "It
  was here", which counts the bird now and for 30 days; and, apart from those, the birds set
  aside after a no to each recording played, with "Ask me again", which takes back the answer
  that did it (the engine names it: `dropped[].review_id`). The old addresses lead on:
  `/review/waiting` to Set aside, `/review/list` to `/birds?show=unconfirmed`.
- **The Birds page** (`routes/birds`) puts nothing over a bird's photo: its chips (new, back,
  night bird), its star and whose word it rests on ("Confirmed by you" or "Identified by
  BirdNET", on every bird) are in the card's text. The filters are All, This week, New and
  returning, Confirmed by you, Identified by BirdNET (the birds nobody has said yes to; in the
  address it is still `show=unconfirmed`), Heard once and Night, with two menus, Heard (any time, the
  last day, week, 30 days, 90 days, year) and Sort; all of it is in the address (`show`,
  `heard`, `sort`, `q`). The line under the page's name is short on purpose: how many species
  and since when ("196 species since March 2026"). The birds that wait for a yes are not among
  those, so they stand apart on a pill beside it ("22 more need your approval", the way to Review);
  how many the owner has confirmed is the number on that filter. The find box also finds birds
  that aren't on the list, under a heading of their own ("Not on your list") below the
  station's birds and never among them. Under "Identified by BirdNET" each card has "Yes, I have this bird", so
  several can be confirmed quickly with nothing to listen to; each yes has its Undo, and the
  card stays where it is. Export has a "Confirmed by you" column.
- **Birds never heard here.** A bird can have a page before the station hears it: it is an
  ordinary `species` row with no detections, which is on no list (every list counts days
  heard). Such a row is made when someone opens a bird found by name (`POST /birds/lookup`
  with a scientific name the BirdNET model or the location model knows; `GET /birds/search`
  finds them, saying of each whether it has been `detected` and whether it counts,
  `heard_here`), and for each bird Insights names under "Listen for next" when the snapshot
  is stored (`insights/snapshots.py`), so every line there opens a page. The page says "Not
  heard at <station> yet" and shows nothing of the station's own (no days, no recordings, no
  year of days heard): its photo and a few words about it, how likely it is here now, its
  alerts and where to read more. Photos and words are fetched for these rows too, after the
  station's own birds.
- **A bird's page** (`routes/birds/[id]`) opens on the bird: its photo, its name, a few words
  about it, the five facts, when it calls, its year (days heard but not counted are hatched)
  and its last visits, with "Its last day in the Journal". How the station treats it is one
  box, "At your station" (`BirdAtStation.svelte`), beside those when the bird counts and first
  on the page when it doesn't: where it stands in words (Counts, Waits for your approval, Set
  aside, Left out, Not counted yet) and why; "Confirmed by you", or "Identified by BirdNET" of a
  bird that counts and "Not confirmed yet" of one that doesn't; a line when the station doesn't
  listen for the bird, with why (a rule of its owner's, or the location model never expecting it
  within reach: `station.never_expected`, which the owner's yes ends); "Yes, I
  have this bird", with Undo in its place afterwards; how likely it is here now (Likely,
  Possible or Unlikely, the number with its scale, and the year in half-month bars against the
  station's two lines); its alerts; the score it counts from; "Never count this bird" ("Count
  this bird again" in its place afterwards: this is the one place a bird is left out by its
  owner's word, and what was heard of it is kept); and "Delete its recordings…", which asks
  first and says that only the sound goes. A rule given to the bird in Settings (never listen
  for it, always allow it, listen only for it) is said there with the way to change it. The
  page's part (Overview, Recordings, Patterns, Notes) is in the address.
- **A phone's bars read over anything.** The bars along the top and the foot of a phone are a
  little see-through, so what the page has behind them tints them. Their small words (the tabs'
  names, the station's) are drawn in the second ink, not the palest: with the darkest thing
  behind the bar, or the lightest in the dark theme, they still keep 4.5 to 1. In the palest
  grey they fell to 4.3 with a heatmap's deepest green under the tabs.
- **Listening anywhere.** The microphone's sound comes through one store
  (`web/src/lib/listen.svelte.ts`). A button in the bar along the top starts it and stops it
  from any page but Live: "Listen live" written out on a computer (`TopBar.svelte`), a round
  button on a phone (`MobileBar.svelte`, `ListenToggle.svelte`). Display mode has one among its
  own buttons. It is offered only where there is a microphone this person may hear
  (`listen.look()` asks as the app opens, and now and then). While the sound plays, Live's mark
  in the menus moves with its loudness (`LiveGlyph.svelte`), and the same button, now green,
  says "Stop listening": nothing else is added to the page. On Live the page itself is the
  microphone's player, so the bar's button is not shown there: one dark panel draws the sound,
  says in words how things
  stand (connecting, reconnecting, paused, not shared), and has the one gold button, Listen,
  with "Sound" beside it for everything that changes what is heard. The sound starts
  when a button that says so is pressed, and never because a page opened: Live shows the
  microphone without playing it when it is reached by the menu or by its address (the station's
  owner would rather ask for the sound than have it start). Once playing, the
  sound carries on from page to page, and through a page loaded afresh: that it was playing is
  remembered for as long as the tab is open, and `resume` starts it again where the browser
  allows sound without a new click (it does after a reload). Every button that stops it
  says "Stop listening"; Live's tooltip, like the bar's, says that what stops is the sound
  on this device and that the station itself keeps listening and recording. Pressing Listen
  moves nothing on the page: the line under "Listening" changes to say that the sound keeps
  playing from page to page. One connection serves the ears and Live's picture, closed when
  neither needs it; the last 25 seconds are kept (the picture shows the last 20 to 25 of them,
  as its width allows), so it is already drawn on return (and drawn again when it goes full
  screen).
- **The picture of the sound** (`LiveSpectrogram.svelte`) is drawn so that a call can be made
  out. Each pitch is measured against its own steady background (the hiss and hum a microphone
  always has), which falls quickly and rises slowly, so a steady noise sinks to the dark ground
  and what stands out of it is what is drawn; two or more looks at the sound go into each
  column, and each pitch is smoothed with its neighbors, which takes the speckle out; and the
  color runs from the ground through green to gold and almost to white for the loudest, where
  it was one pale ink. The picture moves about sixty pixels a second in a wide window, and may
  be up to 520 px tall. (The old app's picture filled the whole window, some 75 px to the
  kilohertz against 30 here, which is why its calls looked larger; Full screen does the same.)
  All of this is the picture only: the engine listens to the microphone's sound itself, never
  to what is drawn. Set beside BirdNET-Pi's picture of the same call on a real
  microphone, the ground was too light with hiss, so a sound now has to stand further above
  its background to be drawn at all, the range drawn is narrower, and the background is found
  sooner after the picture starts. It is tuned by eye: the numbers at the top of the file (how
  far above the background a sound must be, and how wide the range drawn) are the ones to adjust.
- **Only what counted is named on Live.** The names on the picture and the list under it
  ("Just heard") are counted birds only. Everything else the station kept, with its score and
  why it did or didn't count, is one press away: "Detection log", a card at the foot of Live
  (`routes/live/log`). It is the detections themselves, newest first under a heading for each
  day: the time, the bird, the score as a number with how many three-second windows it was
  heard in, "Counted" or "Not counted" with the reason in a few words, and a button that plays
  it. It can be narrowed to what counted or what didn't, takes in new lines as they are heard,
  and says at its head what it takes to count, in the station's own numbers. A reason is given
  from today's rules only where the line's own figures bear them out; an older line was judged
  by the rules of its day.
- **Listening aids, live.** One button on Live's panel, "Sound", opens everything that changes
  what is heard, in one place (`SoundMenu.svelte`): which microphone, the volume, Birdsong focus,
  evening out loud and quiet, and the pitch. None of it changes what the station hears or keeps.
  Each listener chooses which of the station's microphones they hear
  (`/api/v2/live/audio?source=`), may have loud and quiet evened out (a compressor in the browser's
  own audio graph), and may have the pitch lowered. The station does the lowering
  (`?pitch=`, `audio/pitch.py` `LivePitch`: the recordings' phase vocoder kept going from block to
  block, so a steady note stays steady across them), which works in any browser and over plain HTTP
  where an AudioWorklet would not. A lowered stream is a second connection for the ears; the
  picture goes on showing the sound as it is.
- **The microphone in other apps.** VLC, a network speaker or Home Assistant can't sign in, so an
  admin makes a *listening address* with "Play in other apps", a quiet button beside Live's name
  (`ListenElsewhere.svelte`): `/api/v2/live/listen.mp3?key=…` (the key may also be given as
  the password, for players that ask for one). The stream is MP3 at about 128 kbit/s, encoded by the
  sound library the station already has (`audio/mp3.py`; no ffmpeg) only while something is playing
  it, for at most four players at once.
- **The picture, held still.** Freeze stops Live's picture where it is, to look at a call that
  has just gone by; the sound and the listening carry on. It sits on the picture itself, in a
  lower corner the birds' names never reach, with Full screen in the other; the panel's top is
  left to Sound and Listen, and Display mode is beside the page's name. Let go, the picture is
  drawn again from the seconds kept, so the sound and the names line up.
- **Each bird named on its sound.** A bird's name stands on Live's picture at the start of the
  stretch of sound it was heard in, over a faint band that marks the stretch
  (`web/src/routes/live/+page.svelte`). Names never overlap (each keeps the row it was given as
  it crosses the picture) and never leave the panel (a name is held inside the edge while any of
  its sound is still showing). The station names a bird once its calls are over, so a name
  arrives some seconds after the last of them, and the panel says so; the gold name is the one
  named last.
- **The Journal's day** (`web/src/routes/journal`). Under the page's name stand seven days: the
  seven that end today, with today at the right-hand end, and further back seven at a time
  counted back from today (a week of the calendar put "Today" first on a Sunday, with six empty
  days after it). Each is a link with its name and number, a small picture of its hours
  (`HourBars.svelte`) and how many species it had; a day from before the
  station began is an outline that opens nothing. The arrows beside the date turn seven days, the date opens a calendar, and ← and →
  (a sideways swipe on a phone) turn a day. Then the day's story, one card: a sentence made only
  of what was counted (how many species, which bird sang first, which was heard most), three
  facts and no more (detections, the busiest hour, the weather: the rest is in the chart), and
  "Play the day", which plays every one of the day's birds at its clearest, in the order the day
  heard them, says which one is playing and when it was, and is "Stop" meanwhile; a line
  down the chart stands at the time of what is playing, and moves across the day one way as
  it goes. (It once played sixteen birds at most, in the order they were first heard, so the
  mark jumped back and forth over the day.) Then the chart, "Hour by hour": a line for
  each bird, the night's birds first and the day's in order of first song; each visit a bar as
  long as the visit lasted, darker the more detections it had and hollow where no recording was
  kept; over them the hours, the weather, the sunrise and the sunset, and "Find a bird in this
  day" to narrow the lines. What stands above the chart is kept short, so its first lines show on
  opening in a laptop's window (736 px tall, or 650). Birds heard clearly that day but
  set aside as unlikely here are named in one quiet line ("Set aside as unlikely this week: …
  See why", the way to Review → Set aside). The bird and the visit picked, an opened list and
  what was typed in the find box are in the address (`/journal/DATE?bird=ID`), so Back from a
  bird's page returns to the day and the visit. Under it are the ways to the day's
  recordings and to its detections as a spreadsheet, and last, apart from the birds, the other
  sounds the station noted that day: a row of bars for each, under the hours of the day, each
  bar saying its hour and its count on pointing at it.
- **A visit, kept in reach.** A visit picked on the Journal's chart comes to the reader: a slim
  bar that stays at the foot of the window while the chart is in it, and rests under the chart's
  last line at its end. It has the bird, when, the weather, how sure, "It's right" for whoever
  may answer, a button that plays, and the way to the detection; a visit of several detections
  opens there to each of them, with its time, how sure, Listen and the way to its own page.
  Picking a visit is asking to hear it, so its recording plays at once, as does a detection
  whose Listen is pressed (`PlayButton.svelte`). The visit's bar is then the player too: its
  own button stops and starts the sound and a line along its top shows how far it has got, and
  the app's player stays out of sight for as long as what plays is the visit's
  (`nowPlaying.hosted`); two bars, one over the other, said the same thing twice. On a phone
  the bar stands above the tabs. Where the bar would
  cover the visit just picked, the page moves up by as much as shows the visit above the bar.
  Until a visit is picked, a line in the bar's place says that picking one plays it. The bar is
  put away with its button or Esc; while it is up the chart is marked `data-asking`, so the
  new-bird card waits.
  Recordings everywhere share one audio context, woken by the click that asks (`wakeAudio`),
  since the sound itself can only start a moment later, when the recording has arrived.
- **The day, drawn sideways.** Where a window is too narrow for a whole day (a phone, mostly), the
  Journal's timeline moves sideways under the birds' names, which stay put, as do the headings
  between them. The names' column keeps its own margins as it does: the card's at the edge, and
  the space before the line. So what passes under it is hidden whole, and a visit coming out from
  under a name is never right against it: there is room to press the one without opening the
  other. (The link is the name; the column around it is not.) A visit brought into view, by the
  arrow keys say, comes to rest clear of the names rather than under them (the timeline's
  `scroll-padding` is the column's width; and a visit that is inside the timeline's window but
  under the names, where the browser sees nothing to bring into view, is moved out from under
  them as it takes the focus).
- **The day's end.** A label drawn beside a line on the timeline ("Now", the sunset) stands
  after its line, except near the day's end, where it stands before it: after it there is no
  room left. (The sunrise's stands before its line, in the night's shade, unless the sun is up
  too early to leave it room.) Left as it was, "Now" hung over the edge from about a quarter to
  midnight and made the whole timeline scroll sideways by a few pixels on a wide screen.
  Whatever is drawn over the day is clipped to it as well, so nothing of the kind can widen the
  timeline again.
- **A detection's own page** (`web/src/routes/detections`) says what was heard and when: the
  bird's photo and name, the time to the second, how sure in words and whether it counts, with
  the way back to its day in the Journal and to its bird, and to the same bird's detection before and
  after. What a person can do is at the top (Add a note, Download, Share, Pin). The question has
  a card of its own, asked as in Review ("Do you hear a Purple Finch?"). Once answered, the answer
  stands in the question's place: who heard what, what came of it ("You heard a Cooper's Hawk.
  This replaces BirdNET's answer, Yellow-bellied Sapsucker."), Undo for one just given, and
  Change your answer, which asks again. Left as it was, with the old bird's question still up, a
  changed bird looked as if nothing had happened. Under it the recording's picture is drawn large, with its ⋯ menu, then the visit it belongs to,
  each of its detections playable; beside them are what the station heard as a list of facts,
  the answers given, and the notes. Deleting is last and apart. What anything else did (a note
  saved, a recording deleted) is said in a bar at the foot of the window, with Undo. A note written here is kept with the bird, under
  the day of the detection.
- **Recordings** (`web/src/routes/recordings`) is a list, a line for each recording: the bird,
  when, how sure in words, what was said of it, and a play button that hands it to the app's
  player. Which recordings show is chosen with pills (All, Counted, You said yes, You said no, Heard faintly;
  Pinned) and, on a line under them, the bird, how sure, the dates and the order; a phone folds
  that line behind "Filter and order". A line opens to the recording's picture with its ⋯ menu
  and to what can be done with that one: Pin, "It's a different bird…", Open the detection,
  Delete. Checking lines brings a bar to the foot of the window, above the player: how many are
  selected, Pin, Unpin, Download (ZIP), Delete and Clear. What was just done is said there too,
  with Undo, so the list never moves under a hand; while either waits for an answer the bar is
  marked `data-asking`. By bird is a card for each bird (how many recordings, the room they
  take, the latest, the clearest) and By day a line for each day, month by month; both lead
  back to the list, narrowed. Delete asks what to delete (`DeleteChoice.svelte`: the detection
  with its recording, or only the recording). Recently deleted, for whoever runs the station,
  lists what waits: recordings deleted on their own, then detections in the groups they were
  deleted in, each with "Restore" and "Remove for good". Removing for good asks first, in the
  app's own dialog (`ConfirmDialog.svelte`); "Remove all for good" stands last and apart.
- **Display mode** (`/display`, opened from Live or the Station page): the station on a wall, a
  spare screen, or left
  up as a screensaver, with nothing of the app around it. The bird last heard stands large over
  its own photo, far out of focus: its picture, its name, when it was heard, and how sure the
  station is with the count of its visits. A dark band along the foot has the day's species
  so far and the faces of its other birds (and the microphone's picture, only while its sound
  plays there, so a screen left up all day asks the station for no sound nobody hears). That
  scene takes turns with two that say what it doesn't: "The day so far" (the day's detections
  hour by hour, midnight to midnight with the night shaded, and the birds heard most beside
  it) and "Worth knowing" (a few cards: what is new or unusual today, the day's first song and
  how long before sunrise it came, the calls in the night, the busiest hour, yesterday's
  count). A scene with nothing to show takes no turn. (Two earlier scenes showed the day's
  birds again in other layouts, and read as the same screen three times.) A bird comes to the
  front the moment it is heard; the arrow keys (a remote's)
  or the dots turn the scenes by hand. Wrennie's mark and the station's name stand in one corner,
  the time, the date and the weather in the other. Touching the screen brings its buttons for a
  few seconds: Appearance (it follows the theme, light or dark), Listen live, Full screen and
  Leave the display. The screen is kept awake with the browser's wake
  lock where there is one (it needs HTTPS) and a silent moving picture otherwise. A share link with
  `?to=display` opens straight onto it, so a television needs no signing in.

## Getting a station ready

- **Claim, then set up.** The installer ends with a link that has the station's setup code in it
  (`/setup#code=…`: a browser never sends what follows a `#`, and the page takes it out of the address
  at once). The first person to open a new station gives that code, already filled in when they came by
  the link, and creates the admin account; a short wizard follows (`/setup/station` … `/setup/done`): name and place (the
  time zone guessed from their device), what's switched on (below), microphones and streams with
  a listening test, BirdNET's files, and optionally everything a BirdNET-Pi station had (see
  [Coming from BirdNET-Pi](#coming-from-birdnet-pi)). The steps are named along the top of every
  one (Name and place, What's on, Listening, BirdNET, History, Ready), with which one this is
  ("Step 2 of 6") and "Finish later" (`WizardShell.svelte`); each can be skipped and changed later
  in Settings.
- **What's switched on, in one list.** `/setup/choices` (`Choices.svelte`) shows the eight
  switches people turn on and off most, each under the name it has in Settings and as the station
  has it now. Five are tagged Recommended and come first (a photo of each bird, the weather
  record, only birds expected here, leaving out recordings with voices, looking for a newer
  version); three are tagged Optional (letting people hear the microphone, noting other sounds,
  installing updates by themselves). Every one of the eight is on as a station comes: it
  starts with all of it, and what isn't wanted is turned off here. The tag is advice, the same whichever way the switch stands. So nobody has to go looking through
  Settings for them afterwards, and no other step asks about any of them. Going on saves only
  what was changed. It is the step after the place, because the weather is asked about the
  place: while a station is still being set up, the weather's first ask waits two minutes from
  the place being given (`weather.wait_until`), so whoever turns it off on this step has had
  nothing asked. A station that has moved gets the same list as the second half of its welcome
  (after `/setup/moved`), where a switch that is on here and was off in the old app says so
  ("Was off in BirdNET-Pi Enhanced": the weather record and photos, which moving never turns off).
  The whole list and the way on fit a 734 px tall window. Signing in, and claiming a new station, are one sheet beside the wren's photograph
  (`AuthShell.svelte`), which a phone shows as a band above the sheet.
- **What is left.** The Today page shows an admin, above its headline, what the station still
  needs (a place, BirdNET's files, a first bird) and the extras worth turning on (photos, a
  weather record, alerts, letting others in), each a link to its place
  (`GET /api/v2/setup/checklist`). Once what is needed is done it folds to one line, and can be
  put away for good. While a station that has all it needs has no alerts set up (`phone_alerts`),
  a card stands in the list's place instead (`AlertInvite.svelte`): what an alert looks like on a
  phone, "Set it up", which opens Settings → Notifications at the phone's code (`?add=phone`), and
  "Not now", which closes it for good. BirdWeather and an uptime monitor don't count as alerts, and
  a station that is still moving from BirdNET-Pi sees the list, which has the move to finish.
- **Serving before listening.** `wrennie up` never fails for want of BirdNET: until its files and
  runtime are there, the listener (`runtime.Listener`) serves the app, reports *waiting* with the
  reason in plain words (the Station page and health show it), looks again every few seconds, and
  starts listening by itself once BirdNET can run.

## Coming from BirdNET-Pi

What a BirdNET-Pi station heard, how it was set up and what it recorded come over in whichever way
suits where it is, from one place in the app (Settings → Advanced → Coming from BirdNET-Pi, and the
setup wizard; `api/routes/moving.py`, `web/src/lib/components/ComingOver.svelte`). Nothing of
BirdNET-Pi's is ever changed, moved or run, and nothing of its settings is taken without being
looked through first.

- **What it heard.** `wrennie import-birdnetpi --json` reads a BirdNET-Pi database in a
  lower-priority child process (`importers/job.py`), reporting progress the app shows
  (`GET /api/v2/import/birdnetpi`); Insights are worked out again afterwards. On this PC, 901,000
  detections took about a minute, with the copy. On a Raspberry Pi 5 with a memory card, a
  million took fourteen minutes at first: written a lot at a time (2,000 events, so
  the station can write in between), the same pages of the database were written again and again,
  1.9 GB in 660,000 small writes to make a database of 290 MB, and the list of BirdNET-Pi's
  recordings, kept in order as it grew, another 320 MB. So where the station's database is the
  import's alone (as when Wrennie is being installed: `_to_itself` asks, and is told no while the
  app has it open) the detections are written as one change, kept in a plain journal meanwhile
  and held 64 MB at a time in memory: all of it is there at the end, or none. The list of
  recordings is written on end and put in order once (`_Recordings`). Together that is 690 MB
  written, in a quarter of the writes. Run by a person (the installer does), the command says how far along the reading
  is, a tenth of the way at a time with about how long is left, and what came in sentences
  (`in_words`), not as a table. The database is a copy someone uploads
  (`POST /import/birdnetpi`, streamed to disk, checked to be one, refused when the disk is short,
  deleted afterwards), the one in an uploaded backup, or that of a BirdNET-Pi on the same computer,
  copied first without ever locking it (BirdNET-Pi gives up on a detection, and its recording, when
  its database stays locked for long): a plain copy kept only when nothing was written meanwhile,
  then checked through (`copy_live`). Its times are read in the zone its computer kept them in (on
  the same computer, this one's own), and a report says so, and whether the dawn chorus lines up
  with sunrise there. Every three-second detection is kept with its time and score
  (`legacy_detections`), so the history can be judged again by another rule. What BirdNET-Pi
  counted counts: an event the station's own rule wouldn't have counted is `confirmed` with
  `birdnetpi_word` in `events.flags`, which "clear by itself" (`_clear` in `store/queries.py`)
  leaves out, so it never makes its bird established, isn't asked about in Review and is never a
  spot check. `settle_history`
  settles everything that ever came over this way at the end of every import, and
  `wrennie import-birdnetpi --rejudge` judges the history by the station's rule alone instead.
  Every recording of a
  visit is linked (the clearest plays), the very one someone locked or crowned pinned; an answer
  given on BirdNET-Pi decides that recording alone, keeping its note and its date; a bird a person
  named there is their own identification; a bird the station's model names otherwise comes under
  its name, and two it counts as one are read as the one bird (`lined_up` in
  `importers/renamed.py`; V3.0's table is `models/birdnet3_names.json`), as BirdNET-Pi's lists of
  birds do in the settings review; sounds that aren't birds never count as birds. Done again, it adds only
  what is new (a visit heard since grows, a chunk deleted here stays deleted), and leaves alone what
  was changed here since: a note isn't brought twice, and a bird's favorite and alerts come the
  first time (where the station hadn't chosen for itself), then only for birds new to the station.
  A bird's own score from BirdNET-Pi, which it never used, is listed to be set by hand.
- **What it heard while the station moved** (`catch_up`, `import-birdnetpi --since-last`). The
  installer reads the history while BirdNET-Pi goes on listening, then downloads the model, starts
  Wrennie and takes over; what BirdNET-Pi heard in those minutes used to be left behind. Once
  Wrennie has taken over and answers, the installer reads the days since the last detection brought
  in, beside the station that runs by then: only the birds and days it touches are settled and
  counted again. A visit Wrennie heard and counted itself, listening beside it (within 30 seconds),
  isn't brought in, now or later. That it couldn't be done is said and stops nothing. Read in two
  parts, a history is what it is read in one (`tests/test_catching_up.py`).
- **How it was set up.** `importers/settings.py` reads `birdnet.conf` (a shell file there; here
  only ever read, a line at a time, as names and values), its bird lists, where its alerts went and
  in whose words, the recordings it protected and its front-page note, and turns them into
  *proposals*: what BirdNET-Pi had, what Wrennie would set, what the station has now, and why.
  (The score a bird had to reach there is not one of the things brought over to a station
  running BirdNET+ V3.0: the newer model scores the same call higher, so the old number would
  count far more here than it did there. It is listed with what didn't come over, with that
  reason, and the station keeps its own 0.70.) It
  reads them as BirdNET-Pi's own pages and programs did (quotes, comments, the escapes its forms
  saved, apprise.txt as Apprise reads it, alert lists matched in the old station's language without
  case or spaces), so what was in force there is what is proposed here. Most start checked; a value
  still as BirdNET-Pi's installer wrote it starts unchecked (its owner never chose it, and Wrennie's
  own stays), and so do alerts, BirdWeather and an uptime monitor beside a BirdNET-Pi that still
  sends its own, each saying why. `POST /import/birdnetpi/settings` returns them and changes
  nothing; `…/settings/apply` takes the ones whose keys it is given, each on its own: what each does
  besides the settings first (the birds' rules, the birds said to be here, where alerts go, the
  pins), whole or not at all, then the settings of those that held up in one save (as from
  Settings). One that can't be taken comes back with why, and the rest are taken. Passwords are
  never brought over, and a privacy filter is never switched off by moving. `MOVING` in that module
  says what becomes of every setting BirdNET-Pi had; the guide's last column is written from it,
  and a test holds it to what the code reads.
- **A station that has moved is set up as it was, by itself.** When the installer has had Wrennie
  take over (the helper's status says `switched`), nobody is asked to look through anything: as
  its owner makes the first account, `settle_once` (`api/routes/moving.py`) takes every proposal
  that starts checked, once, and keeps what became of each in `meta` (`import.birdnetpi.settled`:
  brought as it was; left as Wrennie has it because only BirdNET-Pi's installer chose it; not
  brought, with why; couldn't be taken, with why). What both apps would have sent twice (alerts,
  BirdWeather, an uptime monitor) starts checked there, since BirdNET-Pi is stopped; what happens
  when the disk fills is "as it was" (BirdNET-Pi's own tidying carries on). `GET
  /import/birdnetpi/moved` says what came over: the history's numbers (counted from the database,
  with what each import reported added up in `import.birdnetpi.came`), the recordings that play
  from BirdNET-Pi's folder, what Wrennie listens to, the model, the address, and that record of
  its settings. The first opening is then an account and two pages: `/setup/moved` (`CameOver`),
  what came, what didn't and where it is set here; then `/setup/choices`, the switches people
  turn on and off most as they stand now, and "Open Wrennie". `/auth/me` says `moved` and
  `moved_welcome` (the page hasn't been read: Today lists it first), and the same summary heads
  Settings → Advanced, where a station that took over later, from Settings, is offered
  `POST …/moved` to bring its settings over.
- **The app it came from is called by its full name.** BirdNET is the model; BirdNET-Pi and
  BirdNET-Pi Enhanced are apps that use it, and the names are easily taken for each other.
  `Beside.name` says which one is on the computer (Enhanced by where it was fetched from, or by
  a page only it has: `oldapp.name_of`), `/auth/me` sends it as `old_app`, and `oldapp.named`
  sets Wrennie's own words for it wherever they say "BirdNET-Pi" in a sentence, leaving folders,
  longer names and what the owner wrote alone. Everything is written once, with "BirdNET-Pi",
  and named on its way out: the screens' own words through `oldApp()` (`web/src/lib/oldapp.ts`),
  the proposals and the place its alerts go as they are planned, why a request was refused (one
  handler in `api/app.py`), how bringing history in and switching over went, the check-up and
  the to-do list as they are answered (`oldapp.named_all`), what root's switch helper leaves
  word of, and what the installer and the uninstaller say (`called` in both scripts, which tell
  the name the same way). The guides say "BirdNET-Pi" for either.
- **Its backup, sent whole.** The `.tar` BirdNET-Pi's "Backup data" makes holds `birds.db`, its
  settings files and its recordings (`By_Date/…`). `POST /import/birdnetpi/backup` reads it as it
  arrives (`importers/oldbackup.py`: a plain tar in stream mode, never decompressed, only plain
  files by the names BirdNET-Pi gives them, a recording's path a day's folder and plain names below it, each
  checked against the room on the disk), so even many gigabytes are never held in memory or kept
  twice. The database goes to the import, which moves each recording that has a detection into
  the station's own folder under its event's number (`--adopt`); the settings files go back to the
  browser to be looked through; what is left of the upload is removed.
- **On the same computer.** Installed beside a BirdNET-Pi, the service is shown BirdNET-Pi's own
  folder and its recordings folder (whole, so a day or a bird kept elsewhere through a link plays
  too) and nothing else of anyone's home, read-only (`ProtectHome=tmpfs` with `BindReadOnlyPaths`,
  written by `wrennie.units` and kept across updates; where they are comes in the service's
  environment, `importers/beside.py`). A link there is followed only while it stays inside
  BirdNET-Pi's recordings (`ClipStore.resolve`). Its settings are read where BirdNET-Pi reads them,
  `/etc/birdnet/birdnet.conf`. The microphone is BirdNET-Pi's: Wrennie listens to its live stream,
  and with nothing set up it listens to nothing (health's `pause.by` is "none") rather than take the
  microphone. The installer checks that the stream really plays (and isn't lowered in pitch for
  people's ears), refuses BirdNET-Pi's ports and any port in use, and leaves BirdNET-Pi the room on
  the disk it keeps for itself (Wrennie's `storage.min_free_gb` is raised to stay above it: while
  BirdNET-Pi runs the station that room is often not there, which the check-up and health's
  `disk.theirs` call normal, and Wrennie saves no recordings of its own). When
  BirdNET-Pi restores a backup over its recordings folder, the service would go on seeing the old
  one: the `birdnet_pi` job notices and asks for a restart. The same job copies in, a few each
  minute, the linked recordings someone pinned or wrote a note on (`tasks.keep_cherished`):
  BirdNET-Pi tidies its folder by rules that know nothing of Wrennie's pins. `GET /import/birdnetpi/beside` says what can
  be read; `POST …/beside` brings its history in and links each recording where it lies, as a
  recording the station plays and never tidies, moves or deletes. `POST …/keep`
  (`wrennie keep-recordings`) copies those recordings in for good, so they stay when BirdNET-Pi is
  removed. The names of recordings come from the old database, so a recording is only ever found
  inside BirdNET-Pi's recordings folder, whatever the database says.

## The station's own front page

What a station adds to its Today page is set in Settings → Station, in the two cards that end the
page: "A note on the Today page", which shows the note as it will look while it is typed, and "A
picture on the Today page" (`settings.front_page`). It comes with `GET /api/v2/station`.

- **A note.** Plain text with a little Markdown: paragraphs, lists, bold, italic and links. The app
  reads it into parts and draws them itself (`web/src/lib/note.ts`, `Note.svelte`); nothing in a
  note is ever treated as HTML, and a link goes only to a web page or a mail address.
- **A picture** (`wrennie/picture.py`): a photo an admin uploads (kept at
  `<data>/media/station-picture.*`), or a still from a camera's snapshot address. The station
  fetches the still itself, at most once a minute however many people are looking, and shows the
  last one for ten minutes when the camera stops answering. So the camera needn't be reachable from
  wherever the app is opened, and its user name and password stay on the station with the other
  secrets. Whatever arrives is judged by its bytes, not by what it calls itself: only a JPEG, PNG,
  WebP or GIF of up to 8 MB is stored or passed on (and is served as exactly that, `nosniff`); a
  redirect is never followed, a video stream is refused rather than waited for, and a camera gets
  seconds to answer, not for ever.
- **The weather this hour**, beside the station's name on every page and after the date and the
  time on Today, from the hourly record ([Weather](#weather)).
- **The page opens** with one small line (the date, the time, the weather) and one headline, with
  the day's news on pills under it or, on a day without news, one sentence (see "Today's
  headline" below); the station's note stands under them. The day's numbers are not there: they
  have their own place.
- **The latest bird** has a card to itself: a large photo, its name, when it was heard, how sure
  the station was, and a button that plays its recording where you are (nothing plays until it
  is pressed). Live activity stands beside it, and the two are whole in the first screenful of a
  laptop's window: the card is as tall as the window leaves room for. In a narrower window, and
  on a phone, live activity follows it.
- **The day so far** is one card: the day's numbers (species, detections and the visits they
  came in, the first song, the busiest hour) over one chart, "Hour by hour"
  (`DayChart.svelte`). The first song is a bird of the day's, sung once the night is over
  (`_first_song` in `store/queries.py`: a bird heard mostly by day, and of its visits the first
  that wasn't wholly in the night, so neither an owl at 1 AM nor a jay calling out once at 2 AM
  is the day's first song); until there is one the place says "Not yet". The Journal's order of
  the day's birds and the daily summary's line use the same rule. The chart is the day from one midnight to the next, the same day the
  figures over it count: a thin bar for each quarter hour (each half hour on a phone), the hours
  still to come there and empty, a line where now is, the nights shaded and the sun's rising and
  setting marked. (It was once the last 24 hours, with yesterday afternoon at its left: beside
  "the day so far" that read as the day's own.) Pointing at a bar, or stepping along the bars
  with the arrow keys, says its time and its count in words, and the same figures are in a table
  for a screen reader. `/now` sends it as `day`, from one query that an index answers. Before
  the day's first bird the
  card is yesterday's, with the way to replay it in the Journal. The station's picture stands
  beside the card (under it in a narrower window), all of it showing whatever its shape; a camera
  that isn't answering leaves a line, not a hole.
- **The day's stories**, what is unusual about the day, four at most
  ([INSIGHTS.md](INSIGHTS.md#todays-story)), are under the bell along the top of every page
  ("What's new today", `NewsBell.svelte`), a line each that opens its bird. Today has no part
  of its own for them: it had one ("Worth a look"), which said again what the bell and the
  headline already said. What Review asks is the number beside Review in the menu.
- **Today's headline** is the day's biggest news in a few words, and never a bird's name ("A
  rare visitor today.", "Two new birds today."): the big photo under it is the bird singing
  now, and a name in the headline read as that bird's. The birds that are news stand on small
  pills right under the headline, each with its photo, what it is (New bird, Rare visitor,
  Unusual for here) and its name, and each opens its bird; four are shown and the rest
  are a press away. No sentence stands between the headline and its pills. The kind of news
  that leads is the first the day has, in that order. Those three kinds are all the news the
  headline has. A bird back after a while away was a fourth, and was
  taken out: no wording of it without the bird's name read well ("A bird is back today." made
  its reader ask why the bird isn't named). It is still "Back" on its line in the list, a story
  in the bell and an alert for those who ask for one; and a bird that is rare here or unusual
  for here is told of as that, on the page, in the bell and in an alert, though it is nearly
  always back after a while away as well. A bird's first song of the year is not news either
  (each January nearly every bird would be). On a day without
  news the headline is how the day is going ("A lively morning.") with one sentence under it
  naming the birds heard most.
- **Heard today** is one table, a line for each bird: its photo and name, a small chart of its
  day from midnight to midnight (`DaySpark.svelte`: a bar for each half hour, in a column wide
  enough for the bars to be told apart, under the hours "12 AM, Noon, 12 AM"; pointing at a bar
  says its count and its half hour), its detections, when it was last heard, how sure the
  station was, and a button that plays its latest recording of the day. One press away, and
  remembered on the device, it is a heatmap (`HourGrid.svelte`): a row for each bird, a column
  for each hour, a deeper green the more the bird was heard, the count written in every square
  and said in words on pointing at it. It is a real table, so a screen reader reads it as one,
  and its four greens are the heatmap's own colors, on which the number keeps 4.5 to 1 in both
  themes. Either view narrows to the birds whose name holds what is typed. Both are in
  order of how much each bird was heard (its detections, the number both show) or of its name,
  and never of which was heard last: with the station listening, that order moves under the
  reader's eyes, and the latest is what Live activity is for. Birds level in detections keep to
  the alphabet, so nothing changes places without a reason that can be seen. In the list every
  column starts where its heading does (the day's hours, "Detections", "Last heard", "How
  sure"), and the visits a bird's detections came in are said in words beside the number ("in 3
  visits"): two bare numbers side by side would say nothing about which is which. A line is one
  link to its bird, with its figures named in words for a screen reader; the play button stands
  beside it. A bird's name is never cut short: it takes a second line where it must. The list is
  cut short, at ten birds (the heatmap at two dozen), only when that hides more than four: "Show
  all 11 birds" reads worse than the eleventh bird. On a phone, where the list has no columns,
  when a bird was last heard and its detections are said in words under its name, and its small
  chart is a bar for each hour; in a narrower window how sure the station was is said under its
  bars, and what a bird is marked with ("New here", "Back") goes under its name, so that the
  names keep their room. The find box, the order and the view share one line beside the title
  (on a phone the find box has a line and the two choices share the next): the two choices are
  not the same width, and stood one over the other they never lined up. Where an answer kept on
  the device has no quarter hours in it, a bird's small chart is its hours from midnight
  (`HourBars.svelte`).
- **Every bar says what it is.** Wherever the app draws bars (the day's chart, a bird's small
  chart, the months on a bird's card, "When it sings", the Journal's other sounds, the charts in
  Insights), pointing at one shows a small dark note over it: the figure, and under it what the
  figure is of ("8 detections", "3:00 PM to 3:30 PM"). One helper does it for all of them
  (`lib/tip.ts`: `use:tips` on the chart, `data-tip` on each bar; `.bar-tip` in `app.css`), so
  the notes look and behave alike. The meter that says how sure the station was ("Almost
  certain") answers the same way with the score itself, out of 1.00.
- **Live activity**, beside the latest bird: the day's latest visits, the newest first, a line
  each however often the bird called in them (`/now` sends the last dozen as `activity`, with
  the station's own gap between visits); five lines, four in a short window, three on a phone. A
  visit is "now" while the station is listening and the bird could call again and still be in
  it, reckoned on the station's clock as the page's ticks on. Under the lines a quiet link,
  "Open the live view", is the page's one way to Live: the button that plays the microphone is
  in the bar along the top of every page. It is BirdNET-Pi's Live Activity, in Wrennie's hand.

## Looking after the station

For whoever runs the station, from the Station page (`routes/tools.py`). Nothing here runs as root.

- **The page's order.** It opens with one answer in words ("Everything is working.", "Listening is
  paused.", "Working, with 2 things worth a look."), made from health and the check-up together so
  the two can't disagree, with pausing and restarting listening beside it. Under the answer are up
  to three of the check-up's findings, each with its fix or a link to where it is settled, and a
  link to the rest. Then five parts stand on one line (the microphone, BirdNET, storage, the
  computer, updates), each saying its state in words. A part with something wrong comes first and
  is the only thing in the warning colors; pressing a part opens its details under the line, one
  part at a time (the computer's and the updates' are where search lands for `#system` and
  `#software`). Under them the settings are a list on the left, a line for each settings page
  saying what is set there (`SettingsList.svelte`); on the right, for whoever runs the station,
  restarting and shutting down stand apart from everything else and ask first, above what stays
  private and what leaves the station, and the way to display mode. "Run a check-up", "Logs" and
  "Compare the models" are at the top of the page, and the credits at its foot.
- **The settings pages** share one frame (`routes/station/settings/+layout.svelte`): a trail
  (Station › Settings › the page), the page's name with one line about it, and on a wide screen the
  list of pages down the side, so moving between them needs no going back. Settings itself is that
  list with each page's current value. Every page is groups of rows, with one save bar where its
  changes are saved together; a page that needs the whole width asks for it (`settings-wide`).
- **Pausing.** `settings.pause` holds a pause asked from the app: for an hour, until the station's
  midnight, or until someone starts it again. A station whose every microphone and stream is turned
  off is told not to listen the same way (it doesn't fall back to the connected microphone); so is
  one beside a BirdNET-Pi with none set up (its microphone is BirdNET-Pi's). Health's `pause.by` says
  which: "pause", "sources" or "none". The
  engine looks every two seconds: paused, it stops its capture processes, reports `paused` and keeps
  serving the app; when the pause ends it starts again by itself. Health says a pause from the
  settings, so the app shows it before the engine has caught up, and on a station whose engine isn't
  running. "Restart listening" bumps a counter the engine watches (`engine.restart`), and every
  source starts afresh. It asks first, saying what stops and for about how long, as pausing
  does; and a page playing the live sound finds it again by itself afterwards
  (`listen.svelte.ts` tries every two seconds once the sound has gone, where it used to wait
  for the page to be loaded again).
- **One side of a stereo input.** A source listens to both sides mixed, or to the left or the right
  alone (`Source.channel`): a microphone is recorded in stereo and one side kept; for a stream,
  ffmpeg picks it.
- **The computer** (`wrennie/system.py`, `GET /system`): how busy it is, memory, temperature, how
  long it has been up, its addresses and whether its clock is kept right, read from `/proc` and
  `/sys` with no extra tool or privilege. A Pi's sagging power supply and throttling come from the
  firmware's `get_throttled` in sysfs (`vcgencmd` gives the same number but needs a group the
  station's user isn't in). What a computer doesn't say is left out.
- **The check-up** (`wrennie/checkup.py`, `GET /checkup`): each thing the station depends on
  (listening, every source, BirdNET's files, the last bird, room on the disk, the clock, heat, power,
  memory, background work, backups, weather, photos, alerts, the place) with a state (working, worth
  a look, needs seeing to, not in use) and a sentence in plain words. Where one press puts a thing
  right there is a fix (`POST /checkup/fix/{name}`: listen again, restart listening or Wrennie, fetch
  the weather or photos now, back up now, set the clock from the device asking); where it takes a
  choice, a link to where the choice is made. The Check-up page is headed by the one line that sums
  them up and lists them by state, what needs seeing to first; the Station page's answer is drawn
  from the same findings.
- **Logs** (`wrennie/logs.py`): every line goes to the console (and so to the system's journal), to a
  ring in memory that the Logs page reads (`GET /logs`, by level, with a search), and to a small
  rotating file in `<data>/logs`, so lines from before a restart can still be downloaded
  (`/logs.txt`). A password in a stream's address is taken out before a line is written anywhere.
  "Detailed logs", one switch that applies at once, has the station write down how it does things too.
- **A diagnostics file** (`GET /diagnostics.zip`) to send when asking for help: the check-up,
  versions, what the computer is doing, the settings and the latest logs. No detections, recordings,
  passwords or tokens, and the place, the addresses (each stream's too, wherever a log line names it)
  and the computer's name are left out.
- **Restarting and shutting down** (`wrennie/power.py`). The app can't do either: it leaves a request
  in the data folder, `wrennie-power.path` notices, and `wrennie-power.service` carries it out as root.
  Four things can be asked and nothing else: restart Wrennie, restart the computer, shut it down, and
  set the clock (only when the computer isn't keeping it right itself, and only to a time between
  2024 and 2100). A station that wasn't set up by the installer has no helper, and the app says so
  instead of offering.
- **Starting over** (`wrennie/startover.py`, `POST /start-over` with the words typed): every
  detection, recording, answer and stored Insights page goes, and the room is given back at once.
  The settings, the people, where alerts go, each bird's photo and rules, the weather record and the
  notes stay, and the station carries on listening.

## Background jobs

The process serving the API also runs the station's background jobs (`engine/src/wrennie/jobs/`), on
two threads of their own, never on the engine's analysis thread: `jobs` for work that uses the CPU or
the disk, and `outbox` for work that waits on the network. Only one process runs jobs for a station:
the one holding a lease in the database, renewed every 20 seconds. Each job's schedule and last result
live in `job_state`, so a restart keeps to the schedule and a job missed while the station was off runs
once when it is back. Since when and how often in a row a job has failed is kept too (`jobs.failing`):
the check-up speaks of one that failed at least twice, for five minutes, not of a single try.
A Pi has no clock of its own: nothing runs while the clock is plainly unset, and a jump in the wall
clock replans every job.

| Job | When | What |
|---|---|---|
| `snapshot` | Every 15 minutes, 30 seconds after a review, and at 00:02 | Works out every Insights page, each bird's first song, the listening days and the night birds in a child process at lower priority (`wrennie snapshot`), and stores them in `insights_snapshots` |
| `upkeep` | 03:30 | Refreshes SQLite's query statistics and folds the write-ahead log back into the database |
| `photos` | Every 10 minutes, a second after photos are turned on, and 5 seconds after a bird is heard here for the first time | While photos are on, fetches or refreshes a dozen birds' photos at a time (see Photos), coming back 5 seconds later while more are waiting, so a new station has every photo within minutes; stops early when the station is offline |
| `notify` | Every 10 seconds | Queues alerts for new detections, sends what's due, and tells each uptime monitor the station is listening when its minutes have come round (see Notifications and integrations) |
| `summaries` | 20:30 | Queues the day's summary, and on Sundays the week's report, for the targets that want them |
| `backup` | 03:15 | The nightly backup (weekly on Sundays); see Storage, retention and backups |
| `tidy` | 04:00 | Thins old recordings when tidying is on, and applies the limit for each bird when one is set |
| `trash` | 04:10 | Removes for good what was deleted more than thirty days ago, converted copies nobody used for two weeks, recordings of other sounds older than 30 days, and notes of other sounds older than 400 days |
| `spot_checks` | 00:20, and 3 seconds after they're turned on | Picks yesterday's spot checks, when the station asks about everything and is set to pick them (see Standing and calibration) |
| `sound_check` | Hourly, 3 seconds after an answer or when asked, on a thread of its own | Has the recordings nobody has checked yet listened to again in a process of its own, and works the labels out from what was heard and answered (see The sound check). Does nothing while the check is off |
| `sound_alikes` | 00:40 | Looks through the last year for birds BirdNET may be naming in place of another (see Standing and calibration) |
| `space` | Every 5 minutes | Looks at the free space; when it is short and the station is set to thin old recordings, makes room now |
| `weather` | Hourly, and 3 seconds after it's turned on or the station is given its place (or another); while a station is still being set up, two minutes after, and no round asks before that | Open-Meteo's hourly temperature, sky and wind at the station's place, rounded to about a kilometer; the first time, the last 92 days |
| `sensors` | Every 10 minutes | Reads the station's own thermometer and weather entity from Home Assistant, when it has any (see Weather) |
| `updates` | 03:40 | Asks GitHub for the number of the newest release, when the station is set to look (nothing about the station is sent); on a station asked to update by itself, leaves the update request (see Updates and packaging) |

Insights pages are served from the snapshot, so they open at once.
A page with no snapshot for today, one stored by another version of Wrennie (whose pages may be laid
out differently: the stored version carries the app's version and a layout number), or one whose
data has changed while no runner is keeping it fresh, is worked out on the spot and kept. An answer
about a whole bird counts as a change of data, like a review.

## Photos

Photos are on as a station comes, and only its owner turns them off, in Settings → Recordings &
photos (they reach the internet). Nothing else does: a station that moves over from a BirdNET-Pi set
to show no photos still shows them, and is told so with where to turn them off; a demo made afresh
shows them again (one made for tests leaves them off, `wrennie demo --no-photos`). Each bird
the station has a page for gets a photo from Wikipedia and Wikimedia Commons (`wrennie/photos.py`): counted
birds first, then possible birds, whose photo helps decide whether they're really here, then birds
not heard yet (one somebody looked up, or one to listen for next). The photo is
the picture on the bird's English Wikipedia article, asked for with the scientific name and then the
common name and only when Wikipedia marks it freely licensed (`pilicense=free`), with more photos of
the species on Commons as fallbacks and for "Change the photo". Commons says who took each one and under which license; only raster
photographs under CC0, public domain, CC BY or CC BY-SA are kept, never NC or ND licenses or SVGs.
Two of Commons' standard thumbnail sizes are fetched (120 and 500 px wide, about 60 KB a bird), so the
Pi never resizes anything. Files live in `<data>/media/photos/<species id>/`, the credit in the
`photos` table; a bird's page writes the credit over the foot of its photo and nothing else (the
way to another photo, or none, is the round "Change the photo" button beside Share), and wherever there is no photo the app shows a plain tile
with Wrennie's mark, the same for every bird (`web/src/lib/components/BirdArt.svelte`). The list of
photos the app fetches (`GET /api/v2/photos`) also names the birds whose photo the station hasn't
looked for yet (`waiting`): a soft light crosses their tiles, the app looks again every quarter
minute until none is waiting, and each photo appears without a reload. A bird looked for once is
no longer waiting, found or not, so a tile never says a photo is coming that isn't. Photos just turned on come over the next minute or so, a few birds at a time: the app
looks for new ones every few seconds until they stop coming (`web/src/lib/photos.svelte.ts`), so
each appears without a reload, and the setting says the first can take a few seconds. A photo
is rarely the shape of the box it fills (a tall photo in a wide card, a wide one in a round
avatar), and a plain crop from its middle cuts off a perched bird's head or tail, so the app
always shows the whole bird (`web/src/lib/photoFocus.ts`). The browser studies each photo once, small, and
remembers what it found: which strips along the photo's edges are plain background (one color,
or a soft blur with no edges in it). Only such strips are ever trimmed, and only as far as leaves
air around what isn't plain; where that makes the photo the box's shape, it fills the box.
Otherwise, and whenever the study isn't sure (a busy background, a bird that reaches the edge), the
whole photo is shown at the largest size that fits, and the gaps beside or above it are filled with
a blurred copy of the same photo that its edges fade into. The smallest tiles (72 px and under: a
face in a list) are filled from around what was found, a whole photo with bands being too small to
read there. A photo that fails to load is
asked for again twice before the mark takes its place. A bird that has a photo is never shown the
mark first: while its photo is loading, its tile waits, plain. A page often shows one bird
several times over, and each of those pictures looks for itself at where the bird is once its own
copy of the photo has loaded: the first to arrive works it out, and the others must not go on
waiting for an answer that has already come. Credits are looked up again every 90 days; a bird without a free photo is looked for again
after 30. Requests identify Wrennie with a User-Agent, as Wikimedia asks, and go one bird at a time
with a pause between.
- **A few words about each bird.** The same job, under the same switch, asks the English Wikipedia
  for the opening of each heard bird's article (`wrennie/about.py`, table `about`): two sentences
  when they fit in about 340 characters, otherwise the first alone, and nothing when even that runs
  on. The text is Wikipedia's, under CC BY-SA 4.0, so it is quoted as written (cut only between
  sentences, never reworded) and a bird's page shows it whole under the bird's name, with its
  credit right under it: "From Wikipedia", which opens the article, and the license, which opens
  its text. A bird with no such words has nothing in their place. A page that only lists the things of a name (a disambiguation page) is passed over.
  Articles are read again every 180 days; a bird with none is looked for again after 60. With
  photos off nothing is asked and nothing already fetched is shown.
- **Auth.** Sessions with CSRF tokens for the app; scoped tokens for integrations; roles for admins,
  household members and viewers, and share links for a look without an account (see Security).

## Models and licensing

| Model | Role | License | Notes |
|---|---|---|---|
| BirdNET+ V3.0 (Global 12K, FP16) | The classifier a station runs (`detection.model = "birdnet-3.0"`) | Apache-2.0 (weights and labels), with the makers' acceptable-use guidance | 11,725 classes: 9,788 birds, and insects, frogs, mammals (people among them) and 16 sounds that aren't animals, none of which is ever counted as a bird. 172 MB whole; a "light" build keeping one of its three heads is 71 MB, a little quicker and a little less sure (`detection.model_size`). It is several times the work of BirdNET-Pi's V2.4 (on one desktop thread, 200 ms a window against 45) and, unlike that one, is much quicker on more threads (85 ms on three), so it runs on all but one of the processors, up to four, unless the station says otherwise; `wrennie models speed` times it on the computer it is run on. **To be measured on a Pi** |
| BirdNET+ Geomodel V4.1 (Global 17K, FP16) | How likely each bird is at the station's place in each week (which birds count) | Apache-2.0 | About 17,000 species by scientific name, 19 MB. A number from 0 to 1 a week: how often people there report the bird, not the chance that it is there (its makers recommend 0.1 as the line under which a bird is unlikely). A bird of the classifier's that it doesn't know has no number and counts as before. Takes the 48-week calendar |

Models are downloaded during setup, never committed to git, and every event records which model
produced it. BirdNET+ V3.0's files come from its makers' release on Zenodo
(doi:10.5281/zenodo.24362980); the location model is published inside a 111 MB archive of every
format it comes in, and the two files a station uses are read out of it by range requests, so
under 8 MB of it is fetched.
`engine/src/wrennie/models/install.py` lists each file's size and hash; a download is checked
before it replaces anything and thrown away if it doesn't match, and files already on the station
are checked instead of fetched. The labels name every class in 35 languages (in English where a
language lacks a name); nine languages BirdNET-Pi offers aren't among them (Afrikaans, Icelandic,
Indonesian, Latvian, Romanian, Slovenian, Thai, Vietnamese and Traditional Chinese). V3.0's own
English is the international kind ("Grey Catbird", "Common Starling", "Sand Martin"): a station
set to English (`en`) keeps the eBird checklist's names, as BirdNET-Pi's stations always had, and
the international ones are a choice (`en_UK`). Those names, and how the scientific names older
BirdNET models used line up with V3.0's (466 renamed or counted as one with another bird now, 81
with no class in V3.0), are in `models/birdnet3_names.json`, made by `engine/scripts/v3_names.py`
from BirdNET's own taxonomy (CC BY-SA 4.0, and so is that file). Nothing is fetched until an admin
asks, in the setup wizard, in Settings → Advanced, or with `wrennie models install`. The model layer is swappable, so the choice of model doesn’t lock in the
license of the whole product. An evaluation harness built from reviewed clips measures every model or
threshold change before it ships.

**Where the model changed.** `/station` says from which day Wrennie listened, on a station whose
history came over (`moved_on`). Charts that cross that day draw a dashed line at it and say in a
line under them that a change there may be the model's (`lib/moved.ts`, `MoveNote.svelte`). For the
first two weeks after it, Today doesn't say that a bird has gone missing, or that a day is busier or
quieter than usual, where the new model may be the reason (`queries.hardly_named`: it has named the
bird fewer than five times), and findings that reach across the day say so and are called early
(`insights/context.py`: `new_model`).

Credit is given where the licenses ask for it: the Station page's Credits name BirdNET and its
license and Open-Meteo, the Weather page credits Open-Meteo under its data, and every photo carries
its author and license. [NOTICE](../NOTICE) and the full license texts in `licenses/` (the fonts and
the code included in the web app) ship with every release, and so does Wrennie's own license
([LICENSE](../LICENSE): the PolyForm Noncommercial License 1.0.0;
free for any noncommercial purpose, and anything commercial needs the owner's permission).

## Notifications and integrations

No alert leaves the station until an admin adds somewhere for it to go (Settings → Notifications),
and the Station page lists everything that does. (What a station looks up by itself, as it
comes: a photo of each bird, and the weather at its place. Each has its switch.)

- **Settings → Notifications** opens with the one question that has to be answered: where alerts go
  (`AlertPlaces.svelte`). With nothing set up it offers four choices: this computer, a phone, email,
  or something else (Apprise, Home Assistant, BirdWeather, a webhook, an uptime monitor). Each opens
  its own few steps in the same card, ending in a test: a phone or an email address is kept only
  once its test has gone (`test` on `POST /notify/targets`), so a mistyped password is found out
  where it can be typed again. After that the card lists the places, each with "Send a test", a
  switch that stops it without removing it, and Remove; "Add another" brings the choices back.
- Under it, what they are told. "What you'll hear about" names the three kinds of news (a bird new to
  the station, a bird back after a while, a bird that is rare here; the days behind the last two
  are Detection's, a link away), then asks how much the place in view hears: only what is news,
  news and each bird's first visit of the day, every visit, or no birds; "A new bird waiting for
  your approval" is a switch under it. "How often" holds the gap before the same bird is told of again, quiet
  hours, the summary of the day and the weekly report. "What an alert says" keeps Wrennie's own wording until
  "Change the wording" is pressed, and has the switch for the bird's photo. "Which birds" is for
  every place at once, and "Recently sent" lists what went out and what failed. The engine keeps
  one set of choices for each place. With more than one place that hears about birds, a card titled
  "Apply these settings to" picks whose choices the cards under it show and change. It starts at
  "All devices": a change there is made to each place in turn, and a choice that isn't the same
  everywhere reads "Different on each device" until it is made there. A place added later starts with
  the choices the others share, and with Wrennie's own where they differ (`Targets.shared`). The
  alert itself is drawn as a phone shows it (`PhoneAlert.svelte`), from the station's latest bird and
  the wording as it stands: beside the cards on a wide screen, where it stays in view, and inside "What an alert
  says" on a narrow one. The page has no save bar: each choice is kept as it is made, and a
  wording when its own editor is saved.

- **What's news** (`wrennie/notify/news.py`), shared with the Today page's badges so the app and a phone
  never disagree: a bird *new here*, *back* after 14 days or more (whichever year it was last
  heard in: a first song of the year is not news of its own), *rare here*
  (heard on 3 days or fewer in all; alerts wait until the station has a month of days behind it),
  *unusual here this week*, each bird's *first of the day*, and *repeats*. "Back" and "rare" are the
  station's own (`settings.counting`). *Unusual here* asks BirdNET's location model: a bird it gives
  under 2% in every week of the year, or under 5% this week and under a quarter of its own best
  week; the lines BirdNET-Pi Enhanced drew. Only counted, live detections are news: imported
  history never alerts.
- **Who hears what.** Each target hears only what is news (new, rare and returning birds); or
  news and each bird's first visit of the day; or every visit; or no birds, only the summary or
  report it asks for. The same bird comes again at most once in a while (half
  an hour unless the target says otherwise, from "every visit" to once a day); news always comes at
  once. A bird's own setting (on its page) can ask for every visit, the first of each day, only the
  first time it is ever heard, or never. For the whole station (`settings.alerts`), alerts are about
  every bird, or only about the birds on a list (`species_prefs.alert_listed`); a bird set to never
  stays quiet either way.
- **A new bird waiting for a yes.** A target can ask to hear of birds that wait in Review: a
  detection that would have counted had its bird been likely here, or on the list, with a
  recording to judge it by, goes out once a day per bird as "Possibly a new bird, …: listen and
  say", and the answer in Review settles it. A bird set aside as unlikely, dropped or left out is
  never told of.
- **In your own words** (`compose.py`). Each target can have its own title and message, and for
  several birds at once a title and a line for each: plain text with `{placeholders}` (the bird, why
  it is news, when, how sure, a link to the detection's page, the bird's picture, the station, and
  what BirdNET-Pi's `$variables` gave; `compose.from_birdnet_pi` converts those). Whatever is left
  empty is written Wrennie's own way. `POST /notify/preview` shows how a wording reads with the
  station's latest bird before anything is saved; a name that isn't a placeholder is refused, so a
  typing mistake never reaches a phone. Links need the station's web address (`settings.web_address`,
  Settings → Station): Wrennie can't know how its people reach it. With "send the bird's photo
  along", a phone, an email and Apprise get the stored photo as an attachment, and browsers show it in the
  notification.
- **Getting there** (`delivery.py`). A follower reads detections past a saved cursor and queues one
  outbox row per target, each with a key so nothing is queued twice. A worker on the job runner's
  network thread sends what's due every 10 seconds: a target's alerts go as one message (a dawn burst
  is one alert), wait out its quiet hours and go together when they end, are limited to 20 messages
  an hour (however many birds each tells of),
  and are retried from 30 seconds up to 6 hours apart for a day. A target
  whose sends have failed for about an hour is paused for 6 hours and says why, so a short outage
  costs minutes; a test that gets through ("Send a test") lifts the pause, and so does a phone turned
  on again. A phone's push service that doesn't answer is given up on after 15 seconds, and an
  account that is turned off gets nothing more on its phones. What waited out the quiet hours is
  looked at once more before it goes: a bird answered "No" meanwhile isn't told of. A send
  interrupted by a restart is picked up again (rows are leased).
- **A phone** gets its alerts from its own maker's push service, with no app to install (`push.py`). A
  phone only lets a secure (https) page ask, and a station at home has none. So the app shows a QR
  code (`qr.ts`, `phonelink.ts`) that opens `phone.html` on Wrennie's website, which asks the phone (on
  an iPhone from an icon on the Home Screen, as Apple requires) and then opens the station's own
  `/phone` page, over the network at home, with what the phone answered. Both are told what they need
  in the part of the address after the #, which a browser never sends, so the website isn't told
  either. Nobody need be signed in on the phone: the code is long and random, and good for one phone
  and for an hour, or for as long as it is on a screen (`phones.py`). Until a phone has used it,
  asking for a code again gives the same one, so the page never waits for a code no phone was shown. The code has the station's
  address by name and by number, because not every phone finds a name ending in `.local`. The phone
  is a place once a test gets through to it, and a press on an alert opens the station at its web
  address, where it has one.
- **Email** goes out from someone's own account (`smtplib`, always over TLS), with an app password.
  The app offers Gmail alone (`mail.ts`), where that is the same few steps for everyone; the alerts can
  go to any address. A place brought over from BirdNET-Pi, or added through the API, may use any server.
- **Channels** (`channels.py`): email, as above; webhooks, signed with HMAC-SHA256 over `<timestamp>.<body>`
  (`X-Wrennie-Timestamp`, `X-Wrennie-Signature: sha256=…`, a key shown once); Apprise for chat apps
  and over a hundred other services (the `notify` extra); MQTT with a Home Assistant "last bird" sensor that sets itself
  up (the `mqtt` extra); BirdWeather, which gets each counted live bird with its recording as FLAC,
  the recording sent once even when the detection is retried, and the station's place to about a
  kilometer. A daily summary (20:30) and a weekly report (Sundays) are there for the asking.
  Addresses, tokens and passwords live in `secrets.json`; errors are scrubbed of them.
- **Uptime monitors.** A target of kind `monitor` is an address (Uptime Kuma's push, healthchecks.io)
  called every few minutes while the engine says it is listening, by its own last word. When the
  station stops listening nothing is sent, and the monitor's own alarm does the telling: an outage
  is noticed even when the station can't say anything at all.
- **Field guides.** A bird's page links to All About Birds, Wikipedia and xeno-canto, under
  "Read more elsewhere" (`wrennie/guides.py`). Every address is built from the bird's own names, so there is no table of
  another site's codes to keep current: All About Birds files a bird under its English name (read
  from BirdNET's English names whatever language the station uses) and covers the Americas, so it
  is linked only for stations there; Wikipedia is asked for the scientific name in the station's
  language. Settings → Appearance & units chooses which are shown. eBird's own species pages are
  filed under eBird's codes, which Wrennie doesn't carry, so they aren't linked yet.
- Later: iNaturalist uploads, Darwin Core export, Prometheus metrics.

## Weather

`weather_hourly` holds one row for each hour: temperature, sky and wind. Two sources fill it
(`wrennie/weather.py`), and the row remembers which gave what.

- **Open-Meteo** (on as a station comes, so the record starts with its first birds; asked for
  nothing until the station has a place, nor, while it is being set up, until its owner has had
  the switch in front of them; Settings → Station turns it off; a demo's weather is
  made up, so a demo asks for none; a station that comes from a BirdNET-Pi has it on whatever
  `WEATHER_ENABLED` said there, and the review of what came over says so, with where to turn it
  off): each hour, the last two days at the station's place,
  rounded to about a kilometer, and nothing else about the station; the first time, the last 92
  days.
- **The station's own sensors**, through a Home Assistant on the same network (Settings → Station →
  Weather): a thermometer, and a weather entity for sky and wind, read every ten minutes with a
  long-lived access token kept in `secrets.json`. Temperature and wind are averaged over the hour's
  readings; the sky is the latest. Units are converted (°F and K, mph, m/s, knots), and a reading
  that can't be air temperature is dropped. Nothing leaves the network.

The fields the station measured itself are marked (`own`), and Open-Meteo never writes over them,
whichever arrives first. So a station can use its own thermometer and Open-Meteo's sky, or only its
own sensors with Open-Meteo off. "Read them now" (`POST /settings/home-assistant/test`) reads once
and says what came back, or what is wrong, in plain words, and keeps nothing.

## Security

- **No open state.** A new station has no accounts and nothing but its setup page answers. Claiming it
  needs the setup code Wrennie prints when it starts (also in `<data>/setup-code`, readable only by
  the station's user); being on the station itself (localhost) earns no trust.
- **Accounts and roles.** *Admins* run the station (settings, people, share links, tokens); *members*
  also review, favorite and keep notes; *viewers* look. A *share link* lets anyone who has it look
  around without an account, and hear the microphone only if the link says so. Programs use personal
  access tokens (read, or read and write; one that reads can change nothing, whatever is asked with it). Passwords are hashed with scrypt, with parameters stored
  alongside so they can be raised; repeated wrong passwords are slowed down (after five, each try
  waits twice as long, up to five minutes); `wrennie user` resets a password from the station itself.
  The installer gives the station's commands a short name for this (`/usr/local/bin/wrennie`, which
  runs them as the station's user on the station's data, so `sudo wrennie user passwd NAME` is all
  there is to type), and the sign-in page leads to a page anyone may open, `/login/forgot`, that
  says so in steps: no link can be mailed, since a station sends none.
- **Sessions.** A 32-byte random token in an HttpOnly, SameSite=Lax cookie (Secure over HTTPS); only
  its SHA-256 is stored, and it lasts 30 days from its last use. Changing a password signs out
  everywhere else. Every change needs the session's CSRF token, and no request from another site may
  change anything (`Sec-Fetch-Site`).
- **Deny by default.** A pure ASGI middleware (so live streams pass straight through) checks every
  `/api` request against the route list in `engine/src/wrennie/auth/policy.py`; a route that isn't
  listed needs an admin, and a test fails if any route is unlisted. Before signing in, `/api/v2/health`
  says only whether the station is up, and when it last had sound from a microphone or camera (for
  the updater, which asks before and after an update).
- **The listening address** for other apps carries a key that opens the MP3 stream and nothing
  else. The station keeps only the key's SHA-256 (in `secrets.json`), so the address is shown once,
  when it is made; making another stops the old one working, and it can be turned off. Wrennie
  doesn't write request addresses to its logs.
- **An audit log** records sign-ins (and failed ones), people, links, tokens and settings changes.
- Services run as a dedicated unprivileged user with systemd hardening. The few things only root
  can do go through two small helpers that systemd starts as root when the app leaves a request:
  the updater, and `wrennie/power.py` (restart Wrennie, restart or shut down the computer, set a
  clock that isn't kept right). Each does only what it lists. Neither trusts what it finds in the
  station's folder, which isn't root's: a request is read only when it is a small ordinary file, a
  status is put in place whole over whatever is there and never written through a link
  (`wrennie/asroot.py`), and an update request can name nothing but a version.
- No file manager, database console or web terminal ships with the app.
- Configuration is typed, validated and written atomically; it is never sourced by a shell. Secrets
  live in a file readable only by the service, are never sent back to the app, and are scrubbed from
  every message (see [Settings and live changes](#settings-and-live-changes)).

## Updates and packaging

- **What's new.** `engine/src/wrennie/whatsnew.json` says what changed in each version, for
  whoever uses the station: a headline and up to six changes, each a line with (where there is
  one) the page it is on and what the link there says. A test refuses a version without notes. Each account remembers the
  version it was last told about (with its own choices, under `_told_of`); `GET /me/whatsnew`
  gives what it hasn't read since (`whatsnew.since`: an undone update says nothing, a trial build
  counts as installed anew), the app shows it once in a pop-up (`WhatsNew.svelte`), and
  `POST /me/whatsnew/seen` marks it read. Whoever set the station up is new to Wrennie, so the first
  time they open it they get a short welcome instead: the main things it does (`welcome.json`, and
  `first` in the answer), to be kept up to date with them. An account added later starts from the
  version installed. A list longer than the pop-up scrolls in it, with "More below" for as long as
  its end isn't in view. The same notes open again from Station → Updates.
- **The tip about a bird that is often wrong** (`wrennie/scoretip.py`, `ScoreTip.svelte`). The
  false detections of a station are often of the same few birds, and most of them score low, so the
  tip is to give just those birds a higher score to count from (0.80, or 0.85), on their own pages.
  `GET /me/score-tip` says when it is time: once for each admin, after three days with birds of the
  station's own, or as soon as someone has said no to one bird three times in a month (more often
  than yes, most of them under 0.80, the bird without such a score yet). Then it names the bird. A
  bird that becomes one later is told of once, a week or more after the last tip. What was said is
  kept with the account (`_score_tip`). It rises when the app is opened or Review is left, never
  over a page where recordings are being answered, and never after "What's new" in the same
  opening; Settings → Detection opens it again. It changes no score by itself.
- Releases are bundles built by CI from tags (`engine/scripts/build_release.py`,
  `.github/workflows/release.yml`), never a branch pulled onto a device: the engine's wheel,
  hash-pinned requirements for a station, the built web app and a manifest of every file's SHA-256,
  signed with the project's SSH key (`ssh-keygen -Y sign`, namespace `wrennie-release`).
- `deploy/install.sh` installs one (see [deploy/README.md](../deploy/README.md)): each release in
  `/opt/wrennie/releases/<version>` with its own environment, `/opt/wrennie/current` pointing at the
  running one, data in `/var/lib/wrennie`, a sandboxed `wrennie.service`. On a computer with
  BirdNET-Pi it moves the station in the one go: it brings in BirdNET-Pi's history, lets the
  service read (never change) BirdNET-Pi's folder and recordings, and then has Wrennie take over
  (`python -m wrennie.switch over --pick`, the same helper the app asks: see Coming from
  BirdNET-Pi), listening to what the station has of its own or else to the sound card BirdNET-Pi
  recorded from. When Wrennie can't (no sound from the microphone; cameras, whose passwords aren't
  brought over; no microphone), BirdNET-Pi is left as it was with Wrennie beside it, listening to
  BirdNET-Pi's own stream, and the installer says why and ends with status 4. `--beside` asks for
  that: nothing of BirdNET-Pi's is changed, and switching over is left to the app. BirdNET+ V3.0
  isn't BirdNET-Pi's model, so nothing is copied from it: the installer downloads it (about
  200 MB, `wrennie models install`; a download that fails stops nothing, and `--no-model` leaves
  it out) and the app offers to where it is still missing. CI installs it beside a made-up BirdNET-Pi on a machine
  with systemd and checks all of that, down to BirdNET-Pi's files being byte for byte as they were.
- **A disk BirdNET-Pi keeps nearly full.** BirdNET-Pi deletes its oldest recordings once `df` shows
  its disk `PURGE_THRESHOLD` full, so a station that has run for a while sits at that mark and
  anything added makes it delete as much again. (The sound only, with its spectrogram pictures:
  its detections, in `birds.db`, are never deleted by that, and the installer says so wherever it
  speaks of it.) The installer counts only the room beyond what
  BirdNET-Pi keeps free; where Wrennie fits only inside that room it says what BirdNET-Pi will
  delete, as one figure (`DELETES_MB`: what Wrennie takes, with twice its `birds.db` for bringing
  the history in, less the room free beyond what BirdNET-Pi keeps; `share_mb` in the answer to
  `--check`), and goes ahead only on a yes of its own (`--share-disk`; `--yes` alone stops with
  status 3), and a BirdNET-Pi set to stop recording when full (`FULL_DISK=keep`) is never pushed
  there. Once it is done it says how much BirdNET-Pi has deleted already (it tidies every five
  minutes, and a long history takes longer than that to bring in).
  Run again over itself (an update by hand), it counts only what is new: the release, when it
  is the very version there already, replaces its own files; BirdNET's files are there (the
  installed Wrennie is asked, `models check`); and where Wrennie runs the station, the history
  isn't brought in again. With nothing new to put on the disk nobody is asked about deleting, a
  BirdNET-Pi set never to delete isn't refused, and what is said at the end counts what the run
  added (`HELD_MB`), not all Wrennie holds.
  Wrennie's "Always keep free" is set to BirdNET-Pi's room plus half a gigabyte, so on such a disk
  it keeps few or no recordings of its own (BirdNET-Pi's play in it), and the settings review
  doesn't offer BirdNET-Pi's own disk setting while the two share the disk
  (`importers/settings.py`). Once Wrennie has taken over, that would leave it keeping nothing for
  good (BirdNET-Pi's recordings are only its to read, and nothing would ever make room). So one
  job of BirdNET-Pi's is left running, its `disk_check.sh`, which deletes its oldest recordings by
  its own rules once the disk is that full, and Wrennie keeps free only half of what that job
  does (`switch.room_to_keep`; what it kept before is written down, and put back on going back).
  Wrennie's new recordings then take the place of BirdNET-Pi's oldest, as BirdNET-Pi's own did. A
  BirdNET-Pi set never to delete (`FULL_DISK=keep`) has that job paused with the rest.
- `deploy/uninstall.sh` removes Wrennie. It comes with every release and is kept at
  `/opt/wrennie/uninstall.sh` (an update puts the one it came with there once it runs healthy). It
  reads where things are from `wrennie.service`, removes only what is plainly Wrennie's, keeps the
  station's data and its user unless told `--delete-data`, and on a station that has taken over
  from BirdNET-Pi goes back first (`wrennie.switch back`), removing nothing if that fails.
- `deploy/get.sh` is the one line people install with (`curl -fsSL
  https://zach7036.github.io/wrennie/get.sh | sudo bash`): it finds Wrennie's newest release in the
  repository, downloads it with its installer, checks both against the key it carries, and runs the
  installer. Nothing unsigned is run, and a download of it cut short does nothing
  (`tests/test_get_script.py` runs it against a stand-in for GitHub).
- What root does in the station's own folder it does as the station's user (`as_station` in
  `install.sh`), so nothing put there can lead it to write over a file of the system's.
- What runs is never touched before what takes its place is whole: a release goes into a folder
  named by its version, or beside that when it is the one in use (`~2`), and there are never more
  than two. `install.sh`, run on a station that is set up, hands the release to the updater the
  release itself brings, so installing by hand has the same backup and the same way back. Trials
  have versions of their own (`0.2.0-test.3`: `build_release.py --version` has the engine say so).
- Taking over from BirdNET-Pi is undone when it is cut short: at once when it is stopped from
  outside, and by the next one after a power cut, from the note the first one left
  (`switch.undo_unfinished`). It isn't begun while the station has no BirdNET to name birds with.
- The updater (`wrennie/update.py`, run as root by `wrennie-update.service` when the app leaves an
  update request) checks the signature and files, installs beside the running release, backs the
  station up, switches `current` in one step, restarts, and waits three minutes for the new version to
  answer healthy (up to fifteen for one that is seen to be running, but hasn't answered yet: a long
  history can take that long to bring up to date); if it doesn't, it **goes back automatically**, restoring the backup too since a
  migration may have changed the database. Where a microphone or camera was giving sound just before,
  healthy means getting sound from one of them again: any sound, so a quiet yard is no trouble, and
  one that works is enough. When the version it went back to gets no sound either, the update wasn't
  the cause (`old_too` in its status), and it is tried again another night. CI builds a release and installs it on a fresh machine
  with `install.sh` on every change. `.github/workflows/upgrade.yml` goes further whenever the
  installer, the updater or the dependencies change, and weekly: on a machine with systemd it
  installs a signed release, claims the station, updates to a newer one, then gives it a release
  that never answers as itself and checks it's undone (the old version back, the account still
  there); and it installs and starts a release on 64-bit Debian for ARM, the Pi's architecture,
  under emulation, checking BirdNET's runtime loads there.
- **Knowing a newer version is out** (`wrennie/releases.py`). Once a night, and from "Check for
  updates", the station asks GitHub for the project's releases and takes the newest that is
  Wrennie's own: not a draft or a trial, tagged with a version number, and carrying that
  version's bundle (`update.newest_release`). It never asks for the one GitHub calls "latest", and
  an update asked for as "latest" is worked out the same way. The Station page then tells
  admins, with what's new, until it is installed or put aside ("Not now", for that version in that
  browser). "Install updates automatically" is on as a station comes (and for a station that
  moves over, whose owner is told when the old app had it off); with it, the nightly look
  leaves the same request the Update button does, once the version has been out for a day (a release
  that turns out to be wrong can then be taken back before every station has it), and never for a
  version that already failed on this station. Looking can be turned off altogether (Settings → Advanced → Updates).
- **The units come with the code** (`engine/src/wrennie/units`). The installer and every update have
  the release write its own systemd units, keeping the station's folders, port and user, so a unit
  that changed or is new arrives with the version that needs it (going back writes the old ones).

## The installable app, and HTTPS

- **Installable.** The app has a web manifest and icons (`web/static`), so a phone or computer can
  add it to its home screen or dock and open it like an app.
- **The mark** (`web/src/lib/components/Logo.svelte`, with the name beside it in
  `Wordmark.svelte`): the wren, drawn from a few straight cuts and one curve, in one color. It
  has no color of its own: it takes the ink of the words around it, so it is forest on the
  cream page, cream in the dark theme, and cream wherever it stands on forest. In the app it
  stands with no tile, 32 px tall in the menu down the side, 30 on a phone's bar, 34 in the
  first-run steps and 44 on the sign-in page, where the other half of the window is the wren's
  photograph. The installed app's icons are the cream bird on a forest tile (`static/icons`,
  with a full-bleed "maskable" one whose bird keeps inside the middle 80% a phone may cut to).
  The browser tab's (`static/favicon.svg`) is the bird alone on a see-through background,
  forest in a light browser and cream in a dark one (its own `prefers-color-scheme`).
- **Offline** (`web/src/service-worker.ts`). The app itself is kept, so it opens without a
  connection, and so are the last Today, Birds, Insights and Station answers. Signing in, the live
  stream and audio, recordings and every settings and admin page always go to the station and are
  never kept, and signing out clears what was kept. A new version takes over once no page of the
  version before is open.
- **A page left open over an update** (`web/src/lib/connectivity.svelte.ts`, `routes/+layout.svelte`).
  A page belongs to the version it was loaded from, and what the station answers may have changed
  since: a Sound check page open over two updates once stayed on its placeholder for good, and at a plain http address no browser has a service worker to tell of a new
  version. So the page asks the station which version of the app it has (`_app/version.json`) when
  the live feed comes back, which it does within seconds of a restart; when the station answers
  again; when the page is looked at again; and every five minutes. If it is another one, a banner
  says so, and the next page opened is loaded afresh. A display on a wall loads itself again. And a
  page that can't be drawn, for whatever reason, says so and offers to reload (`svelte:boundary`);
  if it is of an older version it reloads by itself, at most once in ten minutes.
- **A station that isn't answering** (`web/src/lib/connectivity.svelte.ts`). A request that gets
  no answer at all (the station is off or restarting, or the device has left its network) is said
  in the app's own words, never the browser's "Failed to fetch", and a banner on every page says
  the station can't be reached, and from when the kept answers are. The app then asks the
  station's health every five seconds, says the moment it answers again, fetches afresh what
  every page shares (its name, its state, the review count, the photos), and offers the page
  again; a page that never opened, because nobody was known to be signed in, opens by itself.
- **While an update is installed**, `/health` says which (`updating`: `releases.being_installed`, from
  the request, the updater's own word and the version that runs), and every page says it calmly: that
  it is being installed, and, once the station stops answering, that Wrennie restarts to finish it.
  Only a station that stays away for ten minutes is then said to be out of reach. What an update does
  to the background work is no finding of the check-up, and for the first minutes after any start
  what isn't running yet is said to be starting (`starting`), not to have stopped. So is a station
  whose engine is up and whose microphones aren't yet, which is so for some seconds after any start,
  "Restart listening" and the end of a pause. One that hasn't started after two minutes is reported
  as an error (`SLOW_START_S`).
- **A restart someone asked for** (Restart Wrennie, Restart the computer, the restart that finishes a
  restore) is said as calmly, in the browser it was asked for in (`connectivity.expect`): that
  browser looks at the station every two seconds until it goes, says which restart it is, and calls
  it out of reach only after three minutes (six for the computer, ten for a restore). A gateway's
  "502" (Tailscale's https address while Wrennie is away) counts as no answer.
- **Stopping** (`wrennie/api/serving.py`). The live feed and live sound go on for as long as a page is
  open, and the web server waits for what it is answering before it stops. So those answers end when
  the server is asked to stop, and whatever else is being answered has twenty seconds. Otherwise
  systemd ends the program by force a minute and a half later, with a bird half saved and the
  background work's lease still held.
- **Alerts on a device** (Web Push, `wrennie/notify/push.py`, the `push` extra): a browser that asks
  gives the station its push address; alerts are encrypted to that browser and signed with the
  station's own VAPID key, made on first use and kept in `secrets.json`. Ended subscriptions are
  forgotten. All of a station's browsers form one notification target with its own level.
  Browsers allow this only on a secure page, and a station at home is nearly always at a plain http
  address. So a computer there is asked by a page of Wrennie's website, which is over https
  (`alerts.html`, opened in a small window by `device.svelte.ts`): it asks the browser, hands the
  push address straight back to the station's page with `postMessage`, and closes. That page only
  answers to a private address (`atHome` is the same rule on this side), the station's page only
  listens to the website's, and the alerts themselves never pass through it: they go from the
  station to the browser's own push service, and a worker under the website's address shows them
  and opens the station when one is pressed.
- **HTTPS.** Browsers allow installing and offline use only on https (or on the station itself), and
  so for a phone's browser to turn alerts on in the app itself. The simplest way, also for use away from home, is Tailscale: `sudo tailscale serve --bg
  8390` gives the station an https address with a real certificate inside your tailnet. Built-in
  local HTTPS with a one-time trust step is a later option.

## Accessibility and screen tests

Every screen is checked in a real browser on every change (`web/tests`, `.github/workflows/e2e.yml`):
the demo station at 1440 px, 1440 px in dark mode and a 375 px phone, for anything running off the
side, console errors and axe's serious and critical findings against WCAG 2.2 AA; and the keyboard's
first stop is "Skip to content". Controls are real buttons, links and inputs, toggles say whether
they're on (`aria-pressed`), focus is always visible, motion respects reduced-motion settings, and
targets are at least 24 px.

A page that has been scrolled can leave a button half behind one of the buttons in a bar that
stays put (the bar along the top, a phone's tabs, the player). Nobody presses it there, but axe
measures the sliver left showing as though it were the whole button, and whether a test met that
would turn on the day's data. So before each whole-page look the tests nudge the page until every
control is clear of the bars' controls, shows enough of itself to press, or is wholly behind a bar
(`web/tests/bars.ts`); a page that can't be cleared is left as it was, for axe to say so.

## Performance budgets

| Budget | Target |
|---|---|
| Sound to screen | About 2 seconds |
| Any API call on a Pi 4 with five years of data | Under 300 ms: Today, a Journal day, a bird's page and the station under 150–200 ms; the Birds list under 300 ms; recent detections under 50 ms; Insights (from the snapshot) under 30 ms |
| The Insights snapshot job | Under 60 seconds, at lower priority, without delaying detection |
| Today screen, first load on a phone | Under 150 KB compressed |
| Engine memory with one model | BirdNET+ V3.0's full build: about 1 GB (on a PC, about 930 MB in use and 1.26 GB at its peak). Its light build: about 420 MB (545 MB at its peak). The installer refuses a computer with less than 1.5 GB and starts one with less than 3 GB on the light build. To be measured on a Raspberry Pi |
| SD-card writes | Clips and database only; no temporary WAV files |

`engine/scripts/bench.py` measures every endpoint (p50 and p95) on a demo station of one or five
years, or on a real station's folder, checks that key queries use their indexes, and times the
snapshot job; CI runs it on a year of demo history with the Pi budgets. On a laptop, a real station
with a season of history (220,000 detections) answers every screen in 2–15 ms.

## Compatibility with BirdNET-Pi

- **Importer.** Reads a BirdNET-Pi or Enhanced database, its settings files and its recordings —
  from its backup, from its files or from the live station beside it, read-only — and brings every
  detection, review, note, pinned clip and setting across, mapping species and fixing timestamps
  (see [Coming from BirdNET-Pi](#coming-from-birdnet-pi), and the
  [guide](BIRDNET_PI_PARITY.md) for what becomes of each setting).
- **Wrennie on an existing station.** Because the app talks only to `/api/v2`, a small read-only adapter
  can serve that API from a BirdNET-Pi database. That lets the new interface run beside the old one
  with a toggle.

## Development and testing

- **No Pi needed day to day.** The engine accepts recorded audio files and network streams as sources,
  and a seeded demo database drives the app.
- **Tests at every layer.** Golden-audio tests with pinned models, property tests for the event builder
  and for time boundaries (midnight, daylight saving, the 48-week calendar), migration tests against
  real snapshots, end-to-end browser tests against a seeded server, and screenshot tests of every
  screen in light, dark and phone widths.
- **CI as the reviewer.** Every pull request is linted and tested in every language, on arm64 as well
  as x86, including a fresh install, an upgrade from the previous release and a forced rollback.
