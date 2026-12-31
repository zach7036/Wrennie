/** Typed client for the engine's /api/v2. Shapes mirror engine/src/wrennie/store/queries.py. */

import { connectivity } from './connectivity.svelte';

export interface Clip {
	url: string;
	codec: string;
	duration_ms: number;
	pinned: boolean;
	/** In the Recordings library and on a detection's page: the file's size and sample rate. */
	bytes?: number;
	sample_rate?: number;
	/** The file belongs to a BirdNET-Pi; Wrennie only plays it. */
	from_birdnet_pi?: boolean;
	/** Where the detection starts within the recording (recordings begin a little earlier). */
	lead_ms?: number;
}

export interface BirdEvent {
	id: number;
	species_id: number;
	sci_name: string;
	common_name: string;
	start_utc_ms: number;
	end_utc_ms: number;
	local_date: string;
	max_conf: number;
	mean_conf: number;
	confidence_word: string;
	hits: number;
	status: 'confirmed' | 'unconfirmed' | 'verified' | 'rejected';
	flags: string[];
	clip: Clip | null;
}

export interface SunTimes {
	sunrise_utc_ms: number | null;
	sunset_utc_ms: number | null;
	solar_noon_utc_ms: number;
}

export interface Station {
	name: string;
	timezone: string;
	location_set: boolean;
	latitude: number | null;
	longitude: number | null;
	now_utc_ms: number;
	local_date: string;
	first_listening_date: string | null;
	/** The day Wrennie, with a newer model, took over from the app the history came from (null: never did). */
	moved_on?: string | null;
	sun: SunTimes | null;
	version: string;
	/** A few words from whoever runs the station, for its front page (a little Markdown, never HTML). */
	note: string | null;
	/** The station's picture: a photo, or a still from its camera. `version` changes when the picture does. */
	picture: { kind: 'upload' | 'camera'; caption: string; version: number } | null;
	/** The weather this hour, when the station keeps a record of it (`own`: read by its own sensors). */
	weather: { temp_c: number | null; condition_code: number | null; is_day: number | null; wind_ms: number | null; own: boolean; open_meteo?: number } | null;
}

/**
 * How a species has turned up this past week (see _presence in queries.py). Whether it is new
 * here, back or gone quiet comes from Insights → Migration: see `api.movement` and lib/presence.ts.
 */
export interface Presence {
	heard_today: boolean;
	days_last_7: number;
}

export interface NowSpecies {
	species_id: number;
	sci_name: string;
	common_name: string;
	events: number;
	visits: number;
	first_utc_ms: number;
	last_utc_ms: number;
	last_event_id: number;
	max_conf: number;
	confidence_word: string;
	hours: number[];
	/** Its detections in each quarter hour of the day (as `NowSummary.day`). (Missing from an answer kept from before there was one.) */
	quarters?: number[];
	/** Its latest detection today that has a recording, and when that was heard; null when none was kept. */
	clip_event_id?: number | null;
	clip_utc_ms?: number | null;
	badge: 'new' | 'back' | null;
}

/** The day from one midnight to the next, a quarter hour at a time, for the Today page's chart. */
export interface DayChart {
	/** The midnight the day starts at, and the one it ends at. */
	start_utc_ms: number;
	end_utc_ms: number;
	bin_ms: number;
	/** Counted detections of every bird in each quarter hour (the hours still to come are empty). */
	counts: number[];
	/** The sun's times that day; null where the station doesn't know where it is. */
	sun: SunTimes | null;
}

/** One visit of the day, as the Today page's live activity lists it: a line however often the bird called. */
export interface NowVisit {
	species_id: number;
	sci_name: string;
	common_name: string;
	start_utc_ms: number;
	/** When it was last heard in the visit. */
	end_utc_ms: number;
	/** Detections in the visit. */
	events: number;
	max_conf: number;
	confidence_word: string;
	best_event_id: number;
}

/** Something unusual about today: about a bird, or (busy, quiet) about the day itself. */
export interface NewsBird {
	kind: 'first_ever' | 'rare' | 'unusual_here';
	species_id: number | null;
	sci_name: string;
	common_name: string;
	utc_ms: number;
}

export interface Story {
	kind: 'first_ever' | 'back_after' | 'rare' | 'unusual_here' | 'missing' | 'busy' | 'quiet';
	sci_name: string | null;
	common_name: string | null;
	/** Given for a bird that wasn't heard today (a regular gone quiet). */
	species_id?: number;
	title: string;
	body: string;
	utc_ms: number;
	event_id: number | null;
}

/** What a station has set up and what it hasn't (admins; the Today page shows it until it's done or put away). */
export interface Checklist {
	items: { key: string; title: string; text: string; done: boolean; href: string; needed: boolean }[];
	done: number;
	total: number;
	needed_left: number;
	wizard_finished: boolean;
	put_away: boolean;
	show: boolean;
	/** No alerts are set up, and the card that shows one hasn't been closed. */
	phone_alerts: boolean;
}

export interface NowSummary {
	generated_utc_ms: number;
	local_date: string;
	hero:
		| (BirdEvent & {
				seconds_ago: number;
				visits_today: number;
				events_today: number;
				/** Detections and visits on the hero's own day, which may be before today. */
				day_events: number;
				day_visits: number;
		  })
		| null;
	today: {
		species: number;
		events: number;
		visits: number;
		first_song: { sci_name: string; common_name: string; utc_ms: number } | null;
		busiest_hour: number | null;
	};
	species: NowSpecies[];
	/** (Missing from an answer kept on the device from before there was one.) */
	day?: DayChart;
	/**
	 * The day's latest visits, the most recent first. A visit is still under way for ``gap_ms`` after
	 * the bird was last heard. (Missing from an answer kept on the device from before there was one.)
	 */
	activity?: { gap_ms: number; visits: NowVisit[] };
	stories: Story[];
	/**
	 * Every bird that is news today, the biggest news first (a new bird, a rare visitor, one
	 * unusual for here, one that is back). `stories` keeps to a few. (An answer kept
	 * from before the station sent these has none.)
	 */
	news?: NewsBird[];
	/** How many birds Review is asking about. */
	review_count: number;
	yesterday: DaySummary;
	/** Calls from 9 PM yesterday to 5 AM today. */
	night: { calls: number; species: { species_id: number; common_name: string; calls: number }[] };
}

export interface DaySummary {
	local_date: string;
	species: number;
	visits: number;
	events: number;
	top: { species_id: number; common_name: string; visits: number } | null;
}

export interface SpeciesItem extends Presence {
	species_id: number;
	sci_name: string;
	common_name: string;
	first_date: string;
	last_date: string;
	last_utc_ms: number;
	days: number;
	events: number;
	/** Its clearest score ever. */
	best_conf: number;
	favorite: boolean;
	/** A person has said yes: to the bird ("Yes, I have this bird"), or to a recording of it. */
	confirmed: boolean;
	night: boolean;
	weeks: number[];
}

/** A stretch of time ending now, for the Birds page. */
export type BirdsPeriod = '24h' | '7d' | '30d' | '90d' | '1y';

/** What each bird did in that stretch: only birds heard in it are listed. */
export interface BirdsHeard {
	period: BirdsPeriod;
	first_date: string;
	last_date: string;
	birds: { species_id: number; events: number; days: number; best_conf: number; first_utc_ms: number; last_utc_ms: number }[];
}

export interface SpeciesList {
	total: number;
	year: number;
	today: string;
	current_week: number;
	first_listening_date: string | null;
	listening_weeks: number[];
	items: SpeciesItem[];
	/** Birds heard clearly that aren't on the list: each waits in Review for a yes. */
	waiting: number;
}

/**
 * The bird BirdNET may be naming another in place of: the two are named at the same moment far more
 * often than chance. A reason to listen, not a verdict.
 */
export interface SoundAlike {
	species_id: number;
	sci_name: string;
	common_name: string;
	/** Of ten times the bird is named, how many have the other named within half a minute. */
	times: number;
	/** The other bird's clearest recording here, to compare with. */
	recording: BirdEvent | null;
}

/** Your answer to "Is this bird here?" for a whole species. */
export type Verdict = 'here' | 'not_here' | 'unsure';

/**
 * What an answer did to the bird's other detections, the ones nobody has decided: how many count
 * now (the bird is known here: `established`; or no longer doubted: `restored`) and how many are
 * held back (the bird is doubted: `doubted`; or no longer known here: `withdrawn`). By the bird's own
 * score: held back for being under it (`under`), and counted again (`given_back`).
 */
export interface Resettled {
	established: number;
	doubted: number;
	restored: number;
	withdrawn: number;
	under: number;
	given_back: number;
}

export interface Note {
	id: number;
	body: string;
	local_date: string | null;
	created_utc_ms: number;
}

/** A bird's own alerts: when it's news, every visit, its first each day, only the first time ever, or never. */
/** A bird's own alerts: 'unusual' follows each place's choice; the others decide for the bird. */
export type AlertMode = 'unusual' | 'news' | 'every' | 'first_of_day' | 'first_ever' | 'never';

/**
 * Whether a bird counts: as the station decides (auto), always allowed past the location filter,
 * never counted, or one of the birds the station listens only for.
 */
export type BirdRule = 'auto' | 'always' | 'never' | 'only';

export interface BirdPrefs {
	favorite: number;
	alerts: AlertMode;
	rule: BirdRule;
	/** The bird's own score to count from; null: the station's. */
	min_conf: number | null;
	/** 1: that score holds for what was heard before it was set as well. */
	score_past: number;
}

/** What was heard of a bird before it had a score of its own, by that score. */
export interface OwnScore {
	score: number;
	/** The station's own detections nobody has answered that scored under it and still count. */
	under: number;
	/** Those held back because they scored under it. */
	held: number;
	/** Some that came over from a BirdNET-Pi scored under it: they stay as they were counted there. */
	imported: boolean;
}

/**
 * How likely a bird is here, from BirdNET's location model: how often people near the station
 * report it, as whole numbers from 0 to 100 (not the chance that it is there). This week, and each
 * of the year's 48 weeks (four to a month), with where the station draws its two lines.
 */
export interface LikelyHere {
	now: number;
	/** This week of the year, 1 to 48. */
	week: number;
	year: number[];
	/** From here up a new bird counts by itself (100: never, it always waits for a yes). */
	counts_from: number;
	/** Under this a bird is set aside (0: none is). */
	aside_under: number;
}

/**
 * Whether a bird counts, and if not, why: its owner said never ("never"); they said no to its
 * recordings in Review ("dropped"); heard clearly when it was only possible here, so a yes makes it
 * count ("waits"); heard clearly when it was unlikely here ("aside"); or never heard clearly ("faint"). "under": what
 * was heard of it scored under its own score to count from, which holds for earlier detections too.
 */
export type Standing = 'counts' | 'never' | 'dropped' | 'waits' | 'aside' | 'under' | 'faint';

export interface RuleBird {
	species_id: number;
	sci_name: string;
	common_name: string;
}

/** The birds with a rule of their own (Settings → Detection → Which birds). */
export interface Rules {
	never: RuleBird[];
	always: RuleBird[];
	only: RuleBird[];
	thresholds: (RuleBird & { min_conf: number })[];
	/** The station's own score to count from. */
	min_conf: number;
	/** Whether the station knows how likely each bird is at its place (it has one, and the location model has run). */
	placed: boolean;
}

