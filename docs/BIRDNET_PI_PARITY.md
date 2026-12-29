# Coming from BirdNET-Pi

Where everything you knew in BirdNET-Pi is in Wrennie. In the app, press Ctrl/⌘K and type the old
name (“Apprise”, “Species Stats”, `SF_THRESH`) to be taken there.

This page is written from `web/src/lib/data/birdnetpi.json` by `engine/scripts/parity_doc.py`;
the app's search reads the same file.

**156 things:** 138 in Wrennie now, 0 on the way, 18 left out on purpose (each with what to use instead).

## Moving over

Your birds are still identified by BirdNET. BirdNET is the model; BirdNET-Pi and Wrennie are two apps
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
| Time and Date, retrieve time automatically, `NTP` | Is the clock right? | Station → Check-up shows whether the computer sets its clock automatically, and can set it from your device if it doesn’t. The time zone is in Settings → Station |  |
| `WEATHER_ENABLED`, Enable weather syncing, Location & Weather | Keep a record of the weather here | Settings → Station → Weather | Weather is on in Wrennie even if it was off there. You can turn it off in Settings → Station. |
| `HA_URL`, `HA_TOKEN`, `HA_TEMP_ENTITY`, `HA_WEATHER_ENTITY`, Home Assistant URL, Local weather (optional), Temperature entity, Weather entity | Your own sensors (Home Assistant) | Settings → Station → Weather → Your own sensors: use a thermometer and weather sensor from Home Assistant instead of Open-Meteo’s estimate | Brought over. `HA_TOKEN`: Not brought over because it’s a password. Paste it again in Settings → Station. |
| `custom_info.html`, Front-page info box | A note on the Today page | Settings → Station → A note on the Today page: a short message for anyone who opens the app, with bold, italic, lists and links. HTML isn’t supported | Brought over as text and links, without HTML. |
| `CUSTOM_IMAGE`, `CUSTOM_IMAGE_TITLE`, Custom Image, Custom Image Absolute Path, Custom Image Label | A picture on the Today page | Settings → Station → A picture on the Today page: a photo from your device, or a picture from a camera, updated every minute. You can add a caption | `CUSTOM_IMAGE`: A camera’s address is brought over for the picture on Today, but its password isn’t. Type it again in Settings → Station. A photo file isn’t brought over, so choose it again there. `CUSTOM_IMAGE_TITLE`: Brought over as the caption for the camera’s picture. |
| `BIRDNETPI_URL`, BirdNET-Pi URL, Custom URL | Its web address | Settings → Station → Its web address: used for share links, and for links to recordings in alerts | Not brought over because it’s BirdNET-Pi’s own address. Enter Wrennie’s in Settings → Station. |
| `SIDEBAR_SITE_NAME`, Show the Site Name under the logo in the sidebar | *Left out* | Wrennie always shows the station’s name at the top of every page. You can change it in Settings → Station. | Nothing to bring over. The station’s name is always shown. |
| Display & Units | Appearance & units | Settings → Appearance & units for everyone; Your account for yourself |  |
| `COLOR_SCHEME`, Color scheme, Dark Mode, Light Mode, birdnet-theme | Theme | Settings → Appearance & units sets the theme for everyone. To change it only for yourself, use the account menu at the top of any page | Brought over. |
| `TEMPERATURE_UNIT`, Fahrenheit (°F), Celsius (°C) | Temperature unit | Settings → Appearance & units; Your account for yourself | Brought over. |
| `WIND_SPEED_UNIT`, Wind speed, Miles per hour (mph), Kilometers per hour (km/h) | Wind unit | Settings → Appearance & units; Your account for yourself | Brought over. |
| `TIME_FORMAT`, Time format, 12-hour (4:37 PM), 24-hour (16:37) | Clock: 12 or 24 hours | Settings → Appearance & units; Your account for yourself | Brought over. |
| `NUMBER_FORMAT`, Number format | How numbers are written | Settings → Appearance & units; Your account for yourself | Brought over. |
| `DATABASE_LANG`, Database Language, Language & Species Info | Bird names language | Settings → Detection → Bird names. You can change this at any time, and earlier detections are updated too | Brought over. |
| `INFO_SITE`, Site to pull additional species info from, Additional Info, allaboutbirds.org, ebird.org, Field guide → | Field-guide links | Settings → Appearance & units → Field guides: each bird’s page can link to All About Birds (for stations in the Americas), Wikipedia and xeno-canto. There are no links to eBird’s pages yet | Not brought over. Every bird’s page links to All About Birds, Wikipedia and xeno-canto. There are no links to eBird’s pages yet. |
| `REC_CARD`, Audio Card, Audio Settings | Microphones and streams | Settings → Listening (with a three-second listening test) | Brought over. |
| `RTSP_STREAM`, RTSP Stream | Add a stream | Settings → Listening → Microphones and streams: add as many rtsp, http or https streams as you like | Brought over without its password. Type it again in Settings → Listening. |
| `CHANNELS`, Audio Channels | Which side a microphone listens to | Settings → Listening: for each microphone or stream, use both sides mixed together, or only the left or right | Nothing to bring over. Wrennie mixes both sides of a stereo microphone into one channel (a “hw:” card comes over as “plughw:”). You can choose one side in Settings → Listening. |
| `RTSP_STREAM_TO_LIVESTREAM`, Select a stream... | Which microphone you hear | Live → Sound → Microphone: if the station has more than one, each person can choose which one they hear | Nothing to bring over. Everyone can choose which microphone they hear on the Live page. |
| `RECORDING_LENGTH`, Recording Length | *Left out* | Wrennie listens continuously instead of recording files of a set length, so there’s nothing to set. | Nothing to bring over. Wrennie listens continuously. |
| `ICE_PWD`, Icecast, icecast2.service | The microphone in other apps | Live → Play in other apps: get an address that VLC, a network speaker or Home Assistant can play. Wrennie doesn’t use Icecast, so there’s no password to set. Making a new address turns off the old one | Never brought over because it’s a password. Wrennie doesn’t use Icecast. To get an address for other apps, go to Live → Play in other apps. |
| `MODEL`, Select a Model, Detection Model, `BirdNET_GLOBAL_6K_V2.4_Model_FP16`, `BirdNET_6K_GLOBAL_MODEL` | Model | Settings → Advanced → Model: Wrennie uses BirdNET+ V3.0, the newer version of the same model. It knows more birds, and a few have newer scientific names. The older models aren’t available | Not brought over. Wrennie also uses BirdNET, in a newer version (BirdNET+ V3.0). If it uses a different name for a bird, that bird’s history comes over under the new name. |
| `CONFIDENCE`, Minimum Confidence, BirdNET-Lite Settings | Minimum score to count a bird | Settings → Detection | Not brought over. The newer BirdNET model (V3.0) gives higher scores than the older one, so the old number would count far too many birds. Wrennie starts at 0.70, and you can change it in Settings → Detection. |
| `SENSITIVITY`, Sigmoid Sensitivity | Sensitivity | Settings → Advanced → Model | Not brought over, because it only applies to the older model’s scores. Wrennie uses its own sensitivity. |
| `OVERLAP` | Check for birds every… | Settings → Advanced → Listening windows: how often the station checks for birds | Brought over. |
| `PRIVACY_THRESHOLD`, Privacy Threshold, Human-voice filtering | Leave out recordings with voices | Settings → Detection → Voices and other sounds. The exact level is in Settings → Advanced | Like BirdNET-Pi, Wrennie leaves out recordings with voices. If you made this stricter, it will be stricter here too. |
| `DATA_MODEL_VERSION`, Species range model V2.4 - V2 | *Left out* | Wrennie uses BirdNET’s newest location model (Geomodel V4.1), so there’s no version to choose. You can change how it’s used in Settings → Detection → Which birds count. | Brought over. |
| `SF_THRESH`, Species Occurrence Frequency Threshold | Which birds count | Settings → Detection → Which birds count: uses how often people near you report each bird that week, from 0 to 100. New birds count automatically from 50, wait for your approval from 10 to 49, and are set aside under 10. You can change both numbers. BirdNET-Pi’s value isn’t brought over because the newer model uses a different scale | Brought over. |
| `include_species_list.txt`, Custom Species List, Included Species List | Listen only for | Settings → Detection → Which birds: if you add any birds to this list, every other bird is ignored | Brought over. |
| `exclude_species_list.txt`, Excluded Species List, Excluded | Never listen for | Settings → Detection → Which birds → Never listen for: the bird isn’t detected or recorded at all. To keep its recordings and only leave it out of your counts, use “Never count this bird” on its page | Brought over. |
| `whitelist_species_list.txt`, Whitelist Species List, Whitelisted Species List, Whitelisted | Always allow | Settings → Detection → Which birds: these birds always count, even when they’re unlikely here | Brought over. |
| `confirmed_species_list.txt`, Confirmed | Yes, I have this bird | Each bird’s page, under At your station. To confirm several at once, use Birds → Identified by BirdNET | Brought over. |
| `custom_threshold` | Birds with their own score | Settings → Detection → Which birds, or each bird’s page: give a bird its own minimum score. BirdNET-Pi saved these but never used them, so they aren’t set for you. They’re listed when you bring over its history | Not set for you, because BirdNET-Pi saved each bird’s score but never used it. They’re listed when its history comes over, so you can set them yourself. |
| `VISIT_GAP_MINUTES` | A visit ends after … quiet minutes | Settings → Detection → Visits, returns and rarities: used on Today, in the Journal, on each bird’s page and in Insights | Brought over. |
| `RARE_SPECIES_THRESHOLD`, Rare Species Threshold (days) | “Back” after … days away, and “rare here” | Settings → Detection → Visits, returns and rarities: used on Today, in alerts and in Insights. BirdNET-Pi saved this but never used it | Offered only if you changed it, and not selected for you, because BirdNET-Pi saved it but never used it. |
| `AUDIOFMT`, Extractions Audio Format | How recordings are saved | Settings → Recordings & photos: saved as Opus, FLAC or WAV. You can download any recording as WAV or MP3 from its ⋯ menu | FLAC and WAV are brought over. Anything else becomes Opus. You can still download any recording as MP3. |
| `EXTRACTION_LENGTH`, Extraction Length | Length of each recording | Settings → Recordings & photos: 3 to 15 seconds. Moments when a voice was heard are never included | Brought over. |
| `FULL_DISK`, Full Disk Behavior, Disk Management, Purge, Keep | When the disk is nearly full | Settings → Recordings & photos: stop saving new recordings, or remove old ones to make space. The station keeps listening either way | Brought over, unless BirdNET-Pi is still running on the same computer. In that case, Wrennie leaves BirdNET-Pi’s free space alone, so BirdNET-Pi doesn’t have to delete its own recordings. |
| `PURGE_THRESHOLD`, Purge Threshold (Disk Used %) | Always keep free | Settings → Recordings & photos → When the disk is nearly full: set in GB and checked every five minutes | Brought over with “Disk Management” above, as the amount of space Wrennie always keeps free. |
| `MAX_FILES_SPECIES`, Number of files to keep for each species | A limit for each bird | Settings → Recordings & photos: keeps each bird’s best recordings, up to the limit you set | Brought over. |
| `PROTECTED_RECORDINGS_PER_SPECIES`, Keep per species, Best recordings are never purged | Each bird’s best are always kept | Settings → Recordings & photos → Tidying old recordings | Nothing to bring over. Wrennie always keeps the best few recordings of each bird for each month (Settings → Recordings & photos). |
| `IMAGE_PROVIDER`, Image Provider, Species Images | Photos of your birds | Settings → Recordings & photos → Photos of your birds | Photos are on in Wrennie even if this was set to “None”. You can turn them off in Settings → Recordings & photos. |
| `FLICKR_API_KEY`, `FLICKR_FILTER_EMAIL`, Flickr API Key, Only search photos from this Flickr user, Flickr | *Left out* | Photos come from Wikipedia and Wikimedia Commons, so you don’t need a key. You can turn them on in Settings → Recordings & photos. | Not brought over. Wrennie’s photos come from Wikipedia and Wikimedia Commons, so it doesn’t need a key. |
| `RAW_SPECTROGRAM`, Minimalist Spectrograms | *Left out* | Spectrograms are drawn in your browser and are always clean, so there’s nothing to turn on or off. | Nothing to bring over. Spectrograms are drawn in your browser. |
| apprise.txt, Apprise, Apprise Notifications Configuration, Apprise Notifications | Where alerts go | Settings → Notifications → Where alerts go: set up your phone, email or computer in a few steps. “Something else” has Apprise services, webhooks, MQTT and Home Assistant. Your apprise.txt works here, but BirdNET-Pi’s own Apprise plugins don’t come over | Brought over. |
| `APPRISE_NOTIFICATION_TITLE`, `APPRISE_NOTIFICATION_BODY`, body.txt, Notification Title, Notification Body, $comname, $sciname, $confidence, $listenurl, $reason | Your own title and message | Settings → Notifications → What an alert says → Change the wording: write your own title and message for each place alerts go, and see a preview as you type. Every old variable has a match, like {bird} for $comname, {link} for $listenurl and {reason} for $reason | Brought over. |
| `APPRISE_NOTIFY_EACH_DETECTION`, Notify each new detection | How much to tell: Every visit | Settings → Notifications → What you’ll hear about: choose “Every visit” to get one alert each time a bird visits | Brought over. |
| `APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY`, Notify each species first detection of the day | How much to tell: each bird’s first visit of the day | Settings → Notifications → What you’ll hear about: choose “News, and each bird’s first visit of the day” | Brought over. |
| `APPRISE_NOTIFY_NEW_SPECIES`, Notify each new infrequent species detection | How much to tell: only what is news | Settings → Notifications → What you’ll hear about: choose “Only what is news” for birds that are new here, back after a while or rare here | Brought over. |
| `APPRISE_NOTIFY_RARE`, Notify rare birds | Alerts for rare visitors | Settings → Notifications → What you’ll hear about: birds that are rarely heard at your station or unusual for your area this week are always included as news | Brought over. |
| `APPRISE_VISIT_GROUPING`, Group rapid repeat detections into one notification per visit | One alert per visit | Wrennie always sends one alert per visit at most. Several birds at once come in one message, unless you choose a message for each bird (Settings → Notifications → What an alert says → Change the wording) | Nothing to bring over. Wrennie always sends one alert per visit instead of one for every detection. |
| `APPRISE_QUIET_HOURS_START`, `APPRISE_QUIET_HOURS_END`, Quiet hours | Quiet hours | Settings → Notifications → How often → Quiet hours: alerts are held and sent together when quiet hours end. BirdNET-Pi didn’t send them at all | Brought over. |
| `APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES`, Minimum time between notifications of the same species (sec) | Time between alerts about the same bird | Settings → Notifications → How often: choose anything from every visit to once a day. The default is half an hour | Brought over. |
| `APPRISE_ONLY_NOTIFY_SPECIES_NAMES`, Exclude these species (comma separated common names), Mute notifications, Unmute notifications | Never send alerts about a bird | Settings → Notifications → Which birds, or each bird’s page → At your station → Alerts: never | Brought over. |
| `APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2`, ONLY notify for these species (comma separated common names) | Birds you get alerts for | Settings → Notifications → Which birds: get alerts for every bird except the ones you choose, or only for the birds on a list | Brought over. |
| `APPRISE_WEEKLY_REPORT`, Send weekly report | A weekly report, on Sundays | Settings → Notifications → How often → A weekly report: sent on Sunday evening for Monday to Sunday. To get only the report, choose “No birds” under How much to tell | Brought over. |
| `HEARTBEAT_URL`, heartbeat | Uptime monitor | Settings → Notifications → Where alerts go → Something else → Uptime monitor: checks in every few minutes while the station is listening, so your monitor can warn you if it stops | Brought over. |
| `BIRDWEATHER_ID`, BirdWeather Token, BirdWeather | BirdWeather | Settings → Notifications → Where alerts go → Something else → BirdWeather | Brought over. |
| `CADDY_PWD`, BirdNET-Pi Password, Admin password, Set an admin password | People, each with a password | Settings → People & sharing: accounts, share links and tokens. You can change your own password in Your account | Never brought over because it’s a password. In Wrennie, each person has their own account. |
| `AUTOMATIC_UPDATE`, Automatic Update | Install updates automatically | Settings → Advanced → Updates: new versions are installed overnight, after a backup. If one doesn’t start properly or gets no sound from your microphone, the station goes back to the old version. This is on unless you turn it off | Brought over. |
| `SILENCE_UPDATE_INDICATOR`, Silence Update Indicator | Checking for updates | Settings → Advanced → Updates: choose whether to check for new versions every night. The Station page tells you when there is one, and “Not now” hides it | Nothing to bring over. Wrennie only mentions updates on the Station page. |
| `LogLevel_BirdnetRecordingService`, `LogLevel_LiveAudioStreamService`, `LogLevel_SpectrogramViewerService`, Logging, Errors Only | Detailed logs | Station → Logs → Detailed logs: one switch that takes effect right away | Brought over. |
| `FREQSHIFT_TOOL`, `FREQSHIFT_HI`, `FREQSHIFT_LO`, `FREQSHIFT_PITCH`, Accessibility Settings, Shifting tool, Pitch shift | Lower the pitch | Your account → Listening aids, or the ⋯ menu on any recording: plays sound half an octave to two octaves lower, at the same speed | Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids. |
| `ACTIVATE_FREQSHIFT_IN_LIVESTREAM`, Freq shift, `FREQSHIFT_RECONNECT_DELAY` | Lower the pitch of live sound | Live → Sound → Lower the pitch: the same setting as for recordings, saved to your account. It works in any browser | Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids. |
| `BIRDNET_USER`, `RECS_DIR`, `PROCESSED`, `EXTRACTED`, `IDFILE`, `LAST_RUN`, `THIS_RUN`, BirdDB.txt, IdentifiedSoFar.txt | *Left out* | The installer chooses where files are saved. Detections are kept in a database, and you can download them as a spreadsheet (Insights → Research → Explore the data). | Nothing to bring over. This is only where BirdNET-Pi kept its own files. |
| `PRIVACY_MODE`, `NOTIFY_RUN_CHANNEL_ID`, `PUSHED_APP_KEY`, `PUSHED_APP_SECRET`, `BIRDNETLOG_URL`, `WEBTERMINAL_URL`, `DO_EXTRACTIONS`, `DO_RECORDING`, `VENV`, `DB_PWD`, `DB_ROOT_PWD`, `EXTRACTIONS_URL`, `EXTRACTIONLOG_URL`, `SYSTEMD_MOUNT`, `TIMESTAMP_FORMAT`, `ANALYZED` | *Left out* | BirdNET-Pi stopped using these settings long ago, so there’s nothing to bring over. | Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it. |

