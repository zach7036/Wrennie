/**
 * Search everything (Ctrl/⌘K): birds, days, pages, every setting, a few things to do, and where
 * what people knew from BirdNET-Pi lives now. The places are listed here; the old names come from
 * data/birdnetpi.json, which the "Coming from BirdNET-Pi" guide is written from too.
 */

import type { IconName } from '$components/Icon.svelte';
import type { Level } from './api';
import old from './data/birdnetpi.json';
import { dayFor } from './days';
import { named, oldApp } from './oldapp';
import { fold, match } from './text';

export type Group = 'Birds' | 'Days' | 'Pages' | 'Settings' | 'Things to do' | 'From BirdNET-Pi';

export interface Hit {
	group: Group;
	title: string;
	/** Where it is, or what choosing it does. */
	sub: string;
	icon: IconName;
	href?: string;
	/** For "Things to do": what to run instead of going somewhere. */
	action?: string;
	/** A bird: whether it is on the station's list. */
	chip?: { text: string; tone: 'moss' | 'quiet' };
	score: number;
}

interface Place {
	title: string;
	where: string;
	href: string;
	level: Exclude<Level, 'public'>;
	/** Other words people might type for it. */
	words?: string;
	icon?: IconName;
}

const PAGES: Place[] = [
	{ title: 'Today', where: 'Who is singing, and what is new', href: '/', level: 'guest', words: 'home now overview dashboard latest front page', icon: 'home' },
	{ title: 'Live', where: 'The microphone as it listens', href: '/live', level: 'guest', words: 'spectrogram listen stream audio microphone', icon: 'live' },
	{ title: 'Detection log', where: 'Live → Detection log: everything the model heard, its scores, and what counted', href: '/live/log', level: 'guest', words: 'log logs analysis scores confidence excluded not counted heard faintly model', icon: 'list' },
	{ title: 'Display mode', where: 'The station on a wall or a spare screen: a television, a tablet across the room, a screensaver', href: '/display', level: 'guest', words: 'kiosk full screen tv television tablet wall display dashboard signage big screen screensaver screen saver ambient', icon: 'screen' },
	{ title: 'Play in other apps', where: 'Live → an address VLC, a speaker or Home Assistant can play', href: '/live#other-apps', level: 'admin', words: 'mp3 stream icecast vlc home assistant sonos speaker url address listen elsewhere', icon: 'headphones' },
	{ title: 'Listening aids for the microphone', where: 'Live → Sound: which microphone, volume, birdsong focus, lower the pitch, even out loud and quiet', href: '/live', level: 'guest', words: 'frequency shift freqshift pitch lower hearing high notes compression compressor loudness gain volume rumble source select stream rtsp livestream', icon: 'live' },
	{ title: 'Journal', where: 'Each day, hour by hour', href: '/journal', level: 'guest', words: 'timeline day history daily charts detections calendar', icon: 'calendar' },
	{ title: 'Birds', where: 'Every bird heard here', href: '/birds', level: 'guest', words: 'species list gallery life list yard list', icon: 'birds' },
	{ title: 'Recordings', where: 'Every recording the station kept: by time, by bird or by day', href: '/recordings', level: 'guest', words: 'clips audio library sound files listen download zip mp3 wav pinned', icon: 'headphones' },
	{ title: 'Recordings by bird', where: 'Recordings → By bird: how many, and how much room each bird takes', href: '/recordings?view=birds', level: 'guest', words: 'species clips storage disk usage space room size', icon: 'headphones' },
	{ title: 'Recordings by day', where: 'Recordings → By day', href: '/recordings?view=days', level: 'guest', words: 'date clips', icon: 'headphones' },
	{ title: 'Recently deleted', where: 'Recordings → deleted detections and recordings, kept for 30 days', href: '/recordings/deleted', level: 'admin', words: 'trash bin undelete restore put back removed', icon: 'trash' },
	{ title: 'Other sounds', where: 'Journal → sounds that aren’t birds, on days the station noted any', href: '/journal#other-sounds', level: 'guest', words: 'dog siren engine fireworks gunshot power tools noise non-bird', icon: 'journal' },
	{ title: 'Birds you haven’t confirmed', where: 'Birds → Identified by BirdNET: say “Yes, I have this bird” to the ones you know', href: '/birds?show=unconfirmed', level: 'guest', words: 'your list checklist species list tick confirm confirmed unconfirmed not checked look through', icon: 'birds' },
	{ title: 'Birds heard lately', where: 'Birds → Heard: the last day, week, month or year', href: '/birds?heard=7d', level: 'guest', words: 'time period last 24 hours 7 days 30 days 90 days one year 12 months recent filter apply filters', icon: 'birds' },
	{ title: 'New and returning birds', where: 'Birds → New and returning', href: '/birds?show=new', level: 'guest', words: 'new here back after days away arrivals first time returned', icon: 'birds' },
	{ title: 'The birds as a spreadsheet', where: 'Birds → Export', href: '/birds', level: 'guest', words: 'export csv download species list excel spreadsheet detections highest confidence first detected', icon: 'download' },
	{ title: 'Insights', where: 'What the station has learned', href: '/insights', level: 'guest', words: 'analytics statistics stats findings charts', icon: 'insights' },
	{ title: 'This week', where: 'Insights → up to four things worth knowing this week', href: '/insights', level: 'guest', words: 'news whats new highlights findings worth knowing now noteworthy latest recent overview', icon: 'sparkle' },
	{ title: 'Seasons', where: 'Insights → who is arriving, who has gone quiet, which birds to listen for next, and the year bird by bird', href: '/insights/seasons', level: 'guest', words: 'migration arriving leaving seasonal calendar expected phenology arrivals departures gone quiet listen for next', icon: 'insights' },
	{ title: 'Daily song', where: 'Insights → the day and the year hour by hour, and who sings first', href: '/insights/daily-song', level: 'guest', words: 'daily rhythm dawn chorus hours time of day behavior first song sunrise best time to listen', icon: 'insights' },
	{ title: 'Weather', where: 'Insights → Research: how rain, wind and warmth change the song', href: '/insights/weather', level: 'guest', words: 'rain wind temperature', icon: 'cloud' },
	{ title: 'Year & records', where: 'Insights → the year in birds, the yard list, streaks and firsts', href: '/insights/year', level: 'guest', words: 'records streak yard list year in birds recap annual bird of the year rarest find dawn chorus champion night owl share picture life list species per day month by month', icon: 'insights' },
	{ title: 'Research', where: 'Insights → the charts and tables behind it all, and the downloads', href: '/insights/research', level: 'guest', words: 'more data details charts tables downloads accuracy weather arrivals night calls busy quiet days explore trends', icon: 'insights' },
	{ title: 'Arrival dates', where: 'Insights → Research: when each bird came and went, year by year', href: '/insights/arrivals', level: 'guest', words: 'first heard last heard earlier later than last year table departure dates migration', icon: 'insights' },
	{ title: 'Night calls', where: 'Insights → Research: who calls after dark, night by night', href: '/insights/nights', level: 'guest', words: 'night voices nocturnal owls after dark flight calls migration at night', icon: 'insights' },
	{ title: 'Station accuracy', where: 'Insights → Research: listening time and how often identifications hold up', href: '/insights/station', level: 'guest', words: 'health uptime accuracy confidence precision gaps', icon: 'insights' },
	{ title: 'Explore the data', where: 'Insights → Research: ask your own question, and export it', href: '/insights/explore', level: 'guest', words: 'query chart table csv export compare download', icon: 'insights' },
	{ title: 'eBird checklists', where: 'Insights → Research → Explore the data: the birds you confirmed, with the checklist’s details', href: '/insights/explore#ebird', level: 'member', words: 'ebird export checklist location name state code country code protocol observers stationary incidental record format import', icon: 'download' },
	{ title: 'Reports', where: 'Insights → Reports: a week, a month or a year, set against the one before', href: '/insights/reports', level: 'guest', words: 'weekly report monthly yearly summary period top species daily average first time seen busiest day peak hour print', icon: 'journal' },
	{ title: 'Busy and quiet days', where: 'Insights → Research: the days that stood out from the usual', href: '/insights/days', level: 'guest', words: 'anomaly days detection bursts quiet days busy unusual spike stood out', icon: 'insights' },
	{ title: 'How clearly birds come through', where: 'Insights → Research → Station accuracy', href: '/insights/station#clarity', level: 'guest', words: 'confidence trend over time average confidence microphone getting worse', icon: 'insights' },
	{ title: 'How warm it was when each bird was heard', where: 'Insights → Research → Weather', href: '/insights/weather#temperatures', level: 'guest', words: 'average temperature per species bird range degrees', icon: 'cloud' },
	{ title: 'Review', where: 'Listen and say whether a bird is really here', href: '/review', level: 'member', words: 'confirm verify check answer correct wrong yes i hear it not in this one waits for your yes new bird', icon: 'review' },
	{ title: 'Set aside', where: 'Review → birds heard when they were unlikely here: not counted, until you say “It was here”', href: '/review/set-aside', level: 'member', words: 'possible birds unlikely out of season out of range not counted held back location filter it was here dropped left out everything waiting', icon: 'review' },
	{ title: 'Your answers', where: 'Review → what you said of each bird, to change or take back', href: '/review/answers', level: 'member', words: 'history answered reviewed confirmed species by date reopen undo change verdict hidden not a wild bird', icon: 'review' },
	{ title: 'Station', where: 'How the station is doing', href: '/station', level: 'viewer', words: 'health status system storage software version credits about', icon: 'station' },
	{ title: 'Sound check', where: 'Station → recordings that might not be a bird: a dog, a gate, the wind', href: '/station/sound-check', level: 'admin', words: 'not a bird false positives noise dog barking gate squeak wind car brakes second opinion mark label wrong detections accuracy', icon: 'filter' },
	{ title: 'Check-up', where: 'Station → everything the station depends on, and what to do about it', href: '/station/checkup', level: 'admin', words: 'doctor health diagnose problems fix troubleshoot clock time temperature power throttled voltage memory quick fixes', icon: 'shield' },
	{ title: 'Logs', where: 'Station → what the station wrote down as it worked', href: '/station/logs', level: 'admin', words: 'log journal errors warnings output messages troubleshoot download', icon: 'journal' },
	{ title: 'Settings', where: 'Station → Settings', href: '/station/settings', level: 'viewer', words: 'preferences configuration options tools', icon: 'settings' },
	{ title: 'API reference', where: 'For developers: what other programs can ask the station', href: '/api/docs', level: 'viewer', words: 'developer rest json endpoints swagger openapi', icon: 'external' }
];