/** Every bird the location model gives a number here this week, likeliest first, and the station's two lines. */
export interface ExpectedBirds {
	available: boolean;
	week: number;
	/** `probability`: the bird's number for the week, 0 to 1 (how often people near here report it; not a chance). */
	items: { sci_name: string; common_name: string; probability: number; heard_here: boolean }[];
	counts_from: number;
	aside_under: number;
	/** How many birds the location model knows, and how many of them it never expects here: the
	 *  ones a station leaves out altogether. (A station from before that has neither.) */
	known?: number;
	never_expected?: number;
}

/** A sound that isn't a bird, as noted on one day (when the station is asked to note them). */
export interface OtherSound {
	label: string;
	name: string;
	times: number;
	first_utc_ms: number;
	last_utc_ms: number;
	hours: number[];
	/** Of each hour's, how many have a recording to listen to (the clearest few are kept, for a month). */
	recorded: number[];
}

/** One kind of sound that isn't a bird in one hour: each time it was noted, the clearest first. */
export interface SoundHour {
	label: string;
	name: string;
	local_date: string;
	hour: number;
	times: number;
	items: {
		id: number;
		start_utc_ms: number;
		end_utc_ms: number;
		max_conf: number;
		hits: number;
		clip: { url: string; duration_ms: number | null } | null;
	}[];
}

export interface SpeciesDetail {
	species: { species_id: number; sci_name: string; common_name: string };
	today: string;
	/** Field guides elsewhere, the ones the station chose. */
	links: { key: Guide; label: string; href: string }[];
	/** A sentence or two about the bird from its Wikipedia article, as written there, with whose
	 *  words they are (shown with their credit); null when there are none, or photos are off. */
	about: { text: string; title: string; source: string; source_url: string; license: string; license_url: string } | null;
	stats: {
		first_date: string | null;
		last_date: string | null;
		last_utc_ms: number | null;
		days_heard: number;
		/** Listening days (as Insights counts them) since the station started, and this year. */
		days_listening: number;
		days_listening_year: number;
		/** Days heard only faintly: kept, but not counted. */
		faint_days: number;
		faint_detections: number;
		faint_last: string | null;
		/** Your word on the whole bird, if you've given one: "here" is "Yes, I have this bird", "not_here" is "Never count this bird". */
		verdict: Verdict | null;
		/** A person has said yes: to the bird, or to a recording of it. */
		confirmed: boolean;
		standing: Standing;
		/** Days it was heard clearly and not counted (it was less usual here then), and the last of them. */
		waits_days: number;
		waits_last: string | null;
		first_listening_date: string | null;
		events: number;
		verified_events: number;
		rejected_events: number;
		median_first_song: string | null;
		first_song_vs_sunrise_min: number | null;
		rank_30d: number | null;
		events_today: number;
		visits_today: number;
		night: boolean;
		reviews: { yes: number; no: number; unsure: number };
		/** Recordings of it the station has kept, and the room they take. */
		recordings: number;
		recording_bytes: number;
		recordings_pinned: number;
		/** Every detection of it, counted or not. */
		detections: number;
	};
	presence: Presence | null;
	/** Detections per counted day this year, and the days heard only faintly. */
	calendar: { year: number; days: Record<string, number>; faint: string[] };
	rhythm: number[];
	monthly: Record<string, (number | null)[]>;
	best_recordings: BirdEvent[];
	/** The bird BirdNET may be naming this one in place of, when there is one. */
	like?: SoundAlike | null;
	prefs: BirdPrefs;
	/** null for a bird that counts from the station's score. */
	own_score: OwnScore | null;
	notes: Note[];
	/** null while the station can't say: it has no place set, or the location model doesn't know the bird. */
	likely: LikelyHere | null;
	/** What the station does unless this bird has a rule of its own. */
	station: {
		min_conf: number;
		listening_only: number;
		/** The station doesn't listen for this bird: the location model never expects it here, and
		 *  its owner has neither confirmed it nor put it on a list of their own. */
		never_expected?: boolean;
	};
}

export interface Visit {
	start_utc_ms: number;
	end_utc_ms: number;
	events: number;
	max_conf: number;
	best_event_id: number;
	/** The visit's best event that kept a recording, if any. */
	clip_event_id: number | null;
}

export interface DayJournal {
	local_date: string;
	start_utc_ms: number;
	end_utc_ms: number;
	sun: SunTimes | null;
	summary: { species: number; events: number; visits: number; first_utc_ms: number | null; last_utc_ms: number | null };
	lanes: { species_id: number; sci_name: string; common_name: string; events: number; visits: Visit[] }[];
	/** (`open_meteo`: some of that hour's is theirs, so they are named beside it.) */
	weather: { hour: number; temp_c: number | null; condition_code: number | null; is_day: number | null; wind_ms: number | null; open_meteo?: number }[];
	/** Sounds that aren't birds noted that day, most often first (empty unless the station notes them). */
	sounds: OtherSound[];
	/** Birds heard clearly that day and set aside, because they were unlikely here that week: not in `lanes`. */
	aside: { species_id: number; sci_name: string; common_name: string; detections: number }[];
}

/**
 * A detection Review plays, with its question. "waiting": a bird that was only possible here when
 * it was heard, not counted until someone says yes. "new": a bird new to the list, counted already
 * and offered once to be confirmed. "again": a bird dropped earlier, of which a clearly better
 * recording has come. "spot": a counted detection picked at random, to see how often the station is right.
 */
export interface ReviewItem extends BirdEvent {
	kind: 'waiting' | 'new' | 'again' | 'spot';
	/** Its sound is learned from (Wrennie's own recording, not one that came over). */
	learns?: boolean;
	/** Whether the bird counts already (a question about a bird). */
	counts?: boolean;
	/** On how many days the bird was heard clearly, and from when to when. */
	heard_days?: number;
	first_date?: string | null;
	last_date?: string | null;
	/** Which of the recordings worth playing this one is: "2 of 3". */
	recording?: { n: number; of: number };
	/**
	 * How often people near the station report the bird in the week it was heard, 0 to 100 (not a
	 * chance that it is there); null: the location model doesn't know the bird.
	 */
	likely_then?: number | null;
	/** The bird it may be mixed up with. */
	like?: SoundAlike | null;
}

/** A bird that waits for a yes with nothing lately to play (history from a BirdNET-Pi, mostly). */
export interface WaitingBird {
	species_id: number;
	sci_name: string;
	common_name: string;
	/** Days it was heard clearly on. */
	days: number;
	last_date: string;
	/** Some of it came over from a BirdNET-Pi. */
	imported: boolean;
	/** Recordings of it someone said no to. */
	said_no: number;
}

export interface ReviewQueue {
	/** How many birds Review asks about. */
	total: number;
	/** The first few questions, each a bird with its clearest recording. */
	items: ReviewItem[];
	/** The other birds that wait for a yes: nothing to play of them. */
	others: WaitingBird[];
}

/**
 * What an answer to Review's question came to for the bird: "confirmed" (a yes), "unsure" (nothing
 * changes, and it isn't asked again), "next" (that recording is dropped, the next clearest is
 * played) or "dropped" (none is left to play: nothing of the bird counts for now).
 */
export interface QuestionOutcome {
	species_id: number;
	outcome: 'confirmed' | 'unsure' | 'next' | 'dropped';
	/** Whether the bird counted before the answer. */
	counted: boolean;
	/** On how many days the bird counts now. */
	days?: number;
}

/** The answers given about one bird, in a line (Review → Your answers). */
export interface AnsweredBird {
	species_id: number;
	sci_name: string;
	common_name: string;
	/** Recordings said to be it, not to be it, and that couldn't be told. */
	yes: number;
	no: number;
	unsure: number;
	/** The owner's word on the bird itself, if any. */
	verdict: Verdict | null;
	/** The latest day one of those recordings is from. */
	latest: string | null;
	answered_utc_ms: number;
	/** What it all comes to: "never" is a bird left out on its own page. */
	said: 'yes' | 'no' | 'never' | 'unsure';
	/** Dropped in Review: nothing of it counts for now. */
	dropped: boolean;
}

/** A bird heard lately when it was unlikely here: not counted, and not asked about. */
export interface AsideBird {
	species_id: number;
	sci_name: string;
	common_name: string;
	detections: number;
	first_date: string;
	last_date: string;
	/** Its latest detection: what "It was here" says yes to. */
	event_id: number;
	/** The clearest detection of it that can be played, if any. */
	play: number | null;
	/** How often people near the station report it then, 0 to 100. */
	likely_then: number;
}

/** A bird nothing counts of since its owner said no to each recording Review played. */
export interface DroppedBird {
	species_id: number;
	sci_name: string;
	common_name: string;
	nos: number;
	at_utc_ms: number;
	/** The answer that set it aside: taken back, Review asks about the bird again. */
	review_id: number | null;
}

export interface SetAside {
	items: AsideBird[];
	dropped: DroppedBird[];
	/** How many days back the list looks, and for how long "It was here" counts the bird. */
	days: number;
	season_days: number;
}

/** Counted detections picked at random to listen to: how many a day (0: none), and those waiting. */
export interface SpotChecks {
	per_day: number;
	waiting: number;
	items: ReviewItem[];
}

/** Why a no: "not_wild" for a recording, a pet bird or the TV, "not_bird" for a dog, a gate or the
 * wind, "other_bird" for a bird nobody could name. */
export type NoReason = 'not_wild' | 'not_bird' | 'other_bird';

/** What was said about a detection: "different" is another bird, named; the rest are why a no. */
export type Said = 'yes' | 'no' | 'unsure' | 'different' | NoReason;

export interface AnsweredItem extends BirdEvent {
	answer: {
		review_id: number;
		said: Said;
		answered_utc_ms: number;
		answered_by: string | null;
		from_birdnet_pi: boolean;
		/** More than one: a whole visit answered together. */
		detections: number;
		/** The bird the model named, when a person said it was another (the item's bird is theirs). */
		heard_as: string | null;
	};
}

export interface AnswersPage {
	items: AnsweredItem[];
	more: boolean;
	several_people: boolean;
	/** With a day: the birds a person confirmed on it. */
	confirmed?: { species_id: number; sci_name: string; common_name: string; detections: number }[];
}

export interface JobState {
	name: string;
	next_run_utc_ms: number | null;
	last_run_utc_ms: number | null;
	last_duration_ms: number | null;
	last_status: 'ok' | 'failed' | 'skipped' | null;
	last_message: string | null;
	runs: number;
	failures: number;
}

