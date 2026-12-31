# How Wrennie measures

Every insight in Wrennie says how it was measured and how sure it is. This page collects those
methods in one place. The code lives in [`engine/src/wrennie/insights/`](../engine/src/wrennie/insights).

Insights has five tabs, each with its own address: **This week** (at most four things worth
knowing, each a sentence with a link to where it comes from), **Seasons** (who is arriving, who
has gone quiet, which birds to listen for next, and the year bird by bird), **Daily song** (the
day and the year hour by hour, and who sings first), **Year & records** (the yard
list's size, what stood out in the year, and how many species month by month) and **Reports** (a week, a month or a year set against the one
before). A quiet **Research** link under them leads to what few people open often: Explore the
data and its downloads, station accuracy and the confidence charts, the weather charts and each
bird's temperatures, the tables of arrival dates, night calls, and busy and quiet days. Each
thing is shown once, on the page it belongs to. A chart says in a line under itself what it
counts; nothing opens to explain it.

**Worked out, not shown.** When the pages were thinned, a few measures lost their
place on a page. The engine still works them out, and the API still gives them, so each can come
back under Research without new work: the estimate of how many species visit in all, the lists
of firsts and of streaks, the tables year by year, who is up and down on a year ago, and the
first song set against sunrise week by week. Their methods stay below, marked *(not shown)*.

## Principles

1. **Count days and visits, not clips.** BirdNET listens in 3-second windows, and a singing wren
   can fill hundreds of them in a morning. Wrennie merges windows into *detections* and detections
   into *visits* (runs with no gap longer than 5 minutes, unless the station says otherwise), and
   most insights measure *days heard* or *hours present*. A chatty bird can't win a record by
   talking a lot.
2. **Divide by listening time.** The engine records how much audio it analyzed in every hour. A
   power cut or restart is left out of every comparison, so it can't read as a quiet day or a late
   arrival. Imported history (from BirdNET-Pi or Enhanced) has no such record: there, a day with
   any detection counts as a full day of listening, and the app says so.
3. **Compare like with like.** Weather effects compare an hour with the same hour of the day within
   a week either side. Year-over-year comparisons use the same calendar days. Dawn is measured from
   sunrise, never the clock.
4. **Respect your word.** A detection you said no to never counts, and nothing counts of a bird
   you've left out ("Never count this bird" on its page, or a no to each recording Review played
   of it), however sure the model is. A yes to one recording confirms the bird; so does "Yes, I
   have this bird" on its page, recording or not. Either applies to the bird's whole history at
   once and can be taken back. A detection that wasn't a wild bird (a recording, a pet, the TV)
   leaves every count without a mark against the bird.
5. **Ask for more evidence from strangers.** A detection counts when the bird was heard in at least
   two windows scoring 0.70 or more, or once at 0.85 or more. A bird already *established* at your
   station (strongly detected on two or more days, or confirmed by you) counts on one clear
   detection. Anything weaker is kept, but waits unconfirmed. And how likely the bird is here in
   that week of the year decides the rest (BirdNET's location model, a number from 0 to 100 for
   how often people near the station report it then): from 50 it counts at once, new to the list
   or not; from 10 to 49 it counts if it is on the list already, and a new one waits for your
   yes; under 10 it is set aside, kept but not counted, however sure the sound was. A bird
   of another part of the world (never expected within about 1,500 miles of the station in any
   week of the year) isn't listened for at all, unless you have confirmed it or put it on
   Always allow. (Both lines, and that switch, are the station's to
   change, in Settings → Detection → Which birds count.)
6. **Say how sure.** Each finding carries a strength: **Clear pattern**, **Early sign** or **Too
   early to tell**. Anything too thin stays off This week. And say how fresh: Insights are worked
   out in the background every 15 minutes (and shortly after a review), and each page says when.
7. **Keep the faint layer apart.** Faint detections are kept, never counted, and never mixed into
   a count, list or insight. They appear only where they're labeled as such: hatched days on a
   bird's calendar. What was set aside for being unlikely here is kept apart the same way: it is
   in Review → Set aside and nowhere else.

## Definitions