const S = '/station/settings';
const SETTINGS: Place[] = [
	// Station
	{ title: 'Station name', where: 'Settings → Station', href: `${S}/station#name-title`, level: 'admin', words: 'site name title rename' },
	{ title: 'Where it listens', where: 'Settings → Station', href: `${S}/station#where-title`, level: 'admin', words: 'location latitude longitude place coordinates time zone timezone map' },
	{ title: 'Its web address', where: 'Settings → Station', href: `${S}/station#address-title`, level: 'admin', words: 'url link address hostname tailscale vpn custom url public alerts links' },
	{ title: 'Keep a record of the weather here', where: 'Settings → Station → Weather', href: `${S}/station#weather-title`, level: 'admin', words: 'open-meteo temperature rain wind' },
	{ title: 'Your own sensors (Home Assistant)', where: 'Settings → Station → Weather', href: `${S}/station#sensors`, level: 'admin', words: 'home assistant thermometer temperature entity weather entity token local weather garden sensor' },
	{ title: 'A note on the Today page', where: 'Settings → Station', href: `${S}/station#note`, level: 'admin', words: 'custom info box message welcome text notice announcement front page links markdown' },
	{ title: 'A picture on the Today page', where: 'Settings → Station', href: `${S}/station#picture`, level: 'admin', words: 'custom image photo camera snapshot webcam feeder cam still upload caption label' },
	// Appearance & units
	{ title: 'Field guides', where: 'Settings → Appearance & units', href: `${S}/appearance#guides-title`, level: 'admin', words: 'info site additional info links all about birds allaboutbirds wikipedia xeno-canto ebird species info field guide' },
	{ title: 'Theme', where: 'Settings → Appearance & units', href: `${S}/appearance#look-title`, level: 'admin', words: 'dark mode light colour color scheme night appearance' },
	{ title: 'Clock: 12 or 24 hours', where: 'Settings → Appearance & units', href: `${S}/appearance#look-title`, level: 'admin', words: 'time format am pm military' },
	{ title: 'How numbers are written', where: 'Settings → Appearance & units', href: `${S}/appearance#look-title`, level: 'admin', words: 'number format decimal comma point thousands separator' },
	{ title: 'Temperature unit', where: 'Settings → Appearance & units', href: `${S}/appearance#look-title`, level: 'admin', words: 'celsius fahrenheit degrees units' },
	{ title: 'Wind unit', where: 'Settings → Appearance & units', href: `${S}/appearance#look-title`, level: 'admin', words: 'mph km/h kmh m/s speed units' },
	// Listening
	{ title: 'Microphones and streams', where: 'Settings → Listening', href: `${S}/listening#sources-title`, level: 'admin', words: 'sound card audio input rtsp camera stream source device usb test level' },
	{ title: 'Which side a microphone listens to', where: 'Settings → Listening → Microphones and streams', href: `${S}/listening#sources-title`, level: 'admin', words: 'channel channels stereo mono left right both mixed' },
	{ title: 'Let people hear the microphone', where: 'Settings → Listening → Listening in', href: `${S}/listening#live-title`, level: 'admin', words: 'live audio stream privacy listening in' },
	// Detection
	{ title: 'How sure before counting a bird', where: 'Settings → Detection', href: `${S}/detection#sure-title`, level: 'admin', words: 'minimum confidence threshold score sensitivity strict' },
	{ title: 'Which birds', where: 'Settings → Detection', href: `${S}/detection#which-birds`, level: 'admin', words: 'species rules lists include exclude whitelist blacklist custom species list' },
	{ title: 'Never listen for a bird', where: 'Settings → Detection → Which birds', href: `${S}/detection#which-birds`, level: 'admin', words: 'never count exclude excluded block ignore blacklist leave out' },
	{ title: 'Always allow a bird', where: 'Settings → Detection → Which birds', href: `${S}/detection#which-birds`, level: 'admin', words: 'whitelist whitelisted allow against the odds unlikely never set aside past location filter' },
	{ title: 'Listen only for some birds', where: 'Settings → Detection → Which birds', href: `${S}/detection#which-birds`, level: 'admin', words: 'include included only these target species custom list' },
	{ title: 'A bird’s own score', where: 'Settings → Detection → Which birds', href: `${S}/detection#which-birds`, level: 'admin', words: 'custom threshold confidence per species per bird minimum' },
	{ title: 'Which birds count', where: 'Settings → Detection', href: `${S}/detection#which-birds-count`, level: 'admin', words: 'location filter range species list region only birds expected here likely possible unlikely set aside geomodel false positives' },
	{ title: 'A new bird counts by itself from', where: 'Settings → Detection → Which birds count', href: `${S}/detection#which-birds-count`, level: 'admin', words: 'how likely a bird must be here how strict the location filter is strictness species occurrence frequency threshold likely expected new bird yes confirm ask me always' },
	{ title: 'Set a bird aside under', where: 'Settings → Detection → Which birds count', href: `${S}/detection#which-birds-count`, level: 'admin', words: 'unlikely out of season out of range location filter threshold never set any aside not counted' },
	{ title: 'This week’s birds', where: 'Settings → Detection → Which birds count: the birds likely and possible here this week', href: `${S}/detection#expected-birds`, level: 'admin', words: 'expected birds this week species list likely possible location model' },
	{ title: 'Spot checks', where: 'Settings → Detection', href: `${S}/detection#spot-checks`, level: 'admin', words: 'quality checks sample random accuracy how often right audit precision' },
	{ title: 'Note other sounds', where: 'Settings → Detection → Voices and other sounds', href: `${S}/detection#other-sounds`, level: 'admin', words: 'dog siren engine fireworks gun noise non-bird' },
	{ title: 'Visits, returns and rarities', where: 'Settings → Detection', href: `${S}/detection#counting`, level: 'admin', words: 'visit gap quiet minutes back after days away rare species threshold counting' },
	{ title: 'Leave out recordings with voices', where: 'Settings → Detection → Voices and other sounds', href: `${S}/detection#filters-title`, level: 'admin', words: 'privacy human speech people talking' },
	{ title: 'Bird names language', where: 'Settings → Detection → Bird names', href: `${S}/detection#names-title`, level: 'admin', words: 'language translation names locale' },
	// Recordings & photos
	{ title: 'How recordings are saved', where: 'Settings → Recordings & photos', href: `${S}/recordings#format-title`, level: 'admin', words: 'audio format opus flac wav codec quality size' },
	{ title: 'Length of each recording', where: 'Settings → Recordings & photos → How recordings are saved', href: `${S}/recordings#clip-length`, level: 'admin', words: 'extraction length clip seconds duration longer shorter' },
	{ title: 'Tidying old recordings', where: 'Settings → Recordings & photos', href: `${S}/recordings#tidy-title`, level: 'admin', words: 'storage delete purge retention keep cleanup old' },
	{ title: 'A limit for each bird', where: 'Settings → Recordings & photos', href: `${S}/recordings#limit`, level: 'admin', words: 'max files per species maximum cap number of recordings keep' },
	{ title: 'When the disk is nearly full', where: 'Settings → Recordings & photos', href: `${S}/recordings#when-full`, level: 'admin', words: 'full disk space free purge keep stop recording threshold storage room' },
	{ title: 'Photos of your birds', where: 'Settings → Recordings & photos', href: `${S}/recordings#photos-title`, level: 'admin', words: 'images pictures wikipedia wikimedia' },
	// Notifications
	{ title: 'Where alerts go', where: 'Settings → Notifications', href: `${S}/notifications#where-title`, level: 'admin', words: 'notifications alerts apprise webhook mqtt home assistant birdweather push telegram discord send a test add somewhere' },
	{ title: 'Alerts on your phone', where: 'Settings → Notifications', href: `${S}/notifications#where-title`, level: 'admin', words: 'app iphone ipad android text message sms qr code notifications push' },
	{ title: 'Alerts by email', where: 'Settings → Notifications', href: `${S}/notifications#where-title`, level: 'admin', words: 'gmail yahoo icloud outlook mail inbox smtp app password notifications' },
	{ title: 'Pop-ups on this computer', where: 'Settings → Notifications', href: `${S}/notifications#where-title`, level: 'admin', words: 'desktop browser notifications push windows mac popup' },
	{ title: 'Quiet hours', where: 'Settings → Notifications → How often', href: `${S}/notifications#how-often`, level: 'admin', words: 'night silent sleep do not disturb alerts wait hold until morning' },
	{ title: 'A summary of the day, a weekly report', where: 'Settings → Notifications → How often', href: `${S}/notifications#how-often`, level: 'admin', words: 'daily summary evening digest weekly report sundays' },
	{ title: 'Wording of alerts', where: 'Settings → Notifications → What an alert says', href: `${S}/notifications#wording`, level: 'admin', words: 'title body message template placeholders variables preview custom text own words' },
	{ title: 'How often about the same bird', where: 'Settings → Notifications → How often', href: `${S}/notifications#how-often`, level: 'admin', words: 'minimum time between notifications gap minutes cooldown repeat same species' },
	{ title: 'The bird’s photo in alerts', where: 'Settings → Notifications → What an alert says', href: `${S}/notifications#wording`, level: 'admin', words: 'image picture attach attachment' },
	{ title: 'A new bird waiting for your yes', where: 'Settings → Notifications → What you’ll hear about', href: `${S}/notifications#tell`, level: 'admin', words: 'possible rarities unexpected held back listen confirm unusual waiting review' },
	{ title: 'Uptime monitor', where: 'Settings → Notifications → Where alerts go', href: `${S}/notifications#where-title`, level: 'admin', words: 'heartbeat uptime kuma healthchecks ping watchdog monitoring down alarm' },
	{ title: 'Birds you hear about', where: 'Settings → Notifications → Which birds', href: `${S}/notifications#alert-birds`, level: 'admin', words: 'only notify these species exclude mute never list quiet bird' },
	{ title: 'Alerts on this device', where: 'Settings → Your account → This device', href: `${S}/account#device-title`, level: 'member', words: 'push notifications browser phone' },
	{ title: 'Alerts sent lately', where: 'Settings → Notifications → Sent lately', href: `${S}/notifications#recent-title`, level: 'admin', words: 'history log failed sent delivery' },
	// People & sharing
	{ title: 'People', where: 'Settings → People & sharing', href: `${S}/people#people-title`, level: 'admin', words: 'accounts users password roles admin member viewer add remove' },
	{ title: 'Share links', where: 'Settings → People & sharing', href: `${S}/people#links-title`, level: 'admin', words: 'guest visitor public link share family' },
	{ title: 'Tokens for other programs', where: 'Settings → People & sharing', href: `${S}/people#tokens-title`, level: 'admin', words: 'api key token home assistant script integration' },
	{ title: 'Recent activity', where: 'Settings → People & sharing', href: `${S}/people#log-title`, level: 'admin', words: 'audit log sign-ins who changed what' },
	// Backups
	{ title: 'Backups', where: 'Settings → Backups', href: `${S}/backups#backups-title`, level: 'admin', words: 'backup restore download copy save database' },
	{ title: 'Full backup, with recordings', where: 'Settings → Backups', href: `${S}/backups#full-backup`, level: 'admin', words: 'everything all recordings clips tar download move to a new station migrate sd card' },
	{ title: 'Restore from a file', where: 'Settings → Backups', href: `${S}/backups#restore-file`, level: 'admin', words: 'upload backup restore data import put back tar gz from another station' },
	{ title: 'Passwords in backups', where: 'Settings → Backups', href: `${S}/backups#secrets-title`, level: 'admin', words: 'secrets tokens stream passwords' },
	{ title: 'Start over', where: 'Settings → Backups', href: `${S}/backups#start-over`, level: 'admin', words: 'clear all data reset wipe erase delete everything fresh start remove history factory' },
	// Advanced
	{ title: 'Model and sensitivity', where: 'Settings → Advanced', href: `${S}/advanced#model-title`, level: 'admin', words: 'birdnet model sensitivity sigmoid threads cpu processor folder' },
	{ title: 'Listening windows', where: 'Settings → Advanced', href: `${S}/advanced#windows-title`, level: 'admin', words: 'overlap hop step fresh look quiet gap visit' },
	{ title: 'The voice filter in detail', where: 'Settings → Advanced', href: `${S}/advanced#filters-title`, level: 'admin', words: 'privacy threshold voices speech human exact level' },
	{ title: 'The BirdNET model', where: 'Settings → Advanced', href: `${S}/advanced#files-title`, level: 'admin', words: 'model files download fetch install labels get birdnet' },
	{ title: 'Updates', where: 'Settings → Advanced', href: `${S}/advanced#updates`, level: 'admin', words: 'automatic update auto install look for newer version release notify silence' },
	{ title: 'Coming from BirdNET-Pi', where: 'Settings → Advanced', href: `${S}/advanced#moving-title`, level: 'admin', words: 'move over migrate switch import bring old station backup tar backup data restore birdnet-pi enhanced same computer beside' },
	{ title: 'BirdNET-Pi history', where: 'Settings → Advanced → Coming from BirdNET-Pi', href: `${S}/advanced#history-title`, level: 'admin', words: 'import birds.db old detections bring over migrate what it heard' },
	{ title: 'BirdNET-Pi settings', where: 'Settings → Advanced → Coming from BirdNET-Pi', href: `${S}/advanced#its-settings`, level: 'admin', words: 'import birdnet.conf apprise.txt body.txt species lists exclude include whitelist custom_info disk_check_exclude bring over settings how it was set up' },
	{ title: 'Switch over to Wrennie', where: 'Settings → Advanced → Coming from BirdNET-Pi', href: `${S}/advanced#moving-title`, level: 'admin', words: 'switch over take its place replace stop birdnet-pi microphone go back undo revert leave same computer beside' },
	{ title: 'BirdNET-Pi recordings', where: 'Settings → Advanced → Coming from BirdNET-Pi', href: `${S}/advanced#moving-title`, level: 'admin', words: 'old recordings clips extracted by_date keep copies bring over mp3 play birdsongs' },
	// Station page
	{ title: 'Pause or restart listening', where: 'Station', href: '/station#tools', level: 'admin', words: 'pause stop resume start recording capture microphone restart services hold' },
	{ title: 'The computer', where: 'Station → how the computer under the station is doing', href: '/station#system', level: 'viewer', words: 'system cpu processor load memory ram temperature uptime ip address hostname copy version info raspberry pi' },
	{ title: 'Software and updates', where: 'Station → Updates', href: '/station#software', level: 'admin', words: 'update upgrade version release check for updates new version what is new' },
	{ title: 'Restart or shut down', where: 'Station', href: '/station#power', level: 'admin', words: 'reboot restart shutdown power off halt turn off wrennie computer' },
	{ title: 'Detailed logs', where: 'Station → Logs', href: '/station/logs#detailed', level: 'admin', words: 'log level debug verbose logging' },
	{ title: 'Diagnostics file', where: 'Station → Check-up', href: '/station/checkup#diagnostics', level: 'admin', words: 'support bundle help report zip' },
	// Your account
	{ title: 'How Wrennie looks for you', where: 'Settings → Your account', href: `${S}/account#look`, level: 'viewer', words: 'my theme dark clock 12 24 units numbers celsius fahrenheit personal preferences' },
	{ title: 'Listening aids', where: 'Settings → Your account', href: `${S}/account#listening`, level: 'viewer', words: 'lower pitch frequency shift hearing volume boost gain high pass low pass filter rumble hiss' },
	{ title: 'Password', where: 'Settings → Your account', href: `${S}/account#password-title`, level: 'viewer', words: 'change password' },
	{ title: 'Where you’re signed in', where: 'Settings → Your account', href: `${S}/account#where-title`, level: 'viewer', words: 'sessions devices sign out everywhere' }
];