## Pages

The pages of BirdNET-Pi's menu.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Today, Overview, `LAST HEARD`, Detections today, Species today, Visits today | Today | The first page: the day’s headline, the latest bird, live activity and every bird heard today |
| Live, Spectrogram, `NOW HEARING`, Recent detections, Press play to start live spectrogram | Live | The microphone as it listens, with each bird named on the sound it made |
| Full screen, Kiosk, Kiosk mode, Scroll To Top | Display mode, and full screen | Live → Display mode: a full-screen view for a TV, a tablet or a spare screen. It shows the latest bird with its photo and keeps the screen on. To open it without signing in, copy a share link “for a wall display” |
| Timeline, Day replay, Todays Detections, Today's Detections, Daily Charts, peak hour, hours quiet | Journal | Every bird’s visits on a timeline, hour by hour, with sunrise, sunset and the weather. “Play the day” plays each bird from that day in turn |
| Birds, Species, Total Species, Search Species, Details & history | Birds | Every bird heard here, with search, sorting and filters |
| Bird, Past year, Activity by hour, Wikipedia → | A bird’s page | Birds → any bird: its photo, best recording, patterns through the day and year, your notes and links to field guides |
| Best Recordings, Species Stats, Best recording, Max Confidence:, Occurrences:, Show Best Recordings for Other Species | Best recording | Each bird’s page plays its best recording at the top. To see all of them, open Recordings and choose “Clearest first” |
| Recordings, Recordings Library, Browse by Species, Browse by Date, All recordings →, Load 40 more... | Recordings | All recordings by time, by bird or by day, with filters, pinning and downloads |
| Single recording page, Open in new tab, Play/Spectrogram, [Listen here] | A page for each detection | In Recordings, open a recording’s line and choose Open the detection. The page shows what was heard, its score and what you can do. Links in alerts open this page |
| Insights, Dashboard, In plain English | Insights | This week shows up to four of the most interesting findings. Seasons, Daily song, Year & records and Reports have their own tabs, and Research has the charts, tables and downloads |
| Charts, Analytics, Analytics Dashboard, Top 10 Species, Detections by Time of Day, Detection Trends, New Species Detected, Species Detection Trends, Filter Data | Explore the data | Insights → Research → Explore the data: make your own charts and download the numbers as a CSV file |
| Behavior, Daily Behavior Patterns, Hourly Activity Distribution, Dawn Chorus Order, Nocturnal Activity, Activity Windows | Daily song | Insights → Daily song: which birds sing first, the best time to listen, and when birds sing through the year. Night calls are in Insights → Research |
| Migration, New Arrivals, Gone Quiet, Year-over-Year Arrival Comparison, Seasonal Presence, Expected Today | Seasons | Insights → Seasons: birds arriving, birds that have gone quiet and birds to listen for next. Arrival dates for each year are in Insights → Research → Arrival dates |
| Weather Impacts, Weather Correlations, Temperature vs Detections, Detections by Temperature, Detections by Weather Condition, Detections by Wind Speed & Direction | Weather | Insights → Research → Weather: how rain, wind and temperature affect birdsong |
| Health, Confidence & System Health, Phantom Suspects | Station accuracy | Insights → Research → Station accuracy: listening time, how often identifications are right and which birds are often wrong |
| Trends & Forecasting, Long-term Trends & Diversity, Shannon Diversity Index, Diversity vs. Detection Volume, Species Diversity Over Time | How many species, month by month | Insights → Year & records → How many species: species per day for each month, compared with the year before |
| Reports, Weekly Report, Weekly, Monthly, Yearly, Daily Average, First Time Seen, Periodic Report | Reports | Insights → Reports: a week, month or year compared with the one before, with birds that are new, back, heard every day or missing this time. The weekly alert is a short version of this report |
| Year in Birds, Save as image | Your year in birds, as a picture | Insights → Year & records → Share as a picture |
| Review, Recommended, Review up to 5, Yes, I hear this bird, Not this bird, I can’t tell, Undo last decision, Compare reference clips, Do you hear this bird? | Review | Review → To check: up to five questions at a time. Listen, compare, and answer Yes, I hear it; No, another bird; No bird at all; or Can’t tell. Undo takes back your last answer |