| Term | Meaning |
|---|---|
| Listening day | A day with at least 12 hours of analyzed audio (today: half the hours so far) |
| Days heard | Listening days with at least one confirmed or verified detection of the bird |
| Established | A bird detected strongly on at least 2 days here, or one you confirmed |
| On the list | A bird heard clearly at least once when it was likely here, or one you confirmed |
| Likely, possible, unlikely | How often people near the station report the bird in that week of the year, on BirdNET's location model's scale of 0 to 100: 50 or more, 10 to 49, under 10. It isn't the chance that the bird is in the yard: a quiet or night bird is reported less often than it is there |
| Visit | A run of a bird's detections with no gap longer than 5 minutes (Settings → Detection → Visits, returns and rarities) |
| Back | Heard again after 14 days away or more (the same setting); alerts and Today's stories use it. Migration's *Back* is about stays, below |
| Rare here | Heard on 3 days or fewer in all the time the station has listened (the same setting). An alert calls it rare once the station has 30 days behind it: in its first weeks every bird would be |
| Stay | A run of days a bird was heard, broken only by an absence too long to be chance (below) |
| Arrival | The first day of a stay that follows a real absence |

## The words Wrennie uses

One word for one idea, on every page. New here, Back, Gone quiet and Gone for now are decided by
the migration measures alone (below); the Birds page and each bird's page take them from there.

| Word | Meaning |
|---|---|
| **Confirmed** | A detection that counts: it met the bar in principle 5, or you said yes (*Confirmed by you*) |
| **Confirmed by you** | Said of a bird: you said yes to one of its recordings, or "Yes, I have this bird" on its page or on the Birds page. Every bird on the Birds page says this or the next |
| **Identified by BirdNET** | A bird that counts because BirdNET named it and it is likely here: nobody has said yes to it. Nothing to do; the Birds page's "Identified by BirdNET" filter lets you say yes to several quickly |
| **Waits for your approval** | A bird heard clearly when it was only possible here, and not on the list yet. Nothing of it counts until you say yes, in Review or on its page; then all of it does |
| **Set aside** | Heard when the bird was unlikely here: kept, not counted, not asked about, no alert. Listed in Review → Set aside for 30 days, each with "It was here" |
| **Left out** | A bird you've said never to count, or said no to in each recording Review played. Its page can bring it back |
| **Heard once** | A bird counted on one day only that nobody has confirmed. Nothing to do: it says how little the bird's place on the list rests on, until it is heard on another day or confirmed |
| **Faint** | A detection that's kept but doesn't count: too weak or too brief for the bar |
| **New here** | A bird whose first stay began in the last 30 days, after the station had listened long enough to know it wasn't there before |
| **First confirmed** | New here, but heard faintly before its first confirmed day |
| **Back** | A new stay after a real absence, in the last 30 days: "Back after 51 days" |
| **Gone quiet** | A bird still in its stay, missed on so many listening days that chance would explain it less than 1 time in 20 |
| **Gone for now** | A bird whose stay has ended, in the last 60 days |

## Seasons: arrivals and departures

- **Absence.** A stay ends after 21 listening days without the bird, or longer for birds heard only
  now and then: long enough that missing a bird by chance would happen less than 1 time in 20
  (for a bird heard on a share *p* of days, *n* days where (1 − *p*)ⁿ < 0.05).
- **Arrival dates** are trusted only when the station listened on at least 80% of the 14 days
  before; otherwise the table marks them with an asterisk ("may have arrived sooner").
- **Earlier or later than last year** pairs each arrival with the nearest arrival within 90 days of
  the same date a year before.
- **May leave soon**: the bird is here now, and last year's stay covering this date ended within the
  next 21 days. One year of history is a hint, not a rule.
- **Gone quiet**: a bird heard on at least 5 days of its stay, then missed on so many listening days
  that chance would explain it less than 1 time in 20.
- **Gone for now**: a stay of at least 5 days that ended (see Absence) in the last 60 days.
- **Listen for next** (Seasons): the birds people near the station report most often in the next
  four weeks that the station hasn't heard in the last 30 days, from BirdNET's location model. Each
  is said in words by its number on the model's scale: "reported often near here" (50 or more) or
  "reported now and then" (10 to 49), with the weeks it peaks in. The number itself is never shown
  bare: it isn't a chance, and "52 of 100" read as one.

## Daily song

- **A year of song, hour by hour**: detections per listening hour for each hour of the day, week by
  week, over the last year, with sunrise and sunset drawn on top.
- **Mornings**: a morning's first songs are looked for from two hours before sunrise, and only on
  mornings the station listened from then until an hour after sunrise. A bird already heard earlier
  that night (from an hour after sunset) is left out of that morning: night calls are often migrants
  passing over, or not birds at all, and would make the chorus look hours early. Night birds, such as
  owls, are always left out.
- **Who sings first**: each bird's first song minus that morning's sunrise; the median over the last
  30 days, for birds heard on at least 5 mornings. The bird's own page uses the same mornings.
- **The chorus starts** *(not shown)*: each morning's earliest first song; the median over the week,
  to draw week by week against the sunrise.