export interface Health {
	/** ok: listening; paused: up, and capturing nothing on purpose; idle: never started; waiting: up,
	 * but BirdNET can't run yet; stopped: shut down cleanly; degraded: running but silent. */
	status: 'ok' | 'paused' | 'idle' | 'waiting' | 'stopped' | 'degraded';
	version: string;
	/** Why nothing is captured: paused from the app (until when; null: until someone starts it
	 * again), every microphone and stream turned off, or none set up beside a BirdNET-Pi (whose
	 * microphone Wrennie doesn't take). Null while it listens. */
	pause?: { by: 'pause' | 'sources' | 'none'; until_utc_ms: number | null } | null;
	/** Wrennie started a moment ago, or its microphones did ("Restart listening", the end of a pause), and
	 * it will be listening shortly: no problem, and not "stopped". */
	starting?: boolean;
	/** The update being installed, if one is. */
	updating?: Updating | null;
	engine: null | {
		running: boolean;
		updated_utc_ms: number;
		inference_ms: number | null;
		started_utc_ms: number;
		/** What is listening. BirdNET+ V3.0 comes whole ('full') or as a 'light' build. */
		model: { name: string; version: string; size?: 'full' | 'light' | null } | null;
		/** While waiting: what BirdNET is missing ('model' files or its 'runtime'), in plain words. */
		waiting?: 'model' | 'runtime';
		message?: string;
		sources: {
			name: string;
			kind: string;
			/** "running"; "starting" (for two minutes at most, then that is an error too); "error"; "stopped". */
			state: string;
			message: string;
			lag_seconds: number;
			dropped_seconds: number;
			restarts: number;
			last_audio_utc_ms: number | null;
			/** For how long it has given nothing but silence, once that is too long to be a quiet yard. */
			silent_minutes?: number | null;
		}[];
		/** Whether new recordings are being kept (not while the disk is short of room). */
		recordings?: { keeping: boolean; free_bytes: number | null };
		/** How many birds the station listens only for, and how many it never counts. */
		rules?: { only: number; never: number };
	};
	database: {
		schema_version: number;
		events: number;
		/** The last counted detection, and its date in the station's time zone. */
		last_event_utc_ms: number | null;
		last_event_local_date: string | null;
		size_bytes: number;
	};
	clips: { count: number; bytes: number };
	disk: {
		total_bytes: number;
		free_bytes: number;
		used_percent: number;
		/** The room the station keeps free, whether there is less than that now, and what it does then. */
		min_free_bytes: number;
		low: boolean;
		/** Short of it only as the old app keeps the disk, which runs the station: nothing is wrong. */
		theirs: boolean;
		when_full: 'stop' | 'thin';
	};
	/** Background work (Insights snapshots, database upkeep): whether a runner is on it, and each job's last run. */
	jobs: { running: boolean; items: JobState[] };
	/** Only in the short answer given before signing in. */
	setup_needed?: boolean;
}

/** Comings and goings from Insights → Migration: arrivals in the last 30 days, birds leaving or gone. */
export interface Movement {
	arrivals: {
		species_id: number;
		sci_name: string;
		common_name: string;
		date: string;
		first_ever: boolean;
		faint_before?: boolean;
		away_days: number | null;
	}[];
	leaving: { species_id: number; sci_name: string; common_name: string; last_year_last_day: string }[];
	departed: { species_id: number; sci_name: string; common_name: string; last_heard: string; silent_days: number; departed: boolean }[];
}

export interface StationSettings {
	station_name: string;
	location: { latitude: number | null; longitude: number | null; timezone: string };
	detection: {
		model: string;
		/** BirdNET+ V3.0 whole, or its light build for a small computer. */
		model_size: 'full' | 'light';
		min_conf: number;
		/** What it takes to count: this many windows at `min_conf`, or one at `single_hit_conf`. */
		min_hits: number;
		single_hit_conf: number;
		hop_seconds: number;
		/** The two lines of “Which birds count”, on the location model's scale (0 to 1): from the first a
		 *  new bird counts by itself (1: never), under the second a bird is set aside (0: none is). */
		counts_from: number;
		aside_under: number;
		privacy_threshold: number;
		language: string;
	};
	sources: { name: string; kind: string; enabled: boolean }[];
	storage: { clip_codec: string };
	live_audio: boolean;
	photos: boolean;
	weather: boolean;
	/** Where the old BirdNET-Pi app is, when Wrennie runs beside it. */
	classic_url?: string | null;
	appearance: StationAppearance;
}

/** Everything an admin can change (GET/PUT /api/v2/settings). Passwords only say whether one is set. */
export interface AdminSettings {
	revision: number;
	station_name: string;
	location: { latitude: number | null; longitude: number | null; timezone: string };
	detection: {
		model: 'birdnet-3.0' | 'fake';
		/** BirdNET+ V3.0 whole, or cut down for a computer that can't keep up. */
		model_size: 'full' | 'light';
		min_conf: number;
		hop_seconds: number;
		/** Whether a bird that two microphones or streams hear at once is one detection. */
		count_together: boolean;
		gap_seconds: number;
		min_hits: number;
		single_hit_conf: number;
		privacy_threshold: number;
		counts_from: number;
		aside_under: number;
		/** Nothing is detected or recorded of a bird the location model never expects here
		 *  (where the station sets unlikely birds aside at all: `aside_under` above 0). */
		leave_out_absent: boolean;
		slope: number;
		language: string;
		threads: number | null;
		/** Note sounds that aren't birds in a log of their own. */
		other_sounds: boolean;
	};
	/** Which birds anyone is told about: every bird, or only the ones on the list. */
	alerts: { birds: 'all' | 'listed' };
	/** How many counted detections the station picks each day as spot checks (0: none). */
	review: { spot_checks: number };
	/** The station's own sensors, read from Home Assistant. The token is only ever sent, never shown. */
	home_assistant: { url: string; temperature: string; weather: string; token_set?: boolean; token?: string | null };
	/** Where people open the station, for the links in alerts. */
	web_address: string | null;
	/** What the station adds to its front page. The camera's password is only ever sent: null keeps
	 * the one saved, "" forgets it. */
	front_page: {
		note: string;
		picture: 'none' | 'upload' | 'camera';
		camera_url: string;
		caption: string;
		camera_username?: string | null;
		camera_password?: string | null;
		camera_password_set?: boolean;
	};
	/** What the station means by a visit, a return and a rarity. */
	counting: { visit_gap_minutes: number; back_after_days: number; rare_days: number };
	sources: SourceSetting[];
	storage: {
		clip_codec: 'opus' | 'flac' | 'wav';
		backup_secrets: boolean;
		tidy: boolean;
		keep_all_days: number;
		keep_best: number;
		min_free_gb: number;
		/** How long each kept recording is, in seconds (3 to 15). */
		clip_seconds: number;
		/** With less free space than min_free_gb: stop keeping new recordings, or thin old ones. */
		when_full: 'stop' | 'thin';
		/** At most this many recordings of any one bird; null for no limit. */
		max_per_bird: number | null;
	};
	appearance: StationAppearance;
	model_dir: string | null;
	live_audio: boolean;
	photos: boolean;
	weather: boolean;
	demo: boolean;
	/** Listening on hold from the Station page: until when (null: until someone starts it again). */
	pause: { until_utc_ms: number | null } | null;
	/** Whether the station looks for a newer Wrennie each day, and installs one by itself at night. */
	updates: { check: boolean; automatic: boolean };
	/** Write down how the station does things as well as what it does (Station → Logs). */
	detailed_logs: boolean;
	/** The revision the listening engine reported running with (null: it hasn't run since). */
	applied_revision: number | null;
}

export interface SourceSetting {
	name: string;
	kind: 'alsa' | 'stream';
	device: string;
	url: string;
	enabled: boolean;
	/** How many seconds a stream runs behind real time. */
	delay_s: number;
	/** Which side of a stereo input to listen to: both mixed, or only the left or the right. */
	channel: 'mix' | 'left' | 'right';
	username: string | null;
	/** Sent back as null (keep the stored one), "" (clear it) or a new password. */
	password?: string | null;
	password_set?: boolean;
}

export interface SaveResult {
	revision: number;
	effects: { key: string; text: string }[];
	settings: AdminSettings;
}

export interface SourceProbe {
	ok: boolean;
	seconds: number;
	level_db: number | null;
	peak_db: number | null;
	message: string;
	/** What the capture tool said, when ``message`` puts it in other words. */
	detail?: string | null;
}

/** One thing BirdNET-Pi had, and what Wrennie would do about it. */
export interface MovingProposal {
	key: string;
	group: string;
	title: string;
	/** What BirdNET-Pi had. */
	old: string;
	/** What Wrennie would set (or has; or, for something not brought over, why not). */
	new: string;
	/** "change": would change something here; "same": already so; "left": not brought over. */
	kind: 'change' | 'same' | 'left';
	note: string;
	href: string;
	/** What the station has now (for a change, where that can be said in a word or two). */
	here: string;
	/** Whether a change starts ticked: not one BirdNET-Pi only had by default, nor one both would send while it runs beside. */
	ticked: boolean;
}

/** Something that was ticked but couldn't be brought over, and why. */
export interface MovingFailure {
	key: string;
	title: string;
	why: string;
}

/** The address other apps play the microphone from: whether there is one (never its key). */
export interface ListeningAddress {
	on: boolean;
	created_utc_ms: number | null;
	/** Whether the station can make MP3 at all. */
	available: boolean;
	/** Whether listening in is turned on (Settings → Listening). */
	listening_allowed: boolean;
	listeners: number;
	limit: number;
}

export interface LiveInfo {
	available: boolean;
	/** Why live audio is unavailable: turned off, web server running apart from the engine, or still starting. */
	reason: 'off' | 'separate' | 'starting' | 'not_shared' | null;
	sources: { index: number; name: string; rate: number }[];
}

/** What the station's admins chose for everyone (Settings → Appearance & units); null follows each device. */
/** One person's aids for hearing recordings: they change only what that person hears. */
export interface ListeningAids {
	/** Semitones lower, at the same speed (0: as it was; -12: an octave lower). */
	pitch: number;
	boost_db: number;
	low_cut_hz: number;
	high_cut_hz: number;
}

export interface StationAppearance {
	theme: 'light' | 'dark' | null;
	temperature: 'c' | 'f' | null;
	wind: 'mph' | 'kmh' | 'ms' | null;
	clock: '12' | '24' | null;
	numbers: 'point' | 'comma' | 'space' | null;
	/** The field guides each bird's page links to. */
	guides: Guide[];
}

/** A field guide elsewhere that a bird's page can link to. */
export type Guide = 'allaboutbirds' | 'wikipedia' | 'xenocanto';
export const GUIDES: Guide[] = ['allaboutbirds', 'wikipedia', 'xenocanto'];

/** What one person chose for themselves; a missing choice follows the station's. */
export interface Preferences {
	theme?: 'auto' | 'light' | 'dark';
	temperature?: 'c' | 'f';
	wind?: 'mph' | 'kmh' | 'ms';
	clock?: '12' | '24';
	numbers?: 'point' | 'comma' | 'space';
	listening?: ListeningAids;
}

export interface AppearanceInfo {
	prefs: Preferences;
	station: StationAppearance;
	/** How the station itself writes times and numbers (in alerts), like "clock=12;numbers=point;…". */
	usual: string;
	/** The customs of the station's place, which it follows for whatever is left automatic. */
	place: string;
}

export type Role = 'admin' | 'member' | 'viewer';
export type Level = 'public' | 'guest' | 'viewer' | 'member' | 'admin';

/** Who you are to the station (from /api/v2/auth/me). */
export interface Me {
	kind: 'anonymous' | 'user' | 'guest' | 'token';
	role: Role | null;
	level: Level;
	can_listen?: boolean;
	user?: { id: number; name: string; display_name: string };
	csrf: string | null;
	/** The station has no accounts yet: it needs setting up, with the setup code. */
	setup_needed: boolean;
	/** The Maple Lane demo, which has its own account. */
	demo: boolean;
	station: string;
	/** For admins: whether the setup wizard has been seen through. */
	setup_finished?: boolean;
	/** Wrennie runs the station in place of the BirdNET-Pi on its computer (known before there is an account, and to admins). */
	moved?: boolean;
	/** For admins of such a station: what came over with it hasn't been shown yet. */
	moved_welcome?: boolean;
	/** What the app on this computer that came before is called: "BirdNET-Pi", or "BirdNET-Pi Enhanced". */
	old_app?: string;
	/** How the app looks and reads: this person's choices and the station's. */
	appearance?: AppearanceInfo;
}