interface Doing {
	title: string;
	sub: string;
	action: string;
	level: Exclude<Level, 'public'>;
	words?: string;
	icon: IconName;
}

const ACTIONS: Doing[] = [
	{ title: 'Switch to the dark theme', sub: 'For you, wherever you sign in', action: 'theme:dark', level: 'guest', words: 'dark mode night', icon: 'moon' },
	{ title: 'Switch to the light theme', sub: 'For you, wherever you sign in', action: 'theme:light', level: 'guest', words: 'light mode day', icon: 'sun' },
	{ title: 'Let the theme follow this device', sub: 'Paper by day, forest at night', action: 'theme:auto', level: 'guest', words: 'automatic system theme', icon: 'auto' },
	{ title: 'Download every detection (CSV)', sub: 'A spreadsheet of everything the station has heard: what counts, and what doesn’t and why', action: 'download:/api/v2/export/detections.csv', level: 'viewer', words: 'export csv spreadsheet data', icon: 'download' },
	{ title: 'Download a diagnostics file', sub: 'To send when asking for help: no detections, passwords or location in it', action: 'download:/api/v2/diagnostics.zip', level: 'admin', words: 'support bundle help report zip', icon: 'download' },
	{ title: 'Download the logs', sub: 'Everything the station wrote down, as one file', action: 'download:/api/v2/logs.txt', level: 'admin', words: 'log file errors', icon: 'download' },
	{ title: 'Sign out', sub: 'On this device', action: 'signout', level: 'guest', words: 'log out leave', icon: 'signOut' }
];