- **Usually first**: the bird that really was the first on the most mornings of the last 30 days. It
  "usually sings first" from 60% of the mornings on; from 30% on, the page says on how many of them it
  was. No bird is named under that.
- **Through the day**: how many *kinds* of birds are heard in each 20 minutes, from two hours before
  sunrise, averaged over the last 30 days. Counting kinds rather than detections keeps one chatty bird,
  or a night of migrants, from drowning out the chorus.
- **Big night**: detections between an hour after sunset and an hour before sunrise. A big night
  ranks in the top tenth of the last 60 nights that had calls, with at least 1.5 times a typical one.

## Weather

Each daylight hour with at least 45 minutes of listening is compared with what the same hour of the
day brought within a week either side. For each kind of weather, Wrennie divides *all* detections in
those hours by *all* that was usual for them (a ratio of sums; averaging per-hour ratios runs low
when counts are small). The hours of one day are alike (one busy bird, one storm), so what counts as
evidence is the number of separate days: the 90% range is worked out from how much the days differ
from one another, and nothing is said of a kind of weather before it has been there on 8 days. A result
is called only when its range stays clear of "usual" by 5% and chance alone would show as much in
fewer than about 1 of 20 stations' whole pages, all fourteen kinds of weather together. It is an early
sign up to 25 days.

"Warmer" and "colder" mean than usual for that hour at that time of year, so the season doesn't
masquerade as a temperature effect. Rain and wind also make birds harder for a microphone to hear;
the app says so wherever it matters.

**How warm it was when each bird was heard** is a description, not a comparison: for each bird,
the temperatures of the hours it was heard in over the last year, given as the middle one and the
range the middle half fell in, beside the same for every hour of the year. An hour counts once
however much the bird sang in it, and a bird is listed from 20 such hours on. It says when the bird
was here and singing, not what it prefers: a summer visitor is heard in the warm because it is
here in summer.

## The yard list and streaks (Year & records)

- **Yard list**: every species with at least one confirmed or verified detection.
- **How many species visit in all** *(not shown)* uses the
  Chao2 estimator: how many species turn up on only one or
  two days predicts how many are still passing unheard. One-day birds include misidentifications,
  so confirming them sharpens the estimate.
- **Streaks** *(the lists aren't shown; a bird's own longest is on its page)* count listening days in a row; a day the station was off doesn't break a streak.
- **Each year** (or the year so far) gives its species, the bird of the year (the most days
  heard), biggest day, birds new to the yard and days listening. *Share as a picture* draws the
  same card as an image in the browser; nothing is sent anywhere unless you share it.

## Today's story

The bell along the top of every page ("What's new today") says what is unusual about the day:
four things at most, the most notable first, a line each. The Today page's headline is the
day's biggest news about a bird (how many are new, rare, unusual or back,
never a bird's name), with every such bird on a pill under it, however many there are. A day
with nothing unusual has no stories.

| Story | When it is told |
|---|---|
| New here | The bird's first confirmed detection ever |
| Back | Heard again after the "back after" days away (Definitions, above), whichever year it was last heard in. A bird's first song of the calendar year is not a story of its own: each January nearly every bird would be one |
| A rare visitor | Heard today, and *rare here* (Definitions): only once the station has 30 days behind it |
| Unusual here this week | Heard today, on ten days at most around this time of year (a month either side, in any year), and out of season by BirdNET's location model: under 20 on its scale this week and under a quarter of the bird's own best week (or under 10 in every week of the year). It is told only of a bird that counts: one set aside as unlikely makes no story |
| Gone quiet | Heard on at least 10 of the 14 days before today, but neither yesterday nor today. Said from 9 in the morning, and only if the station heard other birds yesterday (so it was listening) |
| A busy day | Today's detections, in the hours that are over, are at least one and a half times what is usual by this hour |
| Quieter than usual | They are half of it or less. Said from 9 in the morning, and only when the station is known to have listened through three quarters of today so far: a day off is never called a quiet day |

*Usual by this hour* is the middle one of the last fourteen days' counts by the same hour, leaving
out days the station heard nothing at all. It needs seven such days and at least 20 detections:
below that, one day differs from the next by chance. A bird is given one story, the most notable.

## Reports and the year in birds

A **report** covers a calendar week (Monday to Sunday), month or year, set against the one before.