/** Where alerts go (admins). Secrets come back only as ``<name>_set``. */
export type NotifyKind = 'phone' | 'email' | 'apprise' | 'mqtt' | 'webhook' | 'birdweather' | 'monitor';
/** A target's own wording: empty or missing means Wrennie's own. */
export interface AlertWording {
	title?: string;
	body?: string;
	many_title?: string;
	many_line?: string;
}
/** What a place that gets alerts chooses for itself (kept in its `config`). */
export interface AlertChoices extends AlertWording {
	/** The same bird again at most this often, in minutes (0: every visit). */
	gap_minutes?: number;
	/** A message for each bird, never several in one (for automations that read one a message). */
	one_per_bird?: boolean;
	/** Send the bird's photo along. */
	photo?: boolean;
	/** Also hear about birds the location filter holds back, to listen and confirm. */
	possible?: boolean;
	/** An uptime monitor: how often it is told the station is listening. */
	every_minutes?: number;
}
export interface NotifyListing {
	items: NotifyTarget[];
	available: Record<NotifyKind, boolean>;
	/** How many browsers get alerts as pop-ups (all of them are one target, of the kind "push"). */
	devices: number;
	location_set: boolean;
	/** What a message can say, for writing one's own. */
	placeholders: { name: string; text: string }[];
	defaults: { gap_minutes: number; every_minutes: number };
	photos: boolean;
	web_address: string | null;
}
/** How an alert would read in some wording: for one bird, and for a few at once. */
export interface AlertPreview {
	one: { title: string; body: string };
	several: { title: string; body: string };
	/** Placeholders Wrennie doesn't know (they'd be sent as written). */
	unknown: string[];
	bird: string;
	/** Whether the station knows its web address (links are empty without one). */
	link: boolean;
}
export interface AlertBirds {
	mode: 'all' | 'listed';
	never: RuleBird[];
	listed: RuleBird[];
}
export type NotifyLevel = 'reports' | 'unusual' | 'firsts' | 'everything';
export interface NotifyTarget {
	id: number;
	kind: NotifyKind | 'push';
	name: string;
	enabled: boolean;
	level: NotifyLevel;
	daily_summary: boolean;
	weekly_report: boolean;
	quiet_from: string | null;
	quiet_to: string | null;
	config: Record<string, unknown>;
	failures: number;
	failing_since_utc_ms: number | null;
	paused_until_utc_ms: number | null;
	last_error: string | null;
	last_sent_utc_ms: number | null;
	created_utc_ms: number;
	/** False when the station doesn't have the password or address it needs (a backup without them was restored). */
	set_up: boolean;
	url_set?: boolean;
	signing_key_set?: boolean;
	urls_set?: boolean;
	password_set?: boolean;
	token_set?: boolean;
}
export interface NotifyTargetIn {
	kind: NotifyKind;
	name: string;
	/** What isn't chosen when a place is added starts as the other places have it. */
	level?: NotifyLevel;
	daily_summary?: boolean;
	weekly_report?: boolean;
	quiet_from?: string | null;
	quiet_to?: string | null;
	config: Record<string, unknown>;
	secret: Record<string, unknown>;
	/** Send it a test at once, and keep it only if that goes (what went wrong is the error otherwise). */
	test?: boolean;
}
/** What a phone needs to turn alerts on: a code of its own, the station's public key, and where at home it finds the station. */
export interface PhoneCode {
	code: string;
	key: string;
	home: string | null;
}
export interface PhoneState {
	state: 'waiting' | 'trying' | 'failed' | 'done' | 'gone';
	message: string | null;
	target_id: number | null;
}
/** What the phone answered: which one it is, its address at its own alert service, and two keys to lock alerts with. */
export interface PhoneAnswer {
	name: string;
	push: { endpoint: string; p256dh: string; auth: string };
}
export interface SentAlert {
	id: number;
	kind: 'news' | 'summary' | 'weekly' | 'upload' | 'test';
	status: 'pending' | 'sending' | 'sent' | 'failed' | 'expired' | 'skipped';
	attempts: number;
	created_utc_ms: number;
	sent_utc_ms: number | null;
	error: string | null;
	about: string | null;
	news: string | null;
	target: string;
	target_kind: string;
}

/** A backup of the station (admins). */
export interface BackupItem {
	name: string;
	reason: 'daily' | 'weekly' | 'update' | 'migration' | 'manual' | 'restore';
	created_utc_ms: number;
	bytes: number;
	/** Whether it contains the station's passwords (null: it doesn't say). */
	passwords: boolean | null;
}
export interface Backups {
	items: BackupItem[];
	free_bytes: number;
	secrets: boolean;
	task: { running: boolean; name?: string | null; error?: string | null };
	/** What is restored when Wrennie next starts: a backup's name, "full" (the staged full backup), or nothing. */
	restore_pending: string | null;
	/** What the staged full backup holds, when that is what is waiting. */
	restore_full: StagedBackup | null;
	/** A backup that was sent and checked out, while nobody has said whether to restore it. */
	restore_offered: StagedBackup | null;
	/** The restore that couldn't be done when Wrennie last started, and why: the station is as it was. */
	restore_problem: { name: string; message: string | null; at_utc_ms: number | null } | null;
	/** About how large a full backup, recordings and all, would be; and the recordings that only play from a
	 * BirdNET-Pi's own folder, which it leaves out. */
	full: {
		bytes: number;
		recordings: number;
		linked: number;
		linked_bytes: number;
		/** Whether someone is downloading one right now. Starting over waits for it. */
		downloading: boolean;
	};
}

/** A backup that was sent to the station and checked out. ``created`` is YYYYMMDD-HHMMSS, in UTC. */
export interface StagedBackup {
	kind: 'full' | 'backup';
	/** Which uploaded backup this is: sent back with the decision about it, so that it is about no other. */
	offer_id?: string;
	name?: string;
	created: string | null;
	station?: string | null;
	recordings?: number;
	/** Recordings its detections had that it doesn't hold whole. */
	missing?: number;
	/** Recordings it holds that are empty, or shorter than they were when they were saved. */
	damaged?: number;
	/** Recordings that were only linked from a BirdNET-Pi's own folder, and aren't on this station. */
	linked?: number;
	bytes?: number;
	secrets?: boolean;
}
/** What tidying old recordings would remove now. */
export interface TidyPreview {
	enabled: boolean;
	keep_all_days: number;
	keep_best: number;
	min_free_gb: number;
	remove_count: number;
	remove_bytes: number;
	free_bytes: number;
	/** Less free space than asked for, right now. */
	low: boolean;
	/** ...and still, even after everything here was removed. */
	short: boolean;
	max_per_bird: number | null;
	when_full: 'stop' | 'thin';
	/** What tidying (old), the limit per bird and making room would each remove. */
	parts: Record<'old' | 'limit' | 'room', { count: number; bytes: number }>;
}

/** A bird's photo and its credit (from Wikipedia and Wikimedia Commons). */
export interface PhotoCredit {
	id: number;
	/** Changes when the picture does. */
	v: number;
	title: string;
	source_url: string;
	author: string;
	license: string;
	license_url: string | null;
	width: number;
	height: number;
}

/** The recording marked "No bird at all" that a labelled one is most like. */
export type SoundLike = Pick<BirdEvent, 'id' | 'sci_name' | 'common_name' | 'local_date' | 'start_utc_ms'>;

/** What the sound check made of one detection. */
export interface SoundFound {
	/** It might not be a bird. */
	label: boolean;
	/** "a dog" (null: like a recording its owner said wasn't a bird). */
	sounds_like: string | null;
	/** Which of the two said so: BirdNET itself, or its owner's own answers. */
	reasons: { part: 'birdnet' | 'alike'; score: number | null; sound?: string | null; to?: number; like?: SoundLike | null }[];
	/** How many recordings of this bird someone said yes to, to hold it against. */
	real: number;
	bird: number;
}

/** A recording to mark by ear: a bird, or not. */
export interface SoundItem extends BirdEvent {
	/** Other birds BirdNET heard in it, for saying which it was. */
	others: { sci_name: string; common_name: string; score: number }[];
	check: SoundFound | null;
}

/** Of the recordings marked: how many that weren't a bird were found out, and how many birds taken for something else. */
export interface SoundTally {
	caught: number;
	lost: number;
}

export interface SoundResults {
	marked: number;
	birds: number;
	noises: number;
	unsure: number;
	wanted: number;
	/** There are answers enough for it to know sounds like them. */
	learning: boolean;
	learn_from: number;
	parts: Record<'birdnet' | 'alike' | 'together', SoundTally>;
	/** Birds that were only ever "No bird at all" (``noes`` times): none real to hold others against. */
	without_a_yes: { species_id: number; sci_name: string; common_name: string; noes: number }[];
	lost: SoundItem[];
	missed: SoundItem[];
}

/** The sound check (admins): detections that might not be a bird, labelled and nothing more. */
export interface SoundCheck {
	available: boolean;
	why: string | null;
	on: boolean;
	running: { done: number; total: number; started_utc_ms: number; updated_utc_ms: number } | null;
	waiting: number;
	/** A run was asked for, and hasn't started yet. */
	asked: boolean;
	error: string | null;
	/** Seconds a recording, and the most memory it needed, in the last run. */
	took: { birdnet_s: number | null; birdnet_mb: number | null; at_utc_ms: number | null };
	checked: number;
	labelled: number;
	labelled_counting: number;
	/** How many to mark, and how many are left that nobody has answered. */
	wanted: number;
	left: number;
}

/** BirdNET's files on the station, and fetching them (admins). */
export interface ModelFiles {
	model: 'birdnet-3.0' | 'fake';
	/** Which build of BirdNET+ V3.0 the station listens with (null for another model). */
	size: 'full' | 'light' | null;
	/** There is a BirdNET-Pi on this computer (whose owner is told this is still BirdNET). */
	beside: boolean;
	ready: boolean;
	files: { path: string; size: number; state: 'ready' | 'unchecked' | 'wrong' | 'missing' }[];
	total_bytes: number;
	download_bytes: number;
	/** Whether the software that runs BirdNET is installed. */
	runtime: boolean;
	origin: string;
	license: string;
	makers: string;
	install: {
		running: boolean;
		done_bytes?: number;
		total_bytes?: number;
		file?: string | null;
		error?: string | null;
		finished_utc_ms?: number | null;
	};
}