## Features

Things those pages could do.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Dog, Siren, Fireworks, Engine, Non-bird sounds | Other sounds | Settings → Detection → Voices and other sounds → Note other sounds: listed separately in the Journal and never counted as birds. The clearest few each hour are recorded and kept for 30 days |
| `disk_check_exclude.txt`, Purge Excluded Only, This file is excluded from being purged., Lock recording | Pin a recording | Recordings, a detection’s page or a bird’s page → Pin: pinned recordings are never removed automatically |
| Pin as best recording, Pinned, Unpin, `crowned_clip` | Pin the best recording | Each bird’s page → Its best recordings → Pin: pinned recordings are listed first |
| [Click here for disk usage summary], disk usage summary, BirdSongs stored on your drive, Files on Disk | Space each bird uses | Recordings → By bird: see how many recordings each bird has and how much space they use |
| `blacklisted_images.txt`, Blacklist this image | Change the photo | Each bird’s page: use the round “Change the photo” button beside Share to choose another photo, or none |
| `RARE HERE THIS WEEK`, Unusual for your area at this time of year, rare for your area this week, `UNCOMMON VISITOR` | Unusual for your area this week | Each bird’s page shows how likely it is here through the year. Alerts include birds that are out of season here, and can also include new birds waiting for your approval (Settings → Notifications → What you’ll hear about) |
| Notify me:, `notify_mode`, Station default, Every visit, First time each day, Only when rare | Alerts about one bird | Each bird’s page → At your station → Alerts: same as other birds, only when it’s news, the first visit each day, every visit, only the first time ever, or never |
| First ever only | Alerts about one bird: only the first time ever | Each bird’s page → At your station → Alerts |
| $image, Notification image | The bird’s photo in alerts | Settings → Notifications → What an alert says → Send the bird’s photo along. To put the photo’s address in a message, use {photo} |
| Send Test Notification | Send a test | Settings → Notifications → Where alerts go: “Send a test” beside each place |
| Today's Story | What’s new today | The bell at the top of every page: birds that are new here, back after a long time or rare for the area. The biggest news is also in Today’s headline |
| Rare visitor, Breaking routine, A busy day, Quieter than usual | More of the day’s stories | The bell at the top of every page: up to four stories a day, such as a rare visitor, a regular bird that has gone quiet, or a day that’s much busier or quieter than usual |
| Today's species, Grid, Heatmap, Today's Activity Heatmap, birdnet-species-view | Heard today, hour by hour | Today → Heard today: a small chart of the day for each bird. The Heatmap view shows how many times each bird was heard every hour |
| Live Audio, Listening for bird sounds in real time, livestream.service | Listen | “Listen live” at the top of any page, or Live → Listen: it keeps playing while you look at other pages |
| Gain: | Listening volume | Live → Sound: turn it up to one and a half times as loud, or use Birdsong focus to reduce rumble |
| Compression: | Even out loud and quiet | Live → Sound → Even out loud and quiet: makes faint songs louder and loud ones softer |
| Filter species..., Journal keys | Find a bird in a day | Journal → Find a bird in this day: shows only the birds you type. Use ← and → (or swipe on a phone) to change the day, and pick a visit to hear it |
| Time Period, Sort By, Export CSV, Apply Filters, Highest Confidence, Avg. Confidence | Birds over a period, and as a spreadsheet | Birds → Heard: see birds from the last 24 hours, 7, 30 or 90 days, or 12 months. Export saves the list as a spreadsheet (CSV) |
| Favorite, Favorited | Add to favorites | Each bird’s page: the star at its top. Birds → Favorites lists them |
| Notes, Add note | Notes | Each bird’s page → Notes |
| Recent visits | Recent visits | Each bird’s page → Recent visits: its latest visits. You’ll find the rest of the week under Recordings |
| Info, Download, Gain (dB):, HighPass (Hz):, LowPass (Hz): | The recording’s ⋯ menu | The ⋯ menu on any recording’s picture: half speed, volume boost, less rumble or hiss, details and downloads. Click the picture to play from that point |
| Change Detection, Reassign selected recording, Reassign…, Reassign visit | It’s a different bird | In Recordings, open a recording’s line and choose It’s a different bird…, or go to its page. BirdNET’s original answer is saved, so you can undo it |
| Delete Detection, Delete | Delete, with 30 days to change your mind | In Recordings, open a recording’s line and choose Delete…, or go to the detection’s page. You can delete the detection and its recording, or only the recording, and restore either from Recently deleted for 30 days |
| Average Recorded Temperature per Species | How warm it was when each bird was heard | Insights → Research → Weather: the temperatures each bird was usually heard in over the last year |
| Anomaly Days, Detection Bursts, Quiet Days, Confidence Trend | Busy and quiet days, and how clearly birds come through | Insights → Research → Busy and quiet days: days that were unusual for the time of year. Station accuracy also has How clearly birds come through, with each bird’s best scores week by week |
| Historical Peak Weeks, `PEAK NOW` | Peak weeks | Each bird’s page → Patterns → When in the year: the four weeks when it’s heard most. This shows up after the station has listened for most of a year |
| Personal Records & Milestones, Lifetime Species, Longest Streak, Rare Species, Rarest Detections, Single Day Record | Year & records | Insights → Year & records: the yard list, streaks and this year’s firsts |
| Bird of the year, Rarest find, Dawn chorus champion, Night owl, Month by month | The year in birds | Insights → Year & records: the year in numbers, plus the bird of the year, dawn chorus champion, night owl and rarest find. You can share it as a picture |
| Print Report | Print | Insights → Reports and Year & records have a Print button. You can also print any Insights page from your browser |
| Yard Score, Yard Health Score, Habitat Insights & Recommendations | *Left out* | One score mixed together unrelated things, and a microphone can’t tell you what to plant. Insights shows up to four things worth knowing this week instead. |
| Later, Skip for now, Skipped, Postponed | Can’t tell | Review → Can’t tell: nothing changes, and you won’t be asked again. You can change your answer later in Review → Your answers |
| All items, Dates & options, Apply dates | *Left out* | Review asks about each bird instead of every detection. To answer about a single detection, open its page from the Journal or Recordings. |
| History, Confirmed species by date, Reopen question | Your answers | Review → Your answers: see every answer with its recording, and change it or take it back |
| Quality checks, Include optional quality checks in short sessions, birdnet-guided-samples | Spot checks | Settings → Detection → Spot checks: each night, a few of the day’s detections are picked at random for Review. After twenty answers, Insights → Research → Station accuracy shows how often the station is right |
| Review queue, Advanced whole-visit tools, Refresh queue, Still active | Answer for a whole visit | Review: one answer can cover all of a visit’s detections that nobody has answered yet. Earlier answers aren’t changed, and you can take it back |
| Hide selected recording, Hide from statistics | Not a wild bird | Review, or a detection’s page → Not a wild bird: for a recording, a pet bird or the TV. It isn’t counted, and it doesn’t affect the bird’s other detections. For a dog, a gate or the wind, use No bird at all |
| Search…, Command palette, Jump to a page or search a species… | Search everything | Press Ctrl/⌘K or the Search button to find birds, days, pages, settings and what things were called in BirdNET-Pi |
| Live Activity | Live activity | Today → Live activity: the day’s latest visits. Live → Just heard shows the latest detections one by one, with recordings |
| Finish setting up your station, Set your station location, First bird detected | What is left to set up | Today shows the station’s admin what’s left to set up, with a link to each step |
| eBird Export, eBird Checklist Export, Export as CSV for eBird, Export Checklist, Location Name, State Code, Country Code, Protocol, Observers, Distance Traveled (miles), Export preview | *Left out* | Not in Wrennie. eBird’s checklists are for birds that a person saw or heard in person, so a station’s detections don’t belong on one. You can save every detection as a spreadsheet: Insights → Research → Explore the data → Every detection (CSV). |
| View species stats, Detections Over 30d | A bird’s history | Each bird’s page: its year as a calendar. You can chart any period in Insights → Research → Explore the data |
| Photo attribution, Image link:, Author link:, License URL: | Photo credit | On the photo at the top of each bird’s page: who took it and its license |
| Phone install, manifest.webmanifest | Wrennie as an app | Use your browser’s Install or Add to Home Screen. Wrennie opens without a connection and can send alerts to this device |