- **Like for like.** Totals are per listening day, so a week with an outage isn't a quiet week. A
  period still under way is set against the same stretch of the one before (Monday to Wednesday
  against Monday to Wednesday), never the whole of it, and today isn't set against a whole day before
  8 PM (`over` in the answer: the days that are finished). Two periods are compared only when the
  station listened enough in both (on 3 days for a week, 5 for a month, 14 for a year) and for about as
  long in each (the shorter at least 80% of the longer); otherwise the report compares nothing.
- **Birds are ranked by the days they were heard on**, then by detections. Each is shown with its
  days in the period before.
- **New** means heard here for the first time ever in the period, not "absent last time". **Back**
  means heard again after at least as many days away as the station counts as a return (Settings →
  Detection; 14 unless changed). **Every day** is every listening day, from three on. **Not heard**
  lists the regulars of the period before (heard on half its listening days or more, of at least
  five) that weren't heard in this one.
- **Busiest day** is the day with the most kinds of birds; **busiest hour** is the hour of the day
  with the most detections.
- The **weekly alert** is this report in a few lines, with a link to it.

**The year in birds** names the birds that stood out by days and mornings, so the loudest bird
doesn't take every title. The *bird of the year* was heard on the most days. The *dawn chorus
champion* was the first bird heard on the most mornings: the earliest first detection between two
hours before sunrise and six after, on mornings the station listened from before dawn, leaving out
night birds and any bird already heard that night. It needs ten such mornings. The *night owl* is
a bird at least 60% of whose detections that year fell between 9 PM and 5 AM, heard on the most
nights (three or more; the small hours count for the evening before). The *rarest find* is a bird
that is rare here by the station's own meaning and was heard that year: one somebody confirmed in
Review if there is one, otherwise the clearest, marked as not checked (and left off the picture).

## Up and down, and days that stood out (Research)

- **Who's up, who's down** *(not shown)* compares the share of listening days a bird was heard over the last
  30 days with the same 30 days a year before. A bird is listed only when the gap is at least 15
  points and Fisher's exact test says chance hardly explains it, allowing for two things: a bird
  heard one day is likely to be heard the next, so 30 days say less than 30 separate looks would; and
  many birds are looked at together, some of which would differ by chance (Benjamini–Hochberg).
  Until the station has a year of history, the page says when comparisons will begin. A reason
  stands beside a bird only where the numbers are one: it wasn't heard at all in those days a
  year before, or not at all in these.
- **Days that stood out** sets each of the last 90 days against the usual for its own time of year:
  the middle one of the listening days within two weeks either side. A day is *busy* with half
  again as many detections or more, *quiet* with half as many or fewer. Only days the station
  listened through are counted, on both sides of the comparison, so an outage is never a quiet
  day; days whose usual is under 20 detections are left alone, since such days differ by chance;
  and today, still under way, is left out.

## Station accuracy (Research)

- **Listening** is the share of hours with analyzed audio; a gap is an hour with less than 30 minutes.
- **How often the station is right** comes from spot checks (Settings → Detection → Spot checks;
  off unless turned on): each night a few of the detections the
  station counted the day before are picked at
  random, each as likely as any other, for a person to listen to. A busy day has no more picks
  than a quiet one, so each answered pick stands for its day's detections divided by that day's
  answered picks, and the share is the weighted one. Its 95% range (Wilson) treats the answers as
  worth `(Σw)² / Σw²` equal ones, Kish's effective sample size, which is fewer than were given when
  the days differ a lot: the range is as wide as that calls for. Nothing is shown before 20
  answers. Picks left unanswered, answered "not sure", or that weren't a wild bird are left out.
  It describes detections that were counted and have a recording; ones kept without a recording
  can't be listened to.
- **What counts as a check.** Every figure below counts each detection once, by the answer that
  stands, and only when someone listened to that very detection: an answer given to a whole visit
  is one check, however many detections it settled. "Not a wild bird" says nothing about the model
  and is left out. Spot checks are checks like any other and are counted in.
- **How often IDs hold up** is the share of checked detections you confirmed, per bird. A bird with
  10 or more answers gets an estimate that allows for chance:
  beta-binomial partial pooling, where the bird's answers are joined by some answers' worth of the
  station-wide share (and half an answer each way, so a perfect record still leaves room for doubt).
  How many answers' worth depends on how much the birds here differ from one another: the more they
  differ, the less each is pulled toward the rest (a moment estimate of the beta-binomial's spread,
  kept between 2 and 50). Birds with fewer answers show the plain share, in grey; "often
  misidentified" uses the estimate once there is one. Most answers are about detections Review
  asked about because they were uncertain or unusual, so these shares run lower than the station as
  a whole; the spot checks say what that is.