/** Bringing something of a BirdNET-Pi station's in (admins): what it heard, or copies of its recordings. */
export interface HistoryImport {
	running: boolean;
	/** What is being brought in: its history, or copies of the recordings that play from its folder. */
	what?: 'history' | 'recordings';
	phase?: 'starting' | 'reading' | 'extras' | 'summaries' | 'keeping' | 'done' | 'failed';
	done?: number;
	total?: number;
	message?: string | null;
	error?: string | null;
	/** How it went: the first group for history, the second for copies of recordings. */
	report?: {
		detections?: number;
		events?: number;
		confirmed?: number;
		unconfirmed?: number;
		/** Birds new to the station, and birds among what was brought in. */
		species?: number;
		kinds?: number;
		reviews?: number;
		favorites?: number;
		notes?: number;
		weather_hours?: number;
		already_imported?: number;
		both_heard?: number;
		clips_linked?: number;
		clips_missing?: number;
		seconds?: number;
		kept?: number;
		bytes?: number;
		missing?: number;
		no_room?: number;
		/** What may need putting right (a time zone that looks wrong, birds' own scores to set), in words. */
		warnings?: string[];
		/** What else is worth knowing of how it came over (the zone it was read in, how Wrennie counts it), in words. */
		remarks?: string[];
	} | null;
	started_utc_ms?: number;
	finished_utc_ms?: number | null;
}

/** What a BirdNET-Pi backup held, once it has all arrived. */
export interface BirdNetPiBackup {
	/** The import of its history, under way; null when the backup had no birds.db. */
	history: HistoryImport | null;
	detections: number | null;
	/** Recordings kept for the import to take in, and those there wasn't room for. */
	recordings: number;
	no_room: number;
	/** Its settings files, by the names BirdNET-Pi gives them, as text: to be looked through. */
	files: Record<string, string>;
}

/** A BirdNET-Pi on the same computer as the station: what of it can be read from here. */
export interface BirdNetPiBeside {
	found: boolean;
	history: boolean;
	/** Its settings files that can be read. */
	settings: string[];
	recordings: boolean;
	/** Recordings that play from BirdNET-Pi's own folder (they go when it does, unless copies are kept). */
	linked: { count: number; bytes: number };
	free_bytes: number;
}

/** One of BirdNET-Pi's settings, as it was said when they were brought over by themselves. */
export type MovedSetting = Pick<MovingProposal, 'key' | 'group' | 'title' | 'old' | 'new' | 'note' | 'href' | 'here'>;

/** What changed in one version of Wrennie, for whoever uses the station. */
export interface WhatsNewNote {
	version: string;
	/** The day it was released, where the notes say. */
	date: string;
	headline: string;
	/** ``link`` is what the way to it is called ("Open Insights"). */
	changes: { title: string; text: string; href?: string; link?: string }[];
}

/** What's new: ``unread`` is what this person hasn't been told since a new version was installed. */
export interface WhatsNewInfo {
	version: string;
	unread: WhatsNewNote[];
	/** Wrennie is new to this person, who set the station up: ``unread`` is all it has to offer. */
	first?: boolean;
	notes: WhatsNewNote[];
}

/** The tip about a bird that is often wrong: give just that bird a higher score. */
export interface ScoreTipInfo {
	/** It is time to give it to this person. */
	show: boolean;
	/** The station's own score is under the one it suggests. */
	useful: boolean;
	/** The score every bird counts from here. */
	score: number;
	raise_to: number;
	/** If that isn't enough. */
	firmer: number;
	/** The birds someone here has lately said no to a few times, the most often first. */
	birds: { species_id: number; sci_name: string; common_name: string; wrong: number }[];
}

/** What has come over from the BirdNET-Pi on this computer, for a station that has moved. */
export interface MovedState {
	beside: boolean;
	/** What that app is called: "BirdNET-Pi", or "BirdNET-Pi Enhanced". */
	name: string;
	/** Wrennie runs the station, with BirdNET-Pi stopped. */
	moved: boolean;
	/** Its history here, in numbers (null when none has come). */
	history: {
		detections: number;
		visits: number;
		birds: number;
		first: string;
		last: string;
		reviews: number;
		named: number;
		favorites: number;
		notes: number;
		pinned: number;
		weather_hours: number;
		weather_own_hours: number;
	} | null;
	/** History is being read in right now. */
	bringing: boolean;
	/** Recordings that play from BirdNET-Pi's own folder. */
	recordings: { count: number; bytes: number };
	/** What Wrennie listens to that is its own. */
	listening: string[];
	model: 'birdnet-3.0' | 'fake';
	model_ready: boolean;
	port_80: boolean;
	/** What became of each of its settings, once they were brought over (null until then). */
	settled: {
		at_utc_ms: number;
		/** As BirdNET-Pi had them: taken then, or so already. */
		brought: MovedSetting[];
		/** Not changed: what BirdNET-Pi only had by default, for its owner to choose. */
		yours: MovedSetting[];
		/** Not brought over: ``new`` says why, ``href`` where it is set here. */
		left: MovedSetting[];
		failed: (MovedSetting & { why: string })[];
	} | null;
}

/** Where the station stands with the BirdNET-Pi on its computer: beside it, or in its place. */
export interface SwitchState {
	/** There is a BirdNET-Pi on this computer. */
	beside: boolean;
	/** The station was set up by the installer, so it can be asked to take over (and to go back). */
	available: boolean;
	/** Wrennie has taken BirdNET-Pi's place. */
	switched: boolean;
	under_way: boolean;
	doing: 'over' | 'back' | null;
	/** The microphones on the computer, by the names their makers gave them. */
	microphones: { device: string; name: string }[];
	/** What Wrennie already listens to that isn't BirdNET-Pi's live stream. */
	own: string[];
	/** The model that names the birds here (BirdNET still, the card says to someone leaving BirdNET-Pi). */
	model: 'birdnet-3.0' | 'fake';
	/** How the last asking went (never one still under way). */
	last: { action: 'over' | 'back' | null; ok: boolean; message?: string; steps?: string[]; at_utc_ms: number } | null;
	/** The port Wrennie's own address ends in. */
	port: number | null;
	/** Wrennie answers at the computer's plain address too, where BirdNET-Pi's pages were. */
	port_80: boolean;
	/** The computer's own name on the home network, like birdnetpi.local. */
	home: string;
}

export interface SignedInSession {
	id: number;
	label: string;
	created_utc_ms: number;
	last_used_utc_ms: number;
	current: boolean;
}

export interface Person {
	id: number;
	name: string;
	display_name: string;
	role: Role;
	disabled: number;
	created_utc_ms?: number;
	password_changed_utc_ms?: number;
}

export interface ShareLink {
	id: number;
	label: string;
	can_listen: number;
	created_utc_ms: number;
	expires_utc_ms: number | null;
	created_by: string | null;
	last_used_utc_ms: number | null;
}

export interface ApiToken {
	id: number;
	label: string;
	scope: 'read' | 'write';
	created_utc_ms: number;
	last_used_utc_ms: number | null;
	user: string;
}

export interface AuditEntry {
	id: number;
	at_utc_ms: number;
	action: string;
	detail: Record<string, unknown>;
	address: string | null;
	who: string | null;
}

/** A recording in the library: its detection, with the file's details. */
/** ``might_not``: the sound check thinks it might not be a bird, and what it sounds like. */
export type Recording = BirdEvent & { clip: Clip; might_not?: { sounds_like: string | null } | null };

export interface RecordingsPage {
	items: Recording[];
	/** Hand back as `cursor` for the next page; null when there are no more. */
	next: string | null;
	/** On the first page: how many recordings match, and the room they take. */
	total?: { recordings: number; bytes: number };
	/** On the first page: every recording the station has. */
	all?: { recordings: number; bytes: number; pinned: number };
	/** The forms a recording can be downloaded in here. */
	formats?: string[];
	/** On the first page: whether the sound check is on. */
	sound_check?: boolean;
}

export interface RecordingBird {
	species_id: number;
	sci_name: string;
	common_name: string;
	recordings: number;
	bytes: number;
	best_conf: number;
	last_utc_ms: number;
	pinned: number;
}

export interface RecordingsQuery {
	species_id?: number;
	from?: string;
	to?: string;
	min_conf?: number;
	pinned?: boolean;
	answer?: 'any' | 'yes' | 'no' | 'waiting' | 'counted' | 'not_bird';
	sort?: 'newest' | 'oldest' | 'clearest';
	cursor?: string;
	limit?: number;
}

/** Everything about one detection (GET /api/v2/detections/{id}). */
export interface DetectionPage {
	event: BirdEvent;
	heard: {
		source: string;
		source_kind: string;
		model: string;
		origin: 'live' | 'file' | 'import' | 'demo';
		seconds: number;
		auto_status: 'confirmed' | 'unconfirmed';
		local_hour: number;
	};
	/** What the model said, when someone has since said it was a different bird. */
	original: { species_id: number; sci_name: string; common_name: string } | null;
	/** The bird's own detection at that moment, which counts in place of this one (moved to the bird by a person). */
	counted_in: { id: number; start_utc_ms: number } | null;
	reviews: {
		id: number;
		verdict: 'yes' | 'no' | 'unsure';
		species_id: number | null;
		common_name: string | null;
		created_utc_ms: number;
		undone: boolean;
		reason: NoReason | null;
		/** It followed an answer given to its whole visit. */
		visit: boolean;
		by: string | null;
		from_birdnet_pi: boolean;
	}[];
	visit: {
		start_utc_ms: number;
		end_utc_ms: number;
		/** The longest gap that still makes one visit, in minutes (the station's setting). */
		gap_minutes: number;
		detections: { id: number; start_utc_ms: number; max_conf: number; status: BirdEvent['status']; clip_url: string | null }[];
	} | null;
	previous_id: number | null;
	next_id: number | null;
	weather: { temp_c: number | null; condition_code: number | null; is_day: number | null; wind_ms: number | null; open_meteo?: number } | null;
	notes: Note[];
	formats: string[];
	/** What the sound check made of it: null when it is off, or hasn't listened to it. */
	sound_check: SoundFound | null;
}

export interface FoundBird {
	species_id: number | null;
	sci_name: string;
	common_name: string;
	/** On the station's list: it counts here. */
	heard_here: boolean;
	/** Heard here at all (a bird heard but not counted is neither on the list nor never heard). */
	detected: boolean;
}

export interface BirdVisit {
	start_utc_ms: number;
	end_utc_ms: number;
	events: number;
	max_conf: number;
	best_event_id: number;
	clip_event_id: number | null;
	clip_url: string | null;
}

export interface DeletedDetection {
	id: number;
	deleted_utc_ms: number;
	species_id: number;
	sci_name: string;
	common_name: string;
	start_utc_ms: number;
	local_date: string;
	max_conf: number;
	status: BirdEvent['status'];
	origin: string;
	deleted_by: string | null;
	clips: number;
	bytes: number;
	days_left: number;
}

/** Recordings deleted on their own (their detections are still there): one bird's, from one deletion. */
export interface DeletedRecordings {
	deleted_utc_ms: number;
	species_id: number;
	sci_name: string;
	common_name: string;
	recordings: number;
	bytes: number;
	deleted_by: string | null;
	days_left: number;
}

export interface RecentlyDeleted {
	items: DeletedDetection[];
	next: string | null;
	recordings: DeletedRecordings[];
	total: { detections: number; recordings: number; bytes: number };
	days: number;
}