/** What BirdNET-Pi called something, and where it is in Wrennie (data/birdnetpi.json). */
export interface OldName {
	/** What people saw or typed in BirdNET-Pi: labels, page names, setting keys. */
	old: string[];
	kind: 'setting' | 'page' | 'feature' | 'tool';
	/** here: in Wrennie now · planned: on its way · dropped: left out, with why. */
	status: 'here' | 'planned' | 'dropped';
	/** What it is called in Wrennie, or (for something left out) what it was. */
	title: string;
	/** Where it lives now, or why it isn't here and what to use instead. */
	now: string;
	href?: string;
	level?: Exclude<Level, 'public'>;
	/** The phase of work it arrives in, while planned. */
	phase?: number;
}

export const OLD_NAMES = old as OldName[];

const ORDER: Level[] = ['public', 'guest', 'viewer', 'member', 'admin'];
const allowed = (level: Level, needs: Level) => ORDER.indexOf(level) >= ORDER.indexOf(needs);

/** A match in the words beside a title counts only from the start of a word ("weather" is not in "birdweather"). */
function aside(q: string, text: string | undefined): number {
	const score = match(q, fold(text ?? ''));
	return score === 45 ? 0 : score;
}

export interface Bird {
	species_id: number;
	common_name: string;
	sci_name: string;
}