- **Checked against your answers** puts each checked detection (once, by its current answer) in a
  band of the model's confidence and shows how often you agreed, with a 95% Wilson range. It says
  whether the threshold suits your station: yeses below it mean a lower one would count more real
  birds, noes above it mean a higher one would keep mistakes out.
- **A detection you said was a different bird** counts for the bird you named, as one a person
  identified (once, where that bird has its own detection at that moment), and against the bird the model named: a "no" in that bird's share, and a disagreement
  at that confidence. The model's own answer is kept with the detection, so undoing puts everything
  back.
- **How clearly birds come through** averages, week by week over six months, the best score each
  bird reached each day. A bird counts once a day, so a chatty one doesn't set the line, and a week
  with fewer than 15 such scores has no point. The page says how the last four weeks stand against
  the twelve before; a drop of 0.03 or more is raised as an early sign, when it is more than the weeks
  differ from one another anyway (Welch's test). Only weeks since the station last moved are used. It can mean a tired or wet
  microphone, a noisier yard, or only the season changing who sings.

## A bird's peak weeks

On each bird's page (Patterns → When in the year), the four weeks of the year it is heard most: the share of listening days it
was heard on, week of the year by week of the year, over all the station's years; the best run of
four weeks (the year is a circle, so a run can cross New Year). Nothing is named until the station
has listened in 40 of the year's weeks, because until then the weeks it knows are the only ones
there are and "now" would always be the peak. A bird whose best four weeks stand less than 15
points above its year-round share has no peak, and is said to be heard all year.

## Imported history

What BirdNET-Pi or Enhanced counted counts here: every bird on its list is on this one, with every
visit it counted.

- **Scores are put on one scale.** BirdNET-Pi's *sensitivity* setting bends its scores (at the
  default 1.25, a saved 0.70 is 0.76 on Wrennie's scale), so each score is converted using the
  sensitivity saved with it.
- **Bird names are the model's.** BirdNET+ V3.0 follows a newer checklist than BirdNET-Pi's models
  did. A bird it names otherwise comes over under its name (the Cooper's Hawk is *Astur cooperii*
  now), and one it counts with another is counted with it, so a bird's history and what is heard
  from now on are one bird's.
- **Your reviews from the old station still decide**, each for its own recording: a recording
  marked wrong there is a no to that recording here, and one marked right confirms its bird.
  Nothing that came over is asked about one recording at a time. A recording hidden from its
  statistics comes over as "not a wild bird", and an answer that was only ever given to a whole
  visit at once isn't taken for a check of each recording.
- **How likely each bird was here decides the rest**, by the week each detection was heard in, as
  for what is heard from now on (principle 5): a bird that was only ever possible when it was
  heard waits for your approval, and what was heard of a bird when it was unlikely is set aside. No
  recording of those may be left, so Review lists them under its questions ("less usual birds
  from BirdNET-Pi Enhanced") with "I have this bird" and "Leave it out". One yes brings a bird
  back with all its days.
- **A visit Wrennie's own rule wouldn't have counted** (heard faintly, or only once) is marked as
  counting on BirdNET-Pi's word. It stays counted unless you say no to it or leave its bird out.
  It doesn't make its bird "known here": what Wrennie hears from then on has to earn that by
  Wrennie's rule.
- **Comparing years across the move.** Imported years count by BirdNET-Pi's bar and later years by
  Wrennie's, which asks for more, so the same yard may show fewer faint visits after the move than
  before it. BirdNET+ V3.0 is also a different model from the one BirdNET-Pi ran: it hears some
  birds better than others and scores them differently. A change at the date of the move is as
  likely the station's as the birds'.

## Explore and exports

Explore the data offers four measures, all divided by listening time: *days heard*, *visits*, *detections*
and *detections per listening hour*, grouped by day, week, month or hour of day. Every chart can be
downloaded as CSV, and **Every detection (CSV)** exports the raw rows, including rejected ones,
marked with their status.

- **A period still under way** (today, this week or this month) is flagged under the chart, with the
  number of listening days so far: one day can swing it.
- **The Birds page over a stretch of time** (Heard: the last 24 hours, 7, 30 or 90 days, or 12
  months) counts only what counts everywhere else: confirmed and verified detections. The last 24
  hours are the 24 hours before now; the longer stretches are whole days ending today. *Clearest*
  sorts by a bird's best score in the stretch, which says more than an average over faint and
  clear calls alike. **Export** saves the birds shown, in the order shown, as a CSV made in the
  browser: detections, days heard, clearest score, first and last heard on the station's clock.
- **This year against last** places every week in its week of the year (weeks start on Monday), so
  the two years line up even when the station started listening part-way through a year.