## Tools

The Tools menu and what ran behind it.

| In BirdNET-Pi | In Wrennie | Where, or why not |
|---|---|---|
| Species List Tester, Preview Species List | This week’s birds | Settings → Detection → Which birds count: see the birds that are likely or possible here this week. Each bird’s page shows how likely it is through the year |
| Tools, System Health, System & Settings, Data & Files, Species Control | Station | See how the station is doing, with details about the microphone, BirdNET, storage, the computer and updates. All of the settings are here too |
| Basic Settings, Advanced Settings, Update Settings, birdnet.conf, Tools > Settings | Settings | Station → Settings: saved changes apply within seconds, with no restart |
| Station Doctor, Doctor, Quick fixes | Check-up | Station → Check-up: checks that everything is working and shows you how to fix what isn’t |
| Restart recording, Restart analysis, Restart livestream, Restart core services, Stop Core Services, `restart_services.sh`, `stop_core_services.sh` | Pause or restart listening | Station: pause listening for an hour, until tomorrow or until you start it again, or restart the microphones and streams. To restart Wrennie itself, use Station → Restart or shut down |
| Sync weather now | Fetch the weather now | Station → Check-up: if the weather or your own sensors couldn’t be read, there’s a button to try again |
| Support bundle | Diagnostics file | Station → Check-up → Download a diagnostics file: the check-up, versions, settings and latest logs. It doesn’t include detections, passwords, tokens or the station’s location |
| System Info, phpSysInfo | The computer | Station → The computer: its model, processor use, memory, temperature, power, uptime and addresses |
| Reboot, Shutdown, System Controls, Maintenance actions | Restart or shut down | Station → Restart or shut down: restart Wrennie, or restart or shut down the computer. This only works if you used Wrennie’s installer |
| Update, `update_birdnet.sh`, Version, Branch, Build | Software | Station → Updates: see your version and update to the newest one. A backup is made first |
| Check for updates, Release notes, Copy version info, Show version info | Updates and version details | Station → Updates: see your version, check for updates and read what’s new. To copy version details, use Station → The computer → Copy version info |
| Backup data, `backup_data.sh` | Backups | Settings → Backups: made every night and every week, and you can make or download one at any time. “Everything, with recordings” downloads a full backup that includes the recordings |
| Restore data | Restore | Settings → Backups: restore one of the station’s backups, or use “Restore from a file” for one you downloaded. The file is checked first, and your current data is saved in a new backup |
| Clear ALL data, `clear_all_data.sh` | Start over | Settings → Backups → Start over: removes every detection and recording. You can make a backup first. Settings, people, alerts, photos, weather and notes stay |
| Log, View Log, BirdNET-Pi Log, BirdNET Log, `birdnet_log.service` | Detection log, and Logs | Live → Detection log: every detection with its score, whether it counted and why. For the station’s own messages, see Station → Logs |
| Services, Recording Service, BirdNET Analysis, Chart Viewer, Spectrogram Viewer, Tools > Services, `birdnet_recording.service`, `birdnet_analysis.service` | *Left out* | Wrennie is a single service, so there’s nothing to start or stop one by one. The Station page shows how each part is doing, and parts that fail restart automatically. |
| Ram drive (!experimental!) | *Left out* | Wrennie analyzes sound in memory and only saves the recordings it keeps, so it doesn’t need a RAM drive. |
| File Manager, Tiny File Manager, BirdNET-Pi Files | *Left out* | It gave anyone who signed in full control of the Pi’s files. In Wrennie, you can download recordings, spreadsheets and backups, and change settings without editing files. |
| Database Maintenance, Adminer | *Left out* | Editing the database by hand could break your counts. You can make corrections in Review and on each bird’s page, and download the data as a CSV file (Insights → Research → Explore the data). |
| Web Terminal, GoTTY, BirdNET-Pi Terminal, `web_terminal.service` | *Left out* | It gave anyone who reached it full control of the Pi. You can use SSH instead. |
| Streamlit Statistics, Streamlit, `birdnet_stats.service` | *Left out* | Insights → Research → Explore the data does the same job without a second program. |
| `By_Date`, Charts folder, Processed folder, Raw file browsers, `chart_viewer.service` | *Left out* | Recordings are in the Journal, on each bird’s page and in Recordings instead of folders. |
| Species Management, Probability, Last Seen, Delete species data | Which birds, and what the station holds of each | Each bird’s page → At your station: whether it counts, how likely it is here, its alerts, its minimum score, and deleting its recordings or detections. For several birds at once, use Settings → Detection → Which birds |
| API v1, /api/v1 | *Left out* | It didn’t require signing in, so anyone on the network could use it. The new API is /api/v2, and each program needs its own token (Settings → People & sharing → Tokens). |