/** A bird the station hasn't on its list: one the BirdNET model knows, found by name. */
export interface OtherBird {
	species_id: number | null;
	common_name: string;
	sci_name: string;
	detected: boolean;
}

/** How many birds that aren't on the list are shown under the ones that are. */
const OTHER_BIRDS = 4;
export const ON_LIST = 'On your list';
/** What a bird that isn't on the list is said to be. */
export const notOnList = (b: { detected: boolean }) => (b.detected ? 'Heard, not counted' : 'Not heard here yet');

const PER_GROUP: Record<Group, number> = { Birds: 6, Days: 1, Pages: 5, Settings: 6, 'Things to do': 3, 'From BirdNET-Pi': 5 };
const GROUPS: Group[] = ['Birds', 'Days', 'Pages', 'Settings', 'Things to do', 'From BirdNET-Pi'];

/** Everything that answers ``query`` for someone at ``level``, grouped and best first. */
export function search(
	query: string,
	opts: {
		level: Level;
		birds: Bird[];
		/** Birds that aren't on the list, as the station found them by name (for anyone who may look them up). */
		others?: OtherBird[];
		/** Say of each bird whether it is on the list: for someone who can find the ones that aren't. */
		anyBird?: boolean;
		today: string;
		dayLabel: (iso: string) => string;
	}
): Hit[] {
	const q = fold(query).trim();
	const hits: Hit[] = [];
	if (!q) return [];

	for (const b of opts.birds) {
		const score = Math.max(match(q, fold(b.common_name)), match(q, fold(b.sci_name)) * 0.9);
		if (score)
			hits.push({
				group: 'Birds',
				title: b.common_name,
				sub: b.sci_name,
				icon: 'birds',
				href: `/birds/${b.species_id}`,
				chip: opts.anyBird ? { text: ON_LIST, tone: 'moss' } : undefined,
				score
			});
	}
	// Birds that aren't on the list come after the ones that are, each saying so. (One still here
	// from an earlier question that doesn't answer this one is passed over.)
	const mine = new Set(opts.birds.map((b) => b.sci_name));
	const others: Hit[] = [];
	for (const b of opts.others ?? []) {
		const score = Math.max(match(q, fold(b.common_name)), match(q, fold(b.sci_name)) * 0.9);
		if (!score || mine.has(b.sci_name)) continue;
		others.push({
			group: 'Birds',
			title: b.common_name,
			sub: b.sci_name,
			icon: 'birds',
			...(b.species_id === null ? { action: `lookup:${b.sci_name}` } : { href: `/birds/${b.species_id}` }),
			chip: { text: notOnList(b), tone: 'quiet' },
			score
		});
	}
	others.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title));

	const day = dayFor(query, opts.today);
	if (day) hits.push({ group: 'Days', title: opts.dayLabel(day), sub: 'Open this day in the Journal', icon: 'calendar', href: `/journal/${day}`, score: 100 });

	const place = (p: Place, group: Group) => {
		if (!allowed(opts.level, p.level)) return;
		// (The app a station came from is called by the name its owner knows: see lib/oldapp.ts.)
		const title = named(p.title);
		const score = Math.max(match(q, fold(title)), aside(q, p.words) * 0.8, aside(q, p.where) * 0.5);
		if (score) hits.push({ group, title, sub: named(p.where), icon: p.icon ?? 'settings', href: p.href, score });
	};
	for (const p of PAGES) place(p, 'Pages');
	for (const p of SETTINGS) place(p, 'Settings');

	for (const a of ACTIONS) {
		if (!allowed(opts.level, a.level)) continue;
		const score = Math.max(match(q, fold(a.title)), aside(q, a.words) * 0.8);
		if (score) hits.push({ group: 'Things to do', title: a.title, sub: a.sub, icon: a.icon, action: a.action, score });
	}

	for (const o of OLD_NAMES) {
		if (!allowed(opts.level, o.level ?? 'admin')) continue;
		let score = 0;
		let name = o.old[0];
		for (const text of o.old) {
			const s = match(q, fold(text).replace(/_/g, ' ')) || match(q.replace(/_/g, ' '), fold(text).replace(/_/g, ' '));
			if (s > score) [score, name] = [s, text];
		}
		if (!score) continue;
		// What it was called there is quoted as it was; the rest says the app's own name.
		const was = `“${name}” in ${oldApp()}`;
		const now = named(o.now);
		if (o.status === 'dropped') hits.push({ group: 'From BirdNET-Pi', title: name, sub: `Not in Wrennie. ${now}`, icon: 'help', href: o.href, score });
		else if (o.status === 'planned') hits.push({ group: 'From BirdNET-Pi', title: named(o.title), sub: `On its way. ${now} · ${was}`, icon: 'clock', score });
		else hits.push({ group: 'From BirdNET-Pi', title: named(o.title), sub: `${now} · ${was}`, icon: 'arrowRight', href: o.href, score });
	}

	// A place found two ways (as a setting, and by what BirdNET-Pi called it) is shown once, where
	// it answered best. Then each group's best few, the group with the best answer first, so Enter
	// opens the best answer of all.
	const best = new Map<string, Hit>();
	for (const h of hits) {
		const key = `${h.title}|${h.href ?? h.action ?? h.sub}`;
		const had = best.get(key);
		if (!had || h.score > had.score) best.set(key, h);
	}
	const kept = [...best.values()];
	const groups = GROUPS.map((group) => {
		const own = kept
			.filter((h) => h.group === group)
			.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title))
			.slice(0, PER_GROUP[group]);
		return group === 'Birds' ? [...own, ...others.slice(0, OTHER_BIRDS)] : own;
	}).filter((g) => g.length);
	return groups.sort((a, b) => b[0].score - a[0].score).flat();
}

/** Before anything is typed: a few places worth going, the menu's and two it doesn't show. */
const FIRST = ['Today', 'Journal', 'Birds', 'Recordings', 'Insights', 'Review', 'Settings'];

/** What to show before anything is typed. */
export function suggestions(level: Level): Hit[] {
	return PAGES.filter((p) => FIRST.includes(p.title) && allowed(level, p.level)).map((p) => ({
		group: 'Pages' as Group,
		title: p.title,
		sub: p.where,
		icon: p.icon ?? 'settings',
		href: p.href,
		score: 1
	}));
}