/** What the computer under the station is doing (Station → System). Null where it doesn't say. */
export interface SystemInfo {
	hostname: string;
	/** What the computer is, as it says itself: "Raspberry Pi 4 Model B Rev 1.4". */
	machine: string | null;
	os: string;
	kernel: string;
	python: string;
	wrennie: string;
	processors: number | null;
	/** How busy the processors were over the last 1, 5 and 15 minutes (1.0 is one of them kept busy). */
	load: number[] | null;
	memory: { total_bytes: number; available_bytes: number } | null;
	temperature_c: number | null;
	/** A Raspberry Pi's account of its power and heat: what is wrong now, and what has been since it started. */
	power: { now: string[]; since_start: string[] } | null;
	uptime_s: number | null;
	addresses: { interface: string; address: string }[];
	clock: { synced: boolean | null; utc_ms: number };
	platform: string;
	/** The versions as lines of text, to paste when asking for help. */
	versions: string;
	/** Whether the station can restart itself, restart or shut down its computer and set its clock
	 * (set up by the installer), and what came of the last time it was asked. */
	helper: { available: boolean; last: { at_utc_ms: number; action: string | null; ok: boolean; message?: string } | null };
}

/** One thing the check-up looked at. */
export interface CheckItem {
	key: string;
	title: string;
	/** ok · look: worth a look, nothing is lost · problem: needs seeing to · off: not in use. */
	state: 'ok' | 'look' | 'problem' | 'off';
	text: string;
	/** Something one press can put right. */
	fix: { name: string; label: string } | null;
	/** Where the choice is made, when it takes one. */
	link: { href: string; label: string } | null;
}
export interface Checkup {
	checked_utc_ms: number;
	items: CheckItem[];
	counts: Record<CheckItem['state'], number>;
	/** The whole check-up in one line. */
	summary: string;
}

export type LogLevel = 'debug' | 'info' | 'warning' | 'error';
export interface LogLine {
	id: number;
	utc_ms: number;
	level: LogLevel | 'critical';
	/** The part of Wrennie that wrote it. */
	name: string;
	text: string;
}
export interface Logs {
	/** Oldest first. */
	lines: LogLine[];
	detailed: boolean;
	/** Whether older lines are kept in a file too (they are in the download). */
	kept: boolean;
}

/** Updating Wrennie: what runs here, what the last look for a newer version found, and what the station does about one. */
/** An update being installed: the version (null while it isn't known), and whether it is still being
 * put in place beside the one that runs, or runs already and is being checked. */
export interface Updating {
	version: string | null;
	stage: 'installing' | 'finishing';
	/** The computer is a Raspberry Pi (said only to people with an account). */
	pi?: boolean;
}

export interface UpdateState {
	version: string;
	/** Set up by the installer, so it can update itself. */
	installed: boolean;
	requested: boolean;
	/** The update being installed, if one is (as in Health). */
	updating?: Updating | null;
	/** A backup is waiting to be restored when Wrennie restarts: nothing is updated until that is done or canceled. */
	restore_waits: boolean;
	status: {
		state: string;
		version?: string;
		error?: string;
		back_to?: string;
		at_utc_ms?: number;
		/** Why the station went back: "sound" when the new version got none (else it didn't start properly). */
		why?: 'sound';
		/** The old version got no sound either, so it wasn't the update. It is tried again. */
		old_too?: boolean;
	} | null;
	latest: {
		version?: string | null;
		published?: string | null;
		url?: string | null;
		checked_utc_ms?: number;
		/** Why the last look didn't work, in plain words. */
		error?: string | null;
		/** The look worked, and no release of Wrennie is out: nothing newer to have. */
		none_out?: boolean;
		/** When the looks began to fail (null once one works). */
		failing_since_utc_ms?: number | null;
		/** Whether that version is newer than the one running. */
		available: boolean;
	};
	check: boolean;
	automatic: boolean;
	/** The newest version was tried here and didn't work, so it isn't installed again on its own. */
	failed_here?: boolean;
	/** The newest version came out less than a day ago, so it isn't installed automatically yet. */
	held?: boolean;
}

/** What starting over would remove (and, afterwards, what it did). */
/** A sound card that can record, as the station's computer lists it. */
export interface Microphone {
	device: string;
	name: string;
}

export interface StartOver {
	detections: number;
	/** The station's own recordings of birds, and of other sounds. */
	recordings: number;
	other_recordings: number;
	/** Recordings that only play from a BirdNET-Pi's own folder: those files stay. */
	linked: number;
	/** What waits in Recently deleted. */
	deleted: number;
	answers: number;
	days: number;
	bytes: number;
	/** Of an answer to starting over: the space of the files the disk wouldn't let go of. */
	stuck_bytes?: number;
}

export class ApiError extends Error {
	constructor(
		public status: number,
		message: string,
		/** The whole answer, when it had more to say (field errors, the newer settings). */
		public body: Record<string, unknown> | null = null
	) {
		super(message);
	}
}

/**
 * How requests learn the session's CSRF token, and what happens when the station says "sign in"
 * (set by lib/auth.svelte.ts, which knows who is signed in); and how this person reads times and
 * numbers (set by lib/prefs.svelte.ts), which the station uses for the sentences it writes.
 */
export const session: { csrf: () => string | null; signedOut: () => void; formats: () => string | null } = {
	csrf: () => null,
	signedOut: () => {},
	formats: () => null
};

/**
 * The station gave no answer at all: it's off, restarting, or out of this device's reach. (Not an
 * ApiError, which is the station answering "no": pages that word their own "that didn't save" for
 * anything else keep doing so.)
 */
export class NoAnswer extends Error {
	constructor() {
		super(connectivity.restarting ? connectivity.restarting.what.replace(/\.$/, '') : 'The station isn’t answering right now');
		this.name = 'NoAnswer';
	}
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const method = (init?.method ?? 'GET').toUpperCase();
	const csrf = method === 'GET' ? null : session.csrf();
	const formats = session.formats();
	let res: Response;
	try {
		res = await fetch(path, {
			...init,
			headers: {
				Accept: 'application/json',
				...(init?.body ? { 'Content-Type': 'application/json' } : {}),
				...(csrf ? { 'X-CSRF-Token': csrf } : {}),
				...(formats ? { 'X-Wrennie-Formats': formats } : {})
			}
		});
	} catch (e) {
		if (e instanceof DOMException && e.name === 'AbortError') throw e;
		// No answer at all (a browser calls it "Failed to fetch"): say what that means, and let the
		// app's banner say it too and watch for the station answering again.
		connectivity.unanswered();
		throw new NoAnswer();
	}
	connectivity.saw(res);
	if (connectivity.gateway(res)) throw new NoAnswer();
	if (res.status === 401 && !path.startsWith('/api/v2/auth/')) session.signedOut();
	if (!res.ok) {
		let detail = res.statusText;
		let body: Record<string, unknown> | null = null;
		try {
			body = await res.json();
			detail = typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail);
		} catch {
			/* not JSON */
		}
		throw new ApiError(res.status, detail, body);
	}
	return (await res.json()) as T;
}

/** A unique ID so a retried review is recorded once. Works over plain http, unlike crypto.randomUUID. */
export function requestId(): string {
	const bytes = crypto.getRandomValues(new Uint8Array(16));
	return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: 'POST', body: JSON.stringify(body) });
const put = <T>(path: string, body: unknown) => request<T>(path, { method: 'PUT', body: JSON.stringify(body) });
const patch = <T>(path: string, body: unknown) => request<T>(path, { method: 'PATCH', body: JSON.stringify(body) });
const del = <T>(path: string) => request<T>(path, { method: 'DELETE' });

