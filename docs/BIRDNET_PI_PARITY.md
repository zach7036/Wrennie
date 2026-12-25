# Coming from BirdNET-Pi

Where everything you knew in BirdNET-Pi is in Wrennie. In the app, press Ctrl/⌘K and type the old
name (“Apprise”, “Species Stats”, `SF_THRESH`) to be taken there.

This page is written from `web/src/lib/data/birdnetpi.json` by `engine/scripts/parity_doc.py`;
the app's search reads the same file.

**157 things:** 140 in Wrennie now, 0 on the way, 17 left out on purpose (each with what to use instead).

## Moving over

Your birds are still named by BirdNET. BirdNET is the model; BirdNET-Pi and Wrennie are two apps
around it, and Wrennie listens with BirdNET+ V3.0, the newer version of the model your BirdNET-Pi
uses.

Installing Wrennie on the computer your BirdNET-Pi runs on moves the station in the one go: what
your BirdNET-Pi heard comes in, its recordings play, BirdNET-Pi is stopped, and Wrennie takes the
microphone and the address you already use for the station. BirdNET-Pi is never removed, and
nothing of it is changed: **Go back to BirdNET-Pi** starts it again as it was, whenever you like.
That, and everything else about the move, is in **Settings → Advanced → Coming from BirdNET-Pi**,
and in the setup wizard:

- **On the same computer.** Wrennie reads your BirdNET-Pi where it is (the installer shows it
  BirdNET-Pi's own folder and its recordings, to read and never to change).
  “Bring in what it heard” reads a copy of its history, its recordings play from its own folder,
  and “Look through its settings” lists what each would become. Before you remove BirdNET-Pi one
  day, press “Keep copies here” under Its recordings, so they stay.
- **From its backup.** In BirdNET-Pi, Tools → System Controls → Backup data downloads one file with
  its history, its settings and its recordings. Choose that file in Wrennie: the recordings become
  the station's own (uncheck “Bring its recordings too” to leave them behind), and the settings are
  listed for you to look through. BirdNET-Pi's backup leaves out two of its files: its whitelist
  (`whitelist_species_list.txt`) and its front-page note (`custom_info.html`). If you had either,
  add it from BirdNET-Pi's folder as a file of its own.
- **A file at a time.** A copy of `birds.db` for what it heard; `birdnet.conf` and its other
  settings files for how it was set up.

With what it heard come your reviews, favorites, notes, each bird's alerts and the weather it
recorded. Its settings are only ever proposed: each line shows what BirdNET-Pi had, what Wrennie
would set and what the station has now, and only what you leave checked is taken. Passwords are
never brought over (the web page's, a stream's, Home Assistant's token): the list says where to
type each again. Doing any of it again adds only what is new, and leaves alone what you have
changed here since. The last column of the Settings table says what becomes of each setting.

## What works differently

Most of what you set comes over as it was. These work differently in Wrennie, on purpose:

- **Quiet hours** hold alerts until they end, then send them together; BirdNET-Pi dropped them.
- **The weekly report** comes on Sunday evening, for Monday to Sunday (BirdNET-Pi's came on Monday
  at 1 AM, for the week that had just begun).
- **Alerts** come once a visit at most, and a burst of birds comes as one message unless a place
  asks for a message for each bird. Times follow the station's clock (without seconds),
  confidences have two decimals, and the station's place is given to about a kilometer.
  `{min_confidence}`, `{sensitivity}` and `{overlap}` say Wrennie's own settings.
- **BirdWeather** gets each counted detection once (a song, however many seconds it lasts), with
  its own recording; BirdNET-Pi sent every three seconds of it, with the whole recording, voices
  and all.
- **The uptime monitor** is told every few minutes while the station hears sound (BirdNET-Pi told
  it after each recording, every 15 seconds or so): give the monitor a grace period longer than
  that.
- **The eBird checklist** holds only the birds a person confirmed.
- **While both run** on one computer, BirdNET-Pi goes on sending its own alerts, BirdWeather
  uploads and heartbeat: turn them off there (or leave them off here) so nothing comes twice.

## Programs that called BirdNET-Pi

BirdNET-Pi's `/api/v1` answered anyone on the network without signing in. Wrennie's API is
`/api/v2`, and a program calls it with a token made in Settings → People & sharing → Tokens (a
read token is enough to look). Once Wrennie answers at BirdNET-Pi's address, `/api/v1` says where
to look instead, a link from an old alert (`/?filename=…`) or a recording's address (`/By_Date/…`)
opens that detection's page, and `/stream` says where the live sound went: Live → Play in other
apps makes an address for VLC, Home Assistant or a speaker.

| BirdNET-Pi `/api/v1/…` | Wrennie `/api/v2/…` |
|---|---|
| `system/health` | `health` |
| `weather/current` | `station` (its `weather`) |
| `dashboard/now` | `now` |
| `detections/recent` (and `?format=csv`) | `events?counted=true`; `stream` as they come; `export/detections.csv` |
| `detections/visits`, `detections/timeline` | `species/{id}/visits`, `days/{date}` |
| `species/list`, `species/search`, `species/detail` | `species`, `birds/heard`, `birds/search`, `species/{id}` |
| `analytics/…` | `insights`, `insights/{topic}`, `explore` (and `explore.csv`) |
| `reviews/…` | `review/queue`, `review/waiting`, `reviews` |
| `station/doctor` | `checkup` |
| `exports/ebird/preview` | `export/ebird` |
| `image/{sci_name}` | `photos`, `species/{id}/photo` |
| `notes` | in `species/{id}`; `species/{id}/notes` to add one |
| `system/updates` | `update` |
| `species/prefs` (POST) | `species/{id}/prefs` |

## Settings

Every setting BirdNET-Pi had, in `birdnet.conf` and its other files.

| In BirdNET-Pi | In Wrennie | Where, or why not | When you move over |
|---|---|---|---|
| `SITE_NAME`, Site Name | Station name | Settings → Station | Brought over. |
| `LATITUDE`, `LONGITUDE` | Where it listens | Settings → Station (with the time zone) | Brought over. |
| Select a Timezone, Timezone | The station’s time zone | Settings → Station → Where it listens |  |
| Time and Date, retrieve time automatically, `NTP` | Is the clock right? | Station → Check-up says whether the computer keeps its clock right over the network, and where it doesn’t, sets it from the device in your hand. The time zone is in Settings → Station |  |
| `WEATHER_ENABLED`, Enable weather syncing, Location & Weather | Keep a record of the weather here | Settings → Station → Weather | The record is kept here whatever it was set to: off there doesn’t turn it off here (Settings → Station does). |
| `HA_URL`, `HA_TOKEN`, `HA_TEMP_ENTITY`, `HA_WEATHER_ENTITY`, Home Assistant URL, Local weather (optional), Temperature entity, Weather entity | Your own sensors (Home Assistant) | Settings → Station → Weather → Your own sensors: a thermometer and a weather entity, read every ten minutes and used in place of Open-Meteo’s estimate, with a button to read them now | Brought over. `HA_TOKEN`: Not brought over (it is a password): paste it again in Settings → Station. |
| `custom_info.html`, Front-page info box | A note on the Today page | Settings → Station → A note on the Today page: a few words for whoever opens the app, with bold, italic, lists and links, shown as you type. It is text and never HTML, so a note can’t carry a script or a form | Brought over as text and links: a note here is never HTML. |
| `CUSTOM_IMAGE`, `CUSTOM_IMAGE_TITLE`, Custom Image, Custom Image Absolute Path, Custom Image Label | A picture on the Today page | Settings → Station → A picture on the Today page: a photo you choose from this device (no file path on the Pi), or a still from a camera, which the station fetches itself each minute so the camera needn’t be reachable from outside and its password stays on the station. With a caption, and a Try it button for the camera | `CUSTOM_IMAGE`: A camera’s address comes over as the picture on Today, without its password (typed again in Settings → Station). A file on the BirdNET-Pi doesn’t: choose the photo there. `CUSTOM_IMAGE_TITLE`: Comes over with the camera’s picture, as its caption. |
| `BIRDNETPI_URL`, BirdNET-Pi URL, Custom URL | Its web address | Settings → Station → Its web address: with it, an alert about a bird carries a link straight to its recording, and share links start with it | Not brought over: it is BirdNET-Pi’s own address. Give Wrennie’s in Settings → Station. |
| `SIDEBAR_SITE_NAME`, Show the Site Name under the logo in the sidebar | *Left out* | Wrennie always shows the station’s name, at the top of every page: set it in Settings → Station. | Nothing to bring: the station’s name is always shown. |
| Display & Units | Appearance & units | Settings → Appearance & units for everyone; Your account for yourself |  |
| `COLOR_SCHEME`, Color scheme, Dark Mode, Light Mode, birdnet-theme | Theme | Settings → Appearance & units for everyone; the account menu at the top of every page, or Your account, for yourself | Brought over. |
| `TEMPERATURE_UNIT`, Fahrenheit (°F), Celsius (°C) | Temperature unit | Settings → Appearance & units; Your account for yourself | Brought over. |
| `WIND_SPEED_UNIT`, Wind speed, Miles per hour (mph), Kilometers per hour (km/h) | Wind unit | Settings → Appearance & units; Your account for yourself | Brought over. |
| `TIME_FORMAT`, Time format, 12-hour (4:37 PM), 24-hour (16:37) | Clock: 12 or 24 hours | Settings → Appearance & units; Your account for yourself | Brought over. |
| `NUMBER_FORMAT`, Number format | How numbers are written | Settings → Appearance & units; Your account for yourself | Brought over. |
| `DATABASE_LANG`, Database Language, Language & Species Info | Bird names language | Settings → Detection → Bird names. Safe to change at any time: birds heard before are renamed too | Brought over. |
| `INFO_SITE`, Site to pull additional species info from, Additional Info, allaboutbirds.org, ebird.org, Field guide → | Field-guide links | Each bird’s page links to All About Birds (for stations in the Americas, under the bird’s English name whatever language the station uses), to Wikipedia in the station’s language and to xeno-canto, all at once; Settings → Appearance & units → Field guides chooses which. eBird’s own pages aren’t linked yet: eBird files each bird under a code of its own, which Wrennie doesn’t carry | Not brought over as a choice: every bird’s page links to All About Birds, Wikipedia and xeno-canto (eBird’s own pages aren’t linked yet). |
| `REC_CARD`, Audio Card, Audio Settings | Microphones and streams | Settings → Listening (with a three-second listening test) | Brought over. |
| `RTSP_STREAM`, RTSP Stream | Add a stream | Settings → Listening → Microphones and streams: rtsp, http or https, as many as you like | Brought over without its password, which is typed again in Settings → Listening. |
| `CHANNELS`, Audio Channels | Which side a microphone listens to | Settings → Listening, for each microphone or stream: both sides mixed, or only the left or the right | Nothing to bring: Wrennie takes one channel from any sound card (a “hw:” card comes over as “plughw:”), mixing both sides of a stereo microphone. One side can be chosen in Settings → Listening. |
| `RTSP_STREAM_TO_LIVESTREAM`, Select a stream... | Which microphone you hear | Live → Sound → Microphone: when the station has more than one microphone or stream, each listener chooses which one they hear and see, for themselves and without changing anything for anyone else | Nothing to bring: each listener chooses which microphone they hear, on Live. |
| `RECORDING_LENGTH`, Recording Length | *Left out* | Wrennie listens without a break instead of recording fixed-length files, so nothing is cut off between them and there is no length to set. | Nothing to bring: Wrennie listens without a break. |
| `ICE_PWD`, Icecast, icecast2.service | The microphone in other apps | Live → Play in other apps makes an address that VLC, a network speaker or Home Assistant can play: an MP3 stream, made only while something is playing it. There is no Icecast server and no password to set: the address carries a key that opens that one stream and nothing else, and making a new address stops the old one working | Never brought over (it is a password), and there is no Icecast here: Live → Play in other apps makes an address with a key. |
| `MODEL`, Select a Model, Detection Model, `BirdNET_GLOBAL_6K_V2.4_Model_FP16`, `BirdNET_6K_GLOBAL_MODEL` | Model | Wrennie listens with BirdNET too: BirdNET+ V3.0, the newer version of the same model (its size is in Settings → Advanced → Model). It knows more birds, and a few are filed under newer scientific names. The older models aren’t offered | Not brought over: Wrennie listens with BirdNET too, in its newer version, BirdNET+ V3.0. Birds it names otherwise come over under its names. |
| `CONFIDENCE`, Minimum Confidence, BirdNET-Lite Settings | How sure before counting a bird | Settings → Detection | Not brought over: the newer BirdNET model here (V3.0) scores the same call higher than the older model did, so the old number would count far more. Wrennie keeps its own (0.70 as it comes), to raise or lower in Settings → Detection. |
| `SENSITIVITY`, Sigmoid Sensitivity | Sensitivity | Settings → Advanced → Model | Not brought over: it bent the old model’s scores. Wrennie’s own sensitivity stays as it is. |
| `OVERLAP` | A fresh look every… | Settings → Advanced → Listening windows (how often the station listens afresh) | Brought over. |
| `PRIVACY_THRESHOLD`, Privacy Threshold, Human-voice filtering | Leave out recordings with voices | Settings → Detection → Voices and other sounds (the exact level is in Advanced) | BirdNET-Pi always left out recordings with voices, and Wrennie does too. A stricter setting there is a stricter one here. |
| `DATA_MODEL_VERSION`, Species range model V2.4 - V2 | *Left out* | Wrennie uses BirdNET’s newest location model (Geomodel V4.1), so there is no version to choose. What it decides is in Settings → Detection → Which birds count. | Not brought over: Wrennie uses BirdNET’s newest location model. |
| `SF_THRESH`, Species Occurrence Frequency Threshold | Which birds count | Settings → Detection → Which birds count: for each week, how often people near you report a bird, on a scale from 0 to 100. From 50 a new bird counts by itself, from 10 to 49 a new one waits for your yes, and under 10 a bird is set aside. A bird never expected within about 1,500 miles (2,400 km) of you isn’t listened for at all. Both lines can be moved. BirdNET-Pi’s own value isn’t brought over: the newer location model rates birds on another scale | Not brought over: the newer location model rates birds on a scale of its own. Where a bird counts by itself, and where it is set aside, is in Settings → Detection. |
| `include_species_list.txt`, Custom Species List, Included Species List | Listen only for | Settings → Detection → Which birds: with any bird on the list, every other bird is ignored | Brought over. |
| `exclude_species_list.txt`, Excluded Species List, Excluded | Never listen for | Settings → Detection → Which birds → Never listen for: the bird isn’t detected or recorded at all. To keep what is heard of a bird and only leave it out of the counts, use Never count this bird on its page (At your station) | Brought over. |
| `whitelist_species_list.txt`, Whitelist Species List, Whitelisted Species List, Whitelisted | Always allow | Settings → Detection → Which birds: counted however unlikely it is here: always listened for, never set aside and never made to wait for your yes | Brought over. |
| `confirmed_species_list.txt`, Confirmed | Yes, I have this bird | Each bird’s page (At your station), and Birds → Identified by BirdNET for several at once: say it once and the bird is confirmed, with everything heard of it | Brought over. |
| `custom_threshold` | A score of their own | Settings → Detection → Which birds, and each bird’s page (At your station → Counts from a score of): count a bird from its own score. BirdNET-Pi stored one but never used it, so it isn’t set for you: bringing its history in lists them, to set by hand | Listed when its history comes, to set by hand: BirdNET-Pi saved a bird’s own score but never used it. |
| `VISIT_GAP_MINUTES` | A visit ends after … quiet minutes | Settings → Detection → Visits, returns and rarities: one meaning of a visit on Today, in the Journal, on each bird’s page and in Insights | Brought over. |
| `RARE_SPECIES_THRESHOLD`, Rare Species Threshold (days) | “Back” after … days away, and “rare here” | Settings → Detection → Visits, returns and rarities: one meaning of each for Today, alerts and Insights (BirdNET-Pi saved this but nothing read it) | Offered unchecked, and only when it was changed: BirdNET-Pi saved it but never used it. |
| `AUDIOFMT`, Extractions Audio Format | How recordings are saved | Settings → Recordings & photos: saved as Opus, FLAC or WAV. Any recording also downloads as WAV or MP3 (its ⋯ menu) | FLAC and WAV are brought over. Anything else becomes Opus, and any recording still downloads as MP3. |
| `EXTRACTION_LENGTH`, Extraction Length | Length of each recording | Settings → Recordings & photos: 3 to 15 seconds, and never a moment a voice was heard | Brought over. |
| `FULL_DISK`, Full Disk Behavior, Disk Management, Purge, Keep | When the disk is nearly full | Settings → Recordings & photos: stop keeping new recordings, or make room by thinning old ones; listening never stops | Brought over, except while BirdNET-Pi still runs on the same computer: there Wrennie stays out of the room BirdNET-Pi keeps free on the disk, so that nothing Wrennie keeps makes BirdNET-Pi delete recordings of its own. |
| `PURGE_THRESHOLD`, Purge Threshold (Disk Used %) | Always keep free | Settings → Recordings & photos → When the disk is nearly full: in GB free, checked every five minutes | Brought over with “Disk Management” above, as how much of the disk Wrennie always keeps free. |
| `MAX_FILES_SPECIES`, Number of files to keep for each species | A limit for each bird | Settings → Recordings & photos: each bird keeps its best recordings up to the limit; tidying also keeps the best few of each bird each month | Brought over. |
| `PROTECTED_RECORDINGS_PER_SPECIES`, Keep per species, Best recordings are never purged | Each bird’s best are always kept | Settings → Recordings & photos → Tidying old recordings | Nothing to bring: tidying always keeps the best few of each bird each month (Settings → Recordings & photos). |
| `IMAGE_PROVIDER`, Image Provider, Species Images | Photos of your birds | Settings → Recordings & photos → Photos of your birds | Photos are shown here whatever it was set to: “None” there doesn’t turn them off here (Settings → Recordings & photos does). |
| `FLICKR_API_KEY`, `FLICKR_FILTER_EMAIL`, Flickr API Key, Only search photos from this Flickr user, Flickr | *Left out* | Photos come from Wikipedia and Wikimedia Commons, which need no key and are freely licensed with credit. Turn them on in Settings → Recordings & photos. | Not brought over: photos here come from Wikipedia and Wikimedia Commons, which need no key. |
| `RAW_SPECTROGRAM`, Minimalist Spectrograms | *Left out* | Spectrograms are drawn in your browser from the recording itself, always clean, so there is nothing to switch. | Nothing to bring: spectrograms are drawn in the browser. |
| apprise.txt, Apprise, Apprise Notifications Configuration, Apprise Notifications | Where alerts go | Settings → Notifications → Where alerts go: Apprise services, webhooks, MQTT and Home Assistant, this device. An apprise.txt reads as Apprise reads it (comments, tags, several addresses, YAML); BirdNET-Pi’s own Apprise plugins don’t come along, and “Send a test” says which addresses Apprise didn’t recognize | Brought over. |
| `APPRISE_NOTIFICATION_TITLE`, `APPRISE_NOTIFICATION_BODY`, body.txt, Notification Title, Notification Body, $comname, $sciname, $confidence, $listenurl, $reason | Your own title and message | Settings → Notifications → What an alert says → Change the wording, for each place alerts go: a title and message of your own with a placeholder for every old variable ($comname is {bird}, $listenurl is {link}, $reason is {reason}…), other wording for several birds at once, and the alert drawn as a phone shows it, following as you type | Brought over. |
| `APPRISE_NOTIFY_EACH_DETECTION`, Notify each new detection | How much to tell: Every visit | Settings → Notifications → Tell me about → How much to tell each place alerts go: Every visit (a bird once a visit at most) | Brought over. |
| `APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY`, Notify each species first detection of the day | How much to tell: each bird’s first visit of the day | Settings → Notifications → Tell me about → How much to tell each place alerts go: News, and each bird’s first visit of the day | Brought over. |
| `APPRISE_NOTIFY_NEW_SPECIES`, Notify each new infrequent species detection | How much to tell: only what is news | Settings → Notifications → Tell me about → How much to tell each place alerts go: Only what is news (a bird new to this station, a bird back after a while, a bird that is rare here) | Brought over. |
| `APPRISE_NOTIFY_RARE`, Notify rare birds | Rare visitors are news | Settings → Notifications → Tell me about → A bird that is rare here (rarely heard at your station, or unusual for your area this week): it is news, so “Only what is news” tells of it | Brought over. |
| `APPRISE_VISIT_GROUPING`, Group rapid repeat detections into one notification per visit | One alert per visit | Always so in Wrennie: a bird is told about once a visit at most (a visit ends after the quiet minutes set in Settings → Detection), never every three seconds. A burst of birds goes as one message, unless a place asks for a message for each bird (Settings → Notifications → What an alert says → Change the wording) | Nothing to bring: an alert here is always about a visit, never about every three seconds of one. |
| `APPRISE_QUIET_HOURS_START`, `APPRISE_QUIET_HOURS_END`, Quiet hours | Quiet hours | Settings → Notifications → How often → Quiet hours, for each place alerts go: alerts are held until they end, then sent together (BirdNET-Pi dropped them). Hours that end when they start are none, as in BirdNET-Pi | Brought over. |
| `APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES`, Minimum time between notifications of the same species (sec) | The same bird again, at most every… | Settings → Notifications → How often, for each place alerts go: from every visit to once a day (half an hour unless you choose; BirdNET-Pi’s “no limit” comes over as every visit) | Brought over. |
| `APPRISE_ONLY_NOTIFY_SPECIES_NAMES`, Exclude these species (comma separated common names), Mute notifications, Unmute notifications | Never tell anyone about a bird | Settings → Notifications → Which birds, for several at once; or each bird’s page → At your station → Alerts: never | Brought over. |
| `APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2`, ONLY notify for these species (comma separated common names) | Birds you hear about | Settings → Notifications → Which birds: every bird except the ones you name, or only the birds on a list | Brought over. |
| `APPRISE_WEEKLY_REPORT`, Send weekly report | A weekly report, on Sundays | Settings → Notifications → How often → A weekly report, for each place alerts go: Sunday evening, for Monday to Sunday (BirdNET-Pi’s came on Monday at 1 AM). A place can have the report and no alerts about birds (How much to tell it: No birds) | Brought over. |
| `HEARTBEAT_URL`, heartbeat | Uptime monitor | Settings → Notifications → Where alerts go → Add somewhere → Uptime monitor: its address is called every few minutes (every minute, for BirdNET-Pi’s) while the station hears sound, so its silence raises the alarm | Brought over. |
| `BIRDWEATHER_ID`, BirdWeather Token, BirdWeather | BirdWeather | Settings → Notifications → Where alerts go → Add somewhere → BirdWeather (the token is kept as a secret) | Brought over. |
| `CADDY_PWD`, BirdNET-Pi Password, Admin password, Set an admin password | People, each with a password | Settings → People & sharing: accounts with roles, share links, tokens. Your own password is in Your account | Never brought over (it is a password): each person has an account of their own here. |
| `AUTOMATIC_UPDATE`, Automatic Update | Install updates automatically | Settings → Advanced → Updates: on unless you turn it off. A newer version is installed at night: checked first, with a backup made before, and undone by itself if it doesn’t start well | Brought over. |
| `SILENCE_UPDATE_INDICATOR`, Silence Update Indicator | Hearing about updates | Settings → Advanced → Updates: whether the station looks for a newer version each night. When one is out the Station page says so, quietly, and “Not now” puts that version aside | Nothing to bring: a newer version is only ever said quietly, on the Station page. |
| `LogLevel_BirdnetRecordingService`, `LogLevel_LiveAudioStreamService`, `LogLevel_SpectrogramViewerService`, Logging, Errors Only | Detailed logs | Station → Logs → Detailed logs: one switch for everything the station writes down, taking effect at once | Brought over. |
| `FREQSHIFT_TOOL`, `FREQSHIFT_HI`, `FREQSHIFT_LO`, `FREQSHIFT_PITCH`, Accessibility Settings, Shifting tool, Pitch shift | Lower the pitch | Your account → Listening aids, and the ⋯ menu on every recording: half an octave to two octaves lower, at the same speed. The station does it; no tool to choose | Nothing to bring: lowering the pitch is each person’s own choice here (Your account → Listening aids), and the station does it. |
| `ACTIVATE_FREQSHIFT_IN_LIVESTREAM`, Freq shift, `FREQSHIFT_RECONNECT_DELAY` | Lower the pitch of live sound | Live → Sound → Lower the pitch: the same listening aid as for recordings, kept with your account. The station lowers what you hear, so it works in any browser and over plain HTTP, while the tape goes on showing the sound as it is; a change takes a moment, with nothing to reconnect | Nothing to bring: lowering the pitch is each person’s own choice here (Your account → Listening aids), and the station does it. |
| `BIRDNET_USER`, `RECS_DIR`, `PROCESSED`, `EXTRACTED`, `IDFILE`, `LAST_RUN`, `THIS_RUN`, BirdDB.txt, IdentifiedSoFar.txt | *Left out* | Where files live is set by the installer, not by hand, and the text log is replaced by the database and its CSV exports (Insights → Research → Explore the data). | Nothing to bring: it says where BirdNET-Pi kept its own files. |
| `PRIVACY_MODE`, `NOTIFY_RUN_CHANNEL_ID`, `PUSHED_APP_KEY`, `PUSHED_APP_SECRET`, `BIRDNETLOG_URL`, `WEBTERMINAL_URL`, `DO_EXTRACTIONS`, `DO_RECORDING`, `VENV`, `DB_PWD`, `DB_ROOT_PWD`, `EXTRACTIONS_URL`, `EXTRACTIONLOG_URL`, `SYSTEMD_MOUNT`, `TIMESTAMP_FORMAT`, `ANALYZED` | *Left out* | BirdNET-Pi itself stopped using these long ago (an older station's birdnet.conf still has them), so there is nothing to bring. | Nothing to bring: BirdNET-Pi itself stopped using it (older stations still have it). |

## Pages

The pages of BirdNET-Pi's menu.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Today, Overview, `LAST HEARD`, Detections today, Species today, Visits today | Today | The first page: the day’s headline, the latest bird beside live activity, the day so far with a chart of the day from midnight to midnight, and every bird heard today |
| Live, Spectrogram, `NOW HEARING`, Recent detections, Press play to start live spectrogram | Live | The microphone as it listens, with each bird named on the sound it made |
| Full screen, Kiosk, Kiosk mode, Scroll To Top | Display mode, and full screen | A wall display for a television or a tablet, or a screensaver for a spare screen: Live → Display mode, or a share link copied “for a wall display”, which opens it with no signing in. The bird last heard stands large over its photo, with the day’s other birds in a band along the foot; it takes turns with today’s birds and their pictures, a bird comes to the front the moment it is heard, and the screen is kept awake. Live’s picture has a Full screen button too |
| Timeline, Day replay, Todays Detections, Today's Detections, Daily Charts, peak hour, hours quiet | Journal | Each day hour by hour: every bird’s visits on a time line, with sunrise, sunset and the weather; above it the days of its week and the day’s figures (its busiest hour among them), and “Play the day” to hear each of its birds in turn |
| Birds, Species, Total Species, Search Species, Details & history | Birds | Every bird heard here, with search, sorting and filters |
| Bird, Past year, Activity by hour, Wikipedia → | A bird’s page | Birds → any bird: its photo and a few words about it, its best recording, its day and its year, and links to field guides; its recordings, its patterns and your notes are parts of the page, each with an address of its own |
| Best Recordings, Species Stats, Best recording, Max Confidence:, Occurrences:, Show Best Recordings for Other Species | Best recording | Each bird’s page plays its best recording from its top and lists its best ones; Recordings has every one, with “Clearest first” |
| Recordings, Recordings Library, Browse by Species, Browse by Date, All recordings →, Load 40 more... | Recordings | Every recording: all of them by time, by bird or by day, with filters, pinning and downloads. From the Journal, a bird’s page, Station, or search |
| Single recording page, Open in new tab, Play/Spectrogram, [Listen here] | A page for each detection | From any recording: in Recordings open its line and choose Open the detection (its ⋯ menu and the player at the foot of the window lead there too). The page says what was heard, how surely, and what you can do. Alert links land there |
| Insights, Dashboard, In plain English | Insights | Insights opens on This week: up to four things worth knowing, in plain words. Seasons, Daily song, Year & records and Reports are tabs beside it, and Research holds the charts, tables and downloads |
| Charts, Analytics, Analytics Dashboard, Top 10 Species, Detections by Time of Day, Detection Trends, New Species Detected, Species Detection Trends, Filter Data | Explore the data | Insights → Research → Explore the data: ask your own question, chart it, and take the numbers as CSV |
| Behavior, Daily Behavior Patterns, Hourly Activity Distribution, Dawn Chorus Order, Nocturnal Activity, Activity Windows | Daily song | Insights → Daily song: who sings first, the best time to listen, and a year of song hour by hour. Night calls are in Insights → Research |
| Migration, New Arrivals, Gone Quiet, Year-over-Year Arrival Comparison, Seasonal Presence, Expected Today | Seasons | Insights → Seasons: who is arriving, who has gone quiet, which birds to listen for next, and the year bird by bird. Every arrival date, beside last year’s, is in Insights → Research → Arrival dates |
| Weather Impacts, Weather Correlations, Temperature vs Detections, Detections by Temperature, Detections by Weather Condition, Detections by Wind Speed & Direction | Weather | Insights → Research → Weather: how rain, wind and warmth change the song, compared fairly against the same hours of similar days |
| Health, Confidence & System Health, Phantom Suspects | Station accuracy | Insights → Research → Station accuracy: listening time, how often identifications hold up, and which birds are often wrong |
| Trends & Forecasting, Long-term Trends & Diversity, Shannon Diversity Index, Diversity vs. Detection Volume, Species Diversity Over Time | How many species, month by month | Insights → Year & records → How many species: species per day, month by month, beside the year before |
| Reports, Weekly Report, Weekly, Monthly, Yearly, Daily Average, First Time Seen, Periodic Report | Reports | Insights → Reports: a week (Monday to Sunday), a month or a year, set against the one before, or against the same stretch of it while the period is under way. Birds are ranked by the days they were heard on; what is new to the yard, back after time away, heard every day and not heard this time are each listed; totals are per day the station listened. The weekly alert is this report in a few lines, with a link to it |
| Year in Birds, Save as image | Your year in birds, as a picture | Insights → Year & records → Share as a picture |
| Review, Recommended, Review up to 5, Yes, I hear this bird, Not this bird, I can’t tell, Undo last decision, Compare reference clips, Do you hear this bird? | Review | Review → To check: short rounds of up to five, one question at a time. Listen, compare with a confirmed recording and with the bird it may be mixed up with, and answer Yes, I hear it; No, another bird; No bird at all; or Can’t tell; Undo takes the last answer back |

## Features

Things those pages could do.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Dog, Siren, Fireworks, Engine, Non-bird sounds | Other sounds | Settings → Detection → Voices and other sounds → Note other sounds (on unless you turn it off): they show in the Journal apart from the birds, never counted as birds; press a bar there to hear the clearest few recorded in that hour (kept for 30 days) |
| `disk_check_exclude.txt`, Purge Excluded Only, This file is excluded from being purged., Lock recording | Pin a recording | Recordings (open a recording’s line, or check several), a detection’s page and each bird’s page → Pin: a pinned recording is never tidied away |
| Pin as best recording, Pinned, Unpin, `crowned_clip` | Pin the best recording | Each bird’s page → Its best recordings → Pin: a pinned recording leads the list |
| [Click here for disk usage summary], disk usage summary, BirdSongs stored on your drive, Files on Disk | Room each bird takes | Recordings → By bird: how many recordings each bird has and the room they take (Order → Most room taken first); each bird’s page → At your station → Delete its recordings… says what the station has of it |
| `blacklisted_images.txt`, Blacklist this image | Change the photo | The round “Change the photo” button beside Share on each bird’s page: another photo, or none |
| `RARE HERE THIS WEEK`, Unusual for your area at this time of year, rare for your area this week, `UNCOMMON VISITOR` | Unusual for your area this week | Each bird’s page shows how likely the bird is here, week by week (At your station → Likely here now). In alerts, a bird that is out of season here this week is news, and a place alerts go can ask to hear of a new bird waiting for your yes too, to listen to and confirm (Settings → Notifications → Tell me about) |
| Notify me:, `notify_mode`, Station default, Every visit, First time each day, Only when rare | Alerts about one bird | Each bird’s page → At your station → Alerts: like other birds (BirdNET-Pi’s station default), only when it’s news (its “Only when rare”), first of each day, every visit, only the first time ever, or never. As in BirdNET-Pi, a bird’s own choice decides for it, whatever each place hears about |
| First ever only | Alerts about one bird: only the first time ever | Each bird’s page → At your station → Alerts |
| $image, Notification image | The bird’s photo in alerts | Settings → Notifications → What an alert says → Send the bird’s photo along (phone and chat apps through Apprise, and browsers); {photo} puts its address in a message |
| Send Test Notification | Send a test | Settings → Notifications → Where alerts go: “Send a test” beside each place |
| Today's Story | What’s new today | The bell at the top of every page: the day’s stories, a line each (a bird new here, back after time away, a rare visitor), each opening its bird. Today’s headline says the biggest of them, with each bird on a pill under it |
| Rare visitor, Breaking routine, A busy day, Quieter than usual | More of the day’s stories | The bell at the top of every page: besides a new bird and a bird back after time away, a rare visitor, a bird BirdNET’s map doesn’t expect near you this week, a regular that has gone quiet, and a day far busier or quieter than usual for the time of day. Each is said only when it is clearly so, four at most; a quiet day is never claimed unless the station is known to have been listening |
| Today's species, Grid, Heatmap, Today's Activity Heatmap, birdnet-species-view | Heard today, hour by hour | Today → Heard today: a line for each bird with a small chart of its day, midnight to midnight; the Heatmap view is a table of every bird by the hours of the day, the count in every square |
| Live Audio, Listening for bird sounds in real time, livestream.service | Listen | “Listen live” in the bar along the top, on any page (or Live → Listen): it keeps playing while you look at other pages |
| Gain: | Listening volume | Live → Sound: up to one and a half times as loud, with Birdsong focus to soften rumble |
| Compression: | Even out loud and quiet | Live → Sound → Even out loud and quiet: brings a faint, far-off song up and holds a loud bird at the feeder down, in what you hear |
| Filter species..., Journal keys | Find a bird in a day | Journal: “Find a bird in this day” narrows the timeline to the birds you type, and stays as you change day; ← and → (or a sideways swipe on a phone) turn to the day before and the day after; a picked visit plays at once and comes up in a bar under the chart, which opens to each of its detections, with its time, how sure BirdNET was, Listen and a link to its own page |
| Time Period, Sort By, Export CSV, Apply Filters, Highest Confidence, Avg. Confidence | Birds over a period, and as a spreadsheet | Birds → Heard: any time, or the last 24 hours, 7, 30 or 90 days or 12 months, with each bird’s detections and days in that stretch; Sort adds Clearest (a bird’s best score, which says more than an average over faint and clear calls alike); Export saves the birds shown, in the order shown, as a spreadsheet (CSV) |
| Favorite, Favorited | Add to favorites | Each bird’s page: the star at its top. Birds → Favorites lists them |
| Notes, Add note | Notes | Each bird’s page → Notes |
| Recent visits | Recent visits | Each bird’s page → Recent visits: its latest, and all of the last week’s under Recordings, each playable |
| Info, Download, Gain (dB):, HighPass (Hz):, LowPass (Hz): | The recording’s ⋯ menu | The ⋯ menu on a recording’s picture (in Recordings, open the recording’s line to see it; a detection’s page has it showing): half speed, volume boost, leaving out rumble or hiss, details, and downloads as saved, WAV or MP3. Click the picture to play from there |
| Change Detection, Reassign selected recording, Reassign…, Reassign visit | It’s a different bird | Recordings (open a recording’s line → It’s a different bird…) and a detection’s page (No, another bird → Choose the bird…): BirdNET’s answer is kept alongside yours, and it can be undone |
| Delete Detection, Delete | Delete, with 30 days to change your mind | Recordings (open a recording’s line → Delete…, or check several) and a detection’s page (Delete…, last on the page): the detection with its recording, or only the recording. Deleted things wait in Recordings → Recently deleted for 30 days, and can be put back |
| Average Recorded Temperature per Species | How warm it was when each bird was heard | Insights → Research → Weather: for each bird, the middle half of the hours it was heard in and the middle one, beside the station’s whole year, so it reads as when the bird was here rather than what it likes. An hour counts once however much the bird sang |
| Anomaly Days, Detection Bursts, Quiet Days, Confidence Trend | Busy and quiet days, and how clearly birds come through | Insights → Research → Busy and quiet days: the days that stood out against what was usual around each, counting only days the station listened through (an outage is never a quiet day). Insights → Research → Station accuracy → How clearly birds come through: each bird’s best score of the day, week by week |
| Historical Peak Weeks, `PEAK NOW` | Peak weeks | Each bird’s page → Patterns → When in the year: the four weeks of the year it is heard most, and whether this is one of them. Named only once the station has listened through most of a year, so “now” isn’t always the peak |
| Personal Records & Milestones, Lifetime Species, Longest Streak, Rare Species, Rarest Detections, Single Day Record | Year & records | Insights → Year & records: the yard list, streaks and this year’s firsts |
| Bird of the year, Rarest find, Dawn chorus champion, Night owl, Month by month | The year in birds | Insights → Year & records: the year’s numbers, month by month, and the birds that stood out, chosen by days and mornings rather than by who was loudest. The bird of the year was heard on the most days, the dawn chorus champion was first on the most mornings, the night owl on the most nights; the rarest find says whether anyone confirmed it. Share as a picture has them too |
| Print Report | Print | Insights → Reports and Year & records have a Print button, and every Insights page prints on white without the app around it (the browser’s own Print) |
| Yard Score, Yard Health Score, Habitat Insights & Recommendations | *Left out* | One score blended unrelated measures, and the planting advice went beyond what a microphone can know. Insights opens on up to four things worth knowing this week instead, in plain words. |
| Later, Skip for now, Skipped, Postponed | Can’t tell | Review → Can’t tell changes nothing, and the bird isn’t asked about again. Review → Your answers lists it, to change or take back |
| All items, Dates & options, Apply dates | *Left out* | Wrennie’s Review asks about a bird, not about each detection: one that waits for your yes, or one new to your list, with its clearest recordings. A single detection can still be answered on its own page, from the Journal or Recordings. |
| History, Confirmed species by date, Reopen question | Your answers | Review → Your answers: every answer with its recording, when it was given and by whom. Change it, or take it back and the question is open again. Choose a day to see which birds a person confirmed on it |
| Quality checks, Include optional quality checks in short sessions, birdnet-guided-samples | Spot checks | Settings → Detection → Spot checks: each night a few of the day’s counted detections are picked at random. They come after the questions in Review, and from twenty answers Insights → Research → Station accuracy says how often the station is right, with the range that share likely lies in |
| Review queue, Advanced whole-visit tools, Refresh queue, Still active | Answer for a whole visit | Review: when a bird’s visit has more detections nobody has decided, one answer can cover them all. It never writes over an answer already given, counts as one check however many detections it settles, and is taken back as one |
| Hide selected recording, Hide from statistics | Not a wild bird | Review, and each detection’s page → Not a wild bird (a recording, a pet bird or the TV): it leaves every count without a mark against the bird or against BirdNET. A dog, a gate or the wind has a button of its own, No bird at all. Your answers lists these too, to change or take back |
| Search…, Command palette, Jump to a page or search a species… | Search everything | Ctrl/⌘K, or the Search button: birds, days, pages, settings, and what BirdNET-Pi called things |
| Live Activity | Live activity | Today → Live activity: the day’s latest visits beside the latest bird, a line each, the one still under way marked “now”. Live → Just heard has the latest detections one by one, each with its recording |
| Finish setting up your station, Set your station location, First bird detected | What is left to set up | Today shows whoever runs the station what is left: where it is, downloading BirdNET and a first bird, then the extras (photos, a weather record, alerts, letting others in), each a link to its place. It folds to one line once the station has all it needs, and can then be put away |
| eBird Export, eBird Checklist Export, Export as CSV for eBird, Export Checklist | eBird checklist | Insights → Research → Explore the data → eBird checklists…: the birds you confirmed in Review, for the dates you chose |
| Location Name, State Code, Country Code, Protocol, Observers, Distance Traveled (miles), Export preview | The eBird checklist’s details | Insights → Research → Explore the data → eBird checklists…: the dates, the location’s name (give it the name of one of your eBird locations), state and country codes, stationary or incidental, how many people were listening and your comments, with a look at the file’s first lines before it is downloaded. What you type is remembered on this device. Distance isn’t asked: a station doesn’t travel |
| View species stats, Detections Over 30d | A bird’s history | Each bird’s page: its year as a calendar; Insights → Explore the data charts any period |
| Photo attribution, Image link:, Author link:, License URL: | Photo credit | On the photo at the top of each bird’s page: who took it and its license |
| Phone install, manifest.webmanifest | Wrennie as an app | Use your browser’s Install or Add to Home Screen; it opens without a connection and can alert this device (Your account → This device) |

## Tools

The Tools menu and what ran behind it.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Species List Tester, Preview Species List | This week’s birds | Settings → Detection → Which birds count: under the two choices, the birds that are likely and possible here this week, following the values you try before you save. Each bird’s page shows how likely it is here, week by week |
| Tools, System Health, System & Settings, Data & Files, Species Control | Station | How the station is doing, said in one line; then the microphone, BirdNET, storage, the computer and updates, each a press from its details; and Settings, a line for each page saying what is set there |
| Basic Settings, Advanced Settings, Update Settings, birdnet.conf, Tools > Settings | Settings | Station → Settings: saved changes apply within seconds, with no restart |
| Station Doctor, Doctor, Quick fixes | Check-up | Station → Check-up: everything the station depends on, in plain words, what needs seeing to first, and a button wherever one press puts it right |
| Restart recording, Restart analysis, Restart livestream, Restart core services, Stop Core Services, `restart_services.sh`, `stop_core_services.sh` | Pause or restart listening | Station: pause listening for an hour, until tomorrow or until you start it again, and restart every microphone and stream. Wrennie is one service, so there is nothing else to restart but Wrennie itself (Station → Restart or shut down) |
| Sync weather now | Fetch the weather now | Station → Check-up: when the weather or your own sensors couldn’t be read, a button tries again at once |
| Support bundle | Diagnostics file | Station → Check-up → Download a diagnostics file: the check-up, versions, settings and latest logs, with no detections, passwords or tokens and nothing that says where the station is |
| System Info, phpSysInfo | The computer | Station → The computer: what it is, how busy its processor is, memory, temperature, power, how long it has been up, and its addresses |
| Reboot, Shutdown, System Controls, Maintenance actions | Restart or shut down | Station → Restart or shut down: restart Wrennie, restart the computer or shut it down, each after asking. For a station set up by Wrennie’s installer |
| Update, `update_birdnet.sh`, Version, Branch, Build | Software | Station → Updates: the version, and for whoever runs the station Update to the newest (with a backup first and an automatic undo) |
| Check for updates, Release notes, Copy version info, Show version info | Updates and version details | Station → Updates: what’s installed, whether a newer version is out and what’s new in it, Check for updates and Update. Station → The computer → Copy version info |
| Backup data, `backup_data.sh` | Backups | Settings → Backups: nightly and weekly backups of what the station has heard and how it is set up, checked, with Back up now and a download. “Everything, with recordings” downloads a full backup: the recordings too, in one ordinary .tar made as it downloads, so it takes no room on the station |
| Restore data | Restore | Settings → Backups: restore one of the station’s own backups, or “Restore from a file”: a backup downloaded earlier, or a full backup with recordings, from this station or another. It is checked as it arrives (every file against its checksum) and takes the station’s place when Wrennie next starts; what it replaces is kept as a backup of its own |
| Clear ALL data, `clear_all_data.sh` | Start over | Settings → Backups → Start over: removes every detection and recording once you type the words, offering a backup (or a full backup, with recordings) first, and gives the room back at once. Settings, people, alerts, photos, weather and notes stay |
| Log, View Log, BirdNET-Pi Log, BirdNET Log, `birdnet_log.service` | Detection log, and Logs | Live → Detection log: every detection the station kept, newest first, with its score and whether it counted (and why not, when it didn’t). What the station itself wrote down is in Station → Logs, with warnings and errors on their own, a search, and a download |
| Services, Recording Service, BirdNET Analysis, Chart Viewer, Spectrogram Viewer, Tools > Services, `birdnet_recording.service`, `birdnet_analysis.service` | *Left out* | Wrennie is one service, so there is no list to start and stop: each part shows its own state on the Station page, and a failed part restarts itself. |
| Ram drive (!experimental!) | *Left out* | Sound is analyzed in memory and only the recordings worth keeping are written, so there is no RAM drive to turn on. |
| File Manager, Tiny File Manager, BirdNET-Pi Files | *Left out* | It gave anyone who got in full control of the Pi’s files. Recordings, exports and backups are downloads instead, and what once needed a file edited is now a setting. |
| Database Maintenance, Adminer | *Left out* | Editing the database by hand could silently break counts. Corrections are made in Review and on each bird’s page, and the data comes out as CSV (Insights → Research → Explore the data). |
| Web Terminal, GoTTY, BirdNET-Pi Terminal, `web_terminal.service` | *Left out* | A shell in the browser gave whoever reached it the whole Pi. Use SSH for that; everyday tasks have their own places in Wrennie. |
| Streamlit Statistics, Streamlit, `birdnet_stats.service` | *Left out* | Insights → Research → Explore the data answers the same questions without a second program running. |
| `By_Date`, Charts folder, Processed folder, Raw file browsers, `chart_viewer.service` | *Left out* | Folders of files are replaced by pages: recordings play in the Journal and on each bird’s page, and charts are drawn when you look. |
| Species Management, Probability, Last Seen, Delete species data | Which birds, and what the station holds of each | Each bird’s page → At your station: whether it counts, how likely it is here week by week, its alerts, its own score, Never count this bird, and deleting its recordings or everything heard of it. Settings → Detection → Which birds for all of them at once |
| API v1, /api/v1 | *Left out* | It answered anyone on the network without signing in. The API is /api/v2, with a token for each program (Settings → People & sharing → Tokens). |