export const api = {
	// Signing in and out
	me: () => request<Me>('/api/v2/auth/me'),
	login: (name: string, password: string) => post<Me>('/api/v2/auth/login', { name, password }),
	logout: () => post<{ signed_out: boolean }>('/api/v2/auth/logout', {}),
	setup: (body: { code: string; name: string; display_name?: string; password: string }) => post<Me>('/api/v2/auth/setup', body),
	openShareLink: (token: string) => post<Me>('/api/v2/auth/share', { token }),
	changePassword: (current: string, next: string) => post<{ changed: boolean }>('/api/v2/auth/password', { current, new: next }),
	mySessions: () => request<{ items: SignedInSession[] }>('/api/v2/auth/sessions'),
	endSession: (id: number) => del<{ ended: number }>(`/api/v2/auth/sessions/${id}`),
	myPrefs: () => request<AppearanceInfo>('/api/v2/me/prefs'),
	/** Keep your own choices (theme, units, clock, numbers) with your account. */
	savePrefs: (prefs: Preferences) => request<AppearanceInfo>('/api/v2/me/prefs', { method: 'PUT', body: JSON.stringify({ prefs }) }),
	/** What changed in Wrennie since you were last told, and every version's notes. */
	whatsNew: () => request<WhatsNewInfo>('/api/v2/me/whatsnew'),
	/** You have read it: it isn't shown again until another version is installed. */
	sawWhatsNew: () => post<WhatsNewInfo>('/api/v2/me/whatsnew/seen', {}),
	scoreTip: () => request<ScoreTipInfo>('/api/v2/me/score-tip'),
	/** You have read it, and the birds it named. */
	sawScoreTip: (birds: number[]) => post<{ seen: boolean }>('/api/v2/me/score-tip/seen', { birds }),
	// People, share links and tokens (admins)
	people: () => request<{ items: Person[]; you: number | null }>('/api/v2/people'),
	addPerson: (body: { name: string; display_name?: string; role: Role; password: string }) => post<Person>('/api/v2/people', body),
	changePerson: (id: number, body: { display_name?: string; role?: Role; disabled?: boolean; password?: string }) =>
		patch<Person>(`/api/v2/people/${id}`, body),
	removePerson: (id: number) => del<{ removed: number }>(`/api/v2/people/${id}`),
	shareLinks: () => request<{ items: ShareLink[] }>('/api/v2/share-links'),
	addShareLink: (body: { label: string; can_listen: boolean; expires_days?: number }) =>
		post<{ id: number; path: string; expires_utc_ms: number | null }>('/api/v2/share-links', body),
	removeShareLink: (id: number) => del<{ removed: number }>(`/api/v2/share-links/${id}`),
	tokens: () => request<{ items: ApiToken[] }>('/api/v2/tokens'),
	addToken: (body: { label: string; scope: 'read' | 'write' }) => post<{ id: number; token: string }>('/api/v2/tokens', body),
	removeToken: (id: number) => del<{ removed: number }>(`/api/v2/tokens/${id}`),
	audit: (limit = 100) => request<{ items: AuditEntry[] }>(`/api/v2/audit?limit=${limit}`),

	station: () => request<Station>('/api/v2/station'),
	now: () => request<NowSummary>('/api/v2/now'),
	species: (sort: 'recent' | 'count' | 'name' = 'recent') => request<SpeciesList>(`/api/v2/species?sort=${sort}`),
	speciesDetail: (id: number) => request<SpeciesDetail>(`/api/v2/species/${id}`),
	birdsHeard: (period: BirdsPeriod) => request<BirdsHeard>(`/api/v2/birds/heard?period=${period}`),
	/** `rule`, `min_conf` (null: the station's own score) and `score_past` are for admins. */
	setPrefs: (id: number, prefs: { favorite?: boolean; alerts?: AlertMode; rule?: BirdRule; min_conf?: number | null; score_past?: boolean }) =>
		post<BirdPrefs & { changed: Partial<Resettled> }>(`/api/v2/species/${id}/prefs`, prefs),
	// Which birds count (admins)
	rules: () => request<Rules>('/api/v2/rules'),
	/** Give any bird BirdNET knows a rule or its own score, by scientific name ("auto" and null take them back). */
	setRule: (sci_name: string, change: { rule?: BirdRule; min_conf?: number | null }) => post<BirdPrefs>('/api/v2/rules', { sci_name, ...change }),
	expected: () => request<ExpectedBirds>('/api/v2/expected'),
	/** Delete a bird's recordings (its pinned ones and its detections stay), or everything heard of it. */
	deleteBird: (id: number, what: 'recordings' | 'everything') =>
		post<{ deleted: number; deleted_utc_ms: number; days: number; what: 'recordings' | 'everything'; bytes?: number }>(`/api/v2/species/${id}/delete`, { what }),
	addNote: (id: number, body: string, local_date?: string) => post<Note>(`/api/v2/species/${id}/notes`, { body, local_date }),
	deleteNote: (noteId: number) => del<{ deleted: number }>(`/api/v2/notes/${noteId}`),
	day: (date: string) => request<DayJournal>(`/api/v2/days/${date}`),
	event: (id: number) => request<BirdEvent>(`/api/v2/events/${id}`),
	/** Newest first by when they were heard; `feed` keeps counted ones and unconfirmed ones you can play. */
	events: (
		params: {
			species_id?: number;
			date?: string;
			feed?: boolean;
			/** Only detections that count. */
			counted?: boolean;
			/** Only detections that don't: heard faintly, not expected here, doubted, or answered no. */
			held?: boolean;
			/** Heard between these two moments (both included): a visit's detections. */
			from_ms?: number;
			to_ms?: number;
			before_ms?: number;
			before_id?: number;
			limit?: number;
		} = {}
	) => {
		const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]));
		return request<{ items: BirdEvent[]; next_before_id: number | null; next_before_ms: number | null }>(`/api/v2/events?${q}`);
	},
	movement: () => request<Movement>('/api/v2/movement'),
	// Recordings, and the detections they belong to
	recordings: (params: RecordingsQuery = {}) => {
		const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== false && v !== '').map(([k, v]) => [k, String(v)]));
		return request<RecordingsPage>(`/api/v2/recordings?${q}`);
	},
	recordingBirds: () => request<{ items: RecordingBird[]; all: { recordings: number; bytes: number; pinned: number } }>('/api/v2/recordings/birds'),
	recordingDays: (before?: string) =>
		request<{ items: { local_date: string; recordings: number; species: number }[]; next: string | null }>(`/api/v2/recordings/days${before ? `?before=${before}` : ''}`),
	detection: (id: number) => request<DetectionPage>(`/api/v2/detections/${id}`),
	birdVisits: (id: number) => request<{ items: BirdVisit[]; days: number; gap_minutes: number }>(`/api/v2/species/${id}/visits`),
	pinRecordings: (ids: number[], pinned: boolean) => post<{ changed: number; pinned: boolean }>('/api/v2/recordings/pin', { ids, pinned }),
	searchBirds: (q: string) => request<{ items: FoundBird[] }>(`/api/v2/birds/search?q=${encodeURIComponent(q)}`),
	/** Open any bird the BirdNET model knows, heard here or not: the id its page goes by. */
	lookUpBird: (sci_name: string) => post<{ species_id: number; new: boolean }>('/api/v2/birds/lookup', { sci_name }),
	/** Say a detection (or, with `visit`, its whole visit) was a different bird; undo it like any other answer. */
	/** Say a detection was a different bird. `question`: it answers Review's question about the bird the model named. */
	changeBird: (event_id: number, sci_name: string, request_id: string, visit = false, question = false) =>
		post<{
			review_id: number;
			event_id: number;
			status: string;
			replayed: boolean;
			species_id: number;
			/** The bird has its own detection at that moment, so this one isn't counted beside it. */
			counted_already: boolean;
			detections: number;
			changed: Resettled;
			question: QuestionOutcome | null;
		}>(`/api/v2/events/${event_id}/species`, {
			sci_name,
			request_id,
			visit,
			question
		}),
	deleteDetections: (ids: number[]) => post<{ deleted: number; deleted_utc_ms: number; days: number }>('/api/v2/detections/delete', { ids }),
	deleted: (before?: string) => request<RecentlyDeleted>(`/api/v2/deleted${before ? `?before=${encodeURIComponent(before)}` : ''}`),
	restoreDeleted: (what: { ids: number[] } | { deleted_utc_ms: number }) => post<{ restored: number }>('/api/v2/deleted/restore', what),
	purgeDeleted: (what: { ids: number[] } | { everything: true }) =>
		post<{ removed: number; freed_bytes: number; recordings?: number; stuck: number }>('/api/v2/deleted/purge', what),
	/** Delete these detections' recordings and keep the detections (they still count). */
	deleteRecordings: (ids: number[]) => post<{ deleted: number; bytes: number; deleted_utc_ms: number; days: number }>('/api/v2/recordings/delete', { ids }),
	restoreRecordings: (what: { deleted_utc_ms: number; species_id?: number }) => post<{ restored: number }>('/api/v2/deleted/recordings/restore', what),
	purgeRecordings: (what: { deleted_utc_ms: number; species_id?: number }) =>
		post<{ removed: number; freed_bytes: number; stuck: number }>('/api/v2/deleted/recordings/purge', what),
	reviewQueue: (limit = 5) => request<ReviewQueue>(`/api/v2/review/queue?limit=${limit}`),
	/**
	 * Answer a detection. `how.question`: it answers Review's question about the bird (a no drops that
	 * recording and the next clearest is played); `how.visit` gives the same answer to the rest of
	 * its visit; `how.reason` says why a no.
	 */
	review: (event_id: number, verdict: 'yes' | 'no' | 'unsure', request_id: string, how: { reason?: NoReason; visit?: boolean; question?: boolean } = {}) =>
		post<{
			review_id: number;
			event_id: number;
			status: string;
			replayed: boolean;
			detections: number;
			changed: Resettled;
			/** What it came to for the bird, when it answered Review's question about it. */
			question: QuestionOutcome | null;
		}>('/api/v2/reviews', {
			event_id,
			verdict,
			request_id,
			...how
		}),
	/** Take an answer back (one given to a whole visit, from the whole visit). */
	undoReview: (review_id: number) => post<{ review_id: number; status: string }>(`/api/v2/reviews/${review_id}/undo`, {}),
	/** Take an answer back for good: the detection has no answer at all, and Review may ask again. */
	takeBackAnswer: (review_id: number) => del<{ review_id: number; detections: number }>(`/api/v2/reviews/${review_id}`),
	answers: (params: { said?: Said; day?: string; species_id?: number; before?: number; limit?: number } = {}) => {
		const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
		return request<AnswersPage>(`/api/v2/reviews?${q}`);
	},
	/** The answers given, one line for each bird. */
	answeredBirds: () => request<{ items: AnsweredBird[] }>('/api/v2/review/answers'),
	/** Birds heard lately when they were unlikely here, and birds dropped in Review. */
	setAside: () => request<SetAside>('/api/v2/review/aside'),
	/** "It was here", of a bird that was set aside: it counts, around the day it was heard. Undone as any answer is. */
	itWasHere: (species_id: number) => post<{ review_id: number; changed: Resettled; days: number }>(`/api/v2/review/aside/${species_id}`, {}),
	/** "Leave it out", of a bird that waits for a yes with nothing to play: Review doesn't list it again. */
	leaveOut: (species_id: number) => put<{ species_id: number; left_out: boolean }>(`/api/v2/review/left-out/${species_id}`, {}),
	listAgain: (species_id: number) => del<{ species_id: number; left_out: boolean }>(`/api/v2/review/left-out/${species_id}`),
	spotChecks: () => request<SpotChecks>('/api/v2/review/spot-checks'),
	/** The owner's word on a whole bird; `days` is on how many days it counts afterwards. */
	setVerdict: (id: number, verdict: Verdict) =>
		post<{ verdict: Verdict; changed: Resettled; days: number }>(`/api/v2/species/${id}/verdict`, { verdict }),
	clearVerdict: (id: number) => del<{ verdict: null; changed: Resettled; days: number }>(`/api/v2/species/${id}/verdict`),
	health: () => request<Health>('/api/v2/health'),
	live: () => request<LiveInfo>('/api/v2/live'),
	// The microphone in other apps (admins): the key is told once, when the address is made
	listeningAddress: () => request<ListeningAddress>('/api/v2/live/address'),
	makeListeningAddress: () => post<ListeningAddress & { key: string; path: string; web_address: string | null }>('/api/v2/live/address', {}),
	removeListeningAddress: () => del<ListeningAddress>('/api/v2/live/address'),
	settings: () => request<StationSettings>('/api/v2/settings'),
	adminSettings: () => request<AdminSettings>('/api/v2/settings'),
	saveSettings: (revision: number, settings: Omit<AdminSettings, 'revision' | 'applied_revision'>) =>
		request<SaveResult>('/api/v2/settings', { method: 'PUT', body: JSON.stringify({ revision, settings }) }),
	/** The microphones connected to the station's computer, and the one it uses when none is chosen (null: not known). */
	microphones: () => request<{ microphones: Microphone[]; automatic: Microphone | null }>('/api/v2/settings/microphones'),
	testSource: (source: Partial<SourceSetting>) => post<SourceProbe>('/api/v2/settings/sources/test', { source }),
	/** Ask a camera for one still (password null: the one saved). Nothing is kept. */
	testCamera: (body: { url: string; username: string | null; password: string | null }) =>
		post<{ ok: boolean; message: string }>('/api/v2/settings/camera/test', body),
	/** Keep a photo as the station's picture (the file itself is the body). */
	uploadPicture: async (file: Blob) => {
		const csrf = session.csrf();
		const res = await fetch('/api/v2/station/picture', {
			method: 'POST',
			body: file,
			headers: { 'Content-Type': 'application/octet-stream', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) }
		});
		const body = await res.json().catch(() => null);
		if (!res.ok) throw new ApiError(res.status, typeof body?.detail === 'string' ? body.detail : res.statusText, body);
		return body as { picture: Station['picture']; bytes: number; type: string };
	},
	removePicture: () => del<{ removed: boolean; picture: Station['picture'] }>('/api/v2/station/picture'),
	/**
	 * Send a backup file to the station to be restored (the file itself is the body). It is read
	 * from the device a piece at a time, so a full backup of many gigabytes is no heavier on the
	 * browser than a small one; ``progress`` hears how much has gone.
	 */
	uploadBackup: (file: Blob, progress: (sent: number, total: number) => void) =>
		new Promise<{ staged: StagedBackup; message: string }>((resolve, reject) => {
			const xhr = new XMLHttpRequest();
			xhr.open('POST', '/api/v2/backups/upload');
			const csrf = session.csrf();
			if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
			xhr.setRequestHeader('Content-Type', 'application/octet-stream');
			xhr.upload.onprogress = (e) => e.lengthComputable && progress(e.loaded, e.total);
			xhr.onload = () => {
				let body: { detail?: unknown } | null = null;
				try {
					body = JSON.parse(xhr.responseText);
				} catch {
					body = null;
				}
				if (xhr.status >= 200 && xhr.status < 300 && body) resolve(body as { staged: StagedBackup; message: string });
				else reject(new ApiError(xhr.status, typeof body?.detail === 'string' ? body.detail : xhr.statusText || 'The station refused the file.', body));
			};
			xhr.onerror = () => reject(new Error('The connection dropped before the whole file arrived. Try again.'));
			xhr.send(file);
		}),
	checklist: () => request<Checklist>('/api/v2/setup/checklist'),
	putChecklistAway: () => post<{ put_away: boolean }>('/api/v2/setup/checklist/put-away', {}),
	putAlertsAway: () => post<{ put_away: boolean }>('/api/v2/setup/alerts/put-away', {}),
	photos: () => request<{ enabled: boolean; items: Record<string, PhotoCredit>; waiting?: string[] }>('/api/v2/photos'),
	choosePhoto: (id: number, action: 'another' | 'drawing' | 'photo') =>
		post<{ status: 'ok' | 'none' | 'drawing'; same: boolean; photo: PhotoCredit | null }>(`/api/v2/species/${id}/photo`, { action }),
	// Alerts to this browser (Web Push)
	pushInfo: () => request<{ available: boolean; public_key: string | null }>('/api/v2/push'),
	pushSubscribe: (body: { endpoint: string; keys: Record<string, string> }) => post<{ target: NotifyTarget }>('/api/v2/push/subscriptions', body),
	/** Whether the browser with this address at its push service is one that gets alerts. */
	pushHere: (endpoint: string) => post<{ on: boolean }>('/api/v2/push/here', { endpoint }),
	pushUnsubscribe: (endpoint: string) => post<{ removed: boolean }>('/api/v2/push/unsubscribe', { endpoint }),
	// Where alerts go (admins)
	notifyTargets: () => request<NotifyListing>('/api/v2/notify/targets'),
	previewAlert: (wording: AlertWording) => post<AlertPreview>('/api/v2/notify/preview', wording),
	alertBirds: () => request<AlertBirds>('/api/v2/notify/birds'),
	/** Put any bird BirdNET knows on a list (or take it off): never told about, or one of the birds to hear about. */
	setAlertBird: (sci_name: string, change: { never?: boolean; listed?: boolean }) => post<AlertBirds>('/api/v2/notify/birds', { sci_name, ...change }),
	/** Read the station's own sensors once and say what they say (token null: the one stored). */
	testSensors: (body: { url: string; temperature: string; weather: string; token: string | null }) =>
		post<{ ok: boolean; message: string }>('/api/v2/settings/home-assistant/test', body),
	startPhone: () => post<PhoneCode>('/api/v2/notify/phone', {}),
	phoneState: (code: string) => request<PhoneState>(`/api/v2/notify/phone/${code}`),
	/** From the phone itself, where nobody need be signed in. */
	finishPhone: (code: string, answer: PhoneAnswer) => post<{ station: string }>(`/api/v2/notify/phone/${code}`, answer),
	addNotifyTarget: (body: NotifyTargetIn) => post<{ target: NotifyTarget; signing_key?: string }>('/api/v2/notify/targets', body),
	changeNotifyTarget: (id: number, body: Partial<Omit<NotifyTargetIn, 'kind'>> & { enabled?: boolean }) =>
		patch<{ target: NotifyTarget }>(`/api/v2/notify/targets/${id}`, body),
	removeNotifyTarget: (id: number) => del<{ removed: number }>(`/api/v2/notify/targets/${id}`),
	testNotifyTarget: (id: number) => post<{ ok: boolean; message: string }>(`/api/v2/notify/targets/${id}/test`, {}),
	recentAlerts: (limit = 30) => request<{ items: SentAlert[] }>(`/api/v2/notify/recent?limit=${limit}`),
	// Updating (admins; installing needs a station set up by the installer)
	updateState: () => request<UpdateState>('/api/v2/update'),
	requestUpdate: (version = 'latest') => post<UpdateState>('/api/v2/update', { version }),
	/** Look for a newer version now. */
	checkForUpdate: () => post<UpdateState>('/api/v2/update/check', {}),
	// Looking after the station
	system: () => request<SystemInfo>('/api/v2/system'),
	checkup: () => request<Checkup>('/api/v2/checkup'),
	/** Put one thing right, the way the check-up offered ("clock" sends this device's time). */
	fix: (name: string) => post<{ fix: string; said: string }>(`/api/v2/checkup/fix/${name}`, name === 'clock' ? { utc_ms: Date.now() } : {}),
	logs: (params: { level?: LogLevel; q?: string; limit?: number } = {}) => {
		const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
		return request<Logs>(`/api/v2/logs?${q}`);
	},
	/** Stop capturing for an hour, until the station's midnight, or until someone starts it again. */
	pauseListening: (how: 'hour' | 'tomorrow' | 'resumed') => post<{ paused: true; until_utc_ms: number | null }>('/api/v2/listening/pause', { for: how }),
	resumeListening: () => post<{ paused: false }>('/api/v2/listening/resume', {}),
	/** Start every microphone and stream afresh. */
	restartListening: () => post<{ restarting: true }>('/api/v2/listening/restart', {}),
	/** Restart Wrennie, or restart or shut down the computer it runs on (a station set up by the installer). */
	power: (action: 'restart' | 'reboot' | 'shutdown') => post<{ asked: string }>('/api/v2/power', { action }),
	startOverPreview: () => request<StartOver & { confirm: string; version: string }>('/api/v2/start-over'),
	/** Remove every detection and recording; ``confirm`` is the words the preview asks to be typed. */
	startOver: (confirm: string) => post<StartOver>('/api/v2/start-over', { confirm }),
	// Backups and tidying (admins)
	backups: () => request<Backups>('/api/v2/backups'),
	backUpNow: () => post<Backups['task']>('/api/v2/backups', {}),
	stageRestore: (name: string) => post<{ staged: string; created: string; message: string }>(`/api/v2/backups/${encodeURIComponent(name)}/restore`, {}),
	/** Restore the backup that was sent, now that what it holds has been seen. */
	acceptRestore: (offer_id: string | undefined) => post<{ staged: string }>('/api/v2/backups/restore/accept', { offer_id }),
	restoreAgain: () => post<{ staged: string }>('/api/v2/backups/restore/again', {}),
	/** Don't restore: the backup that was sent (`offer_id`), or the one that waits for a restart. */
	cancelRestore: (offer_id?: string) => del<{ staged: null }>(`/api/v2/backups/restore${offer_id ? `?offer_id=${encodeURIComponent(offer_id)}` : ''}`),
	tidyPreview: () => request<TidyPreview>('/api/v2/storage/tidy'),
	tidyNow: () => post<{ message: string }>('/api/v2/storage/tidy', {}),
	// Getting the station ready (admins)
	models: () => request<ModelFiles>('/api/v2/models'),
	installModels: () => post<ModelFiles>('/api/v2/models/install', {}),
	historyImport: () => request<HistoryImport>('/api/v2/import/birdnetpi'),
	/**
	 * What bringing BirdNET-Pi's settings over would change: its files (by name, as text), and with
	 * ``beside`` those of the BirdNET-Pi on this computer, which the station reads itself. Nothing is changed.
	 */
	reviewBirdNetPiSettings: (files: Record<string, string>, beside = false) =>
		post<{ proposals: MovingProposal[]; read: string[]; missing: string[] }>('/api/v2/import/birdnetpi/settings', { files, beside }),
	/** Take some of what was proposed (their keys). */
	takeBirdNetPiSettings: (files: Record<string, string>, accept: string[], beside = false) =>
		post<{ applied: string[]; failed: MovingFailure[]; revision: number }>('/api/v2/import/birdnetpi/settings/apply', { files, accept, beside }),
	/** A BirdNET-Pi on the same computer: what of it the station can read. */
	birdNetPiBeside: () => request<BirdNetPiBeside>('/api/v2/import/birdnetpi/beside'),
	/** Bring in what the BirdNET-Pi on this computer heard (its recordings play from where they are). */
	importBirdNetPiBeside: () => post<HistoryImport>('/api/v2/import/birdnetpi/beside', {}),
	/** What has come over from the BirdNET-Pi on this computer. */
	moved: () => request<MovedState>('/api/v2/import/birdnetpi/moved'),
	/** Bring its settings over by themselves (once: asking again changes nothing). */
	settleMoved: () => post<MovedState>('/api/v2/import/birdnetpi/moved', {}),
	/** Beside the BirdNET-Pi on this computer, or in its place. */
	switchState: () => request<SwitchState>('/api/v2/switch'),
	/** Take BirdNET-Pi's place (listening to ``microphone``, or to what Wrennie has of its own), or give it back. */
	daySounds: (date: string, label: string, hour: number) =>
		request<SoundHour>(`/api/v2/days/${date}/sounds?${new URLSearchParams({ label, hour: String(hour) })}`),
	soundCheck: () => request<SoundCheck>('/api/v2/sound-check'),
	soundCheckTurn: (on: boolean) => post<SoundCheck>('/api/v2/sound-check', { on }),
	soundCheckNow: () => post<SoundCheck>('/api/v2/sound-check/now', {}),
	soundToMark: (skip: number[] = []) => request<{ item: SoundItem | null; left: number }>(`/api/v2/sound-check/next${skip.length ? `?skip=${skip.join(',')}` : ''}`),
	soundResults: () => request<SoundResults>('/api/v2/sound-check/results'),
	switchAsk: (action: 'over' | 'back', microphone?: string) => post<{ asked: string }>('/api/v2/switch', { action, microphone: microphone || null }),
	/** Keep copies of the recordings that play from BirdNET-Pi's own folder. */
	keepBirdNetPiRecordings: () => post<HistoryImport>('/api/v2/import/birdnetpi/keep', {}),
	finishSetup: () => post<{ finished_utc_ms: number }>('/api/v2/setup/finish', {}),
	/** Upload a copy of BirdNET-Pi's birds.db; ``onProgress`` hears the share sent so far (0 to 1). */
	importBirdNetPi: (file: File, onProgress: (sent: number) => void) => sendFile<HistoryImport>('/api/v2/import/birdnetpi', file, onProgress),
	/**
	 * Upload the backup BirdNET-Pi's own "Backup data" makes: its history starts coming in, its
	 * recordings (when wanted) become the station's, and its settings files come back to be looked through.
	 */
	importBirdNetPiBackup: (file: File, recordings: boolean, onProgress: (sent: number) => void) =>
		sendFile<BirdNetPiBackup>(`/api/v2/import/birdnetpi/backup?recordings=${recordings}`, file, onProgress)
};

/** Send a file as the body of a POST, hearing the share sent so far (0 to 1), and answer with what the station said. */
function sendFile<T>(path: string, file: File, onProgress: (sent: number) => void): Promise<T> {
	return new Promise<T>((resolve, reject) => {
		const xhr = new XMLHttpRequest();
		xhr.open('POST', path);
		xhr.setRequestHeader('Content-Type', 'application/octet-stream');
		const csrf = session.csrf();
		if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
		xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
		xhr.onload = () => {
			let body: Record<string, unknown> | null = null;
			try {
				body = JSON.parse(xhr.responseText);
			} catch {
				/* not JSON */
			}
			if (xhr.status >= 200 && xhr.status < 300) resolve(body as unknown as T);
			else reject(new ApiError(xhr.status, typeof body?.detail === 'string' ? body.detail : xhr.statusText, body));
		};
		xhr.onerror = () => reject(new ApiError(0, 'The upload stopped because the station couldn’t be reached.'));
		xhr.send(file);
	});
}
