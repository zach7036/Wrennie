/** Types and client for the Insights API. Shapes mirror engine/src/wrennie/insights/. */

import { request } from './api';

export type Strength = 'clear' | 'early' | 'too_early';
export type TopicKey = 'migration' | 'rhythm' | 'weather' | 'records' | 'trends' | 'station';

export interface SpeciesRef {
	species_id: number;
	sci_name: string;
	common_name: string;
}

export interface Finding {
	id: string;
	topic: TopicKey;
	title: string;
	body: string;
	strength: Strength;
	how: string;
	score: number;
	species: SpeciesRef | null;
	/** The birds it is about, for their pictures. A new bird also says when it was first heard and whether a person has confirmed it. */
	birds: (SpeciesRef & { date?: string; confirmed?: boolean; heard_utc_ms?: number })[];
	spark: (number | null)[] | null;
	/** The page that has more about it. */
	link: string;
}

export interface InsightsFront {
	today: string;
	first_listening_date: string | null;
	/** When these numbers were worked out. */
	computed_utc_ms?: number;
	effort: { listening_days: number; hours: number; estimated_days: number };
	/** The few things worth knowing this week: at most four, one to a topic, the strongest first. */
	highlights: Finding[];
}

interface TopicBase {
	topic: TopicKey;
	title: string;
	description: string;
	today: string;
	findings: Finding[];
	teaser: string;
	/** When these numbers were worked out. */
	computed_utc_ms?: number;
}

// -- migration --------------------------------------------------------------------------

export interface Arrival extends SpeciesRef {
	date: string;
	reliable: boolean;
	first_ever: boolean;
	faint_before?: boolean;
	away_days: number | null;
	last_year: string | null;
	last_year_reliable: boolean;
	delta_days: number | null;
}

export type Category = 'regular' | 'seasonal' | 'irregular' | 'occasional';

/**
 * A bird to listen for: people near here report it often now or in the next few weeks, and the
 * station hasn't heard it lately. `begins` and `peak` are parts of a month in words ("early
 * October"); `begins` is null when it is already reported often. `year` is how often it is reported
 * in each of the year's 48 weeks (four to a month), 0 to 100: for a strip, never shown as a number.
 */
export interface ListenFor {
	species_id: number | null;
	sci_name: string;
	common_name: string;
	last_heard: string | null;
	begins: string | null;
	peak: string | null;
	year: number[];
}

export interface MigrationTopic extends TopicBase {
	today: string;
	arrivals: Arrival[];
	leaving: (SpeciesRef & { last_year_last_day: string; usual_last_day: string })[];
	departed: (SpeciesRef & { last_heard: string; silent_days: number; departed: boolean })[];
	arrival_table: Arrival[];
	calendar: {
		year: number;
		current_week: number | null;
		weeks_listening: number[];
		rows: (SpeciesRef & { category: Category; weeks: (number | null)[]; first_week: number })[];
	};
	years: number[];
	/** `available` false: the station has no place set, so it can't say who is reported near it. */
	next: { available: boolean; items: ListenFor[] };
}

// -- daily rhythm -------------------------------------------------------------------------

export interface DawnItem extends SpeciesRef {
	median: number;
	q1: number;
	q3: number;
	days: number;
}

export interface RhythmTopic extends TopicBase {
	has_location: boolean;
	clock: { weeks: { start: string; sunrise: number | null; sunset: number | null; rates: (number | null)[] }[]; max: number };
	dawn: DawnItem[];
	/** Birds whose first song is typically more than two hours after sunrise. */
	dawn_later: DawnItem[];
	/** The bird that was first on the most mornings of the last 30 days. */
	usually_first?: (SpeciesRef & { mornings: number; of: number }) | null;
	first_song: { week_start: string; first_song_min: number; sunrise_min: number; mornings: number }[];
	profile: {
		bins: { offset: number; species: number | null }[];
		days: number;
		bin_minutes?: number;
		/** The hour with the most kinds of birds: its start in minutes from sunrise. */
		busiest_hour: { offset: number; species: number } | null;
	};
	night: {
		nights: { date: string; calls: number; listening: boolean; big: boolean }[];
		species: (SpeciesRef & { calls: number })[];
		median: number | null;
		active_nights?: number;
		big_nights: string[];
	};
}

// -- weather --------------------------------------------------------------------------------

export interface EffectBin {
	key: string;
	label: string;
	/** What the label means in numbers ("4–11 mph"), written small under it. The page adds it, in the reader's units. */
	hint?: string;
	hours: number;
	/** On how many separate days those hours fell. */
	days?: number;
	change: number | null;
	low: number | null;
	high: number | null;
	verdict: 'quieter' | 'busier' | 'no_difference' | 'not_enough';
}

export interface WeatherTopic extends TopicBase {
	available: boolean;
	reason?: string;
	hours_compared?: number;
	/**
	 * Where the weather came from: 'open-meteo', 'birdnet-pi' (imported; Enhanced got it from Open-Meteo),
	 * 'home-assistant' (the station's own sensors) or 'demo'.
	 */
	sources?: string[];
	factors?: { key: 'rain' | 'wind' | 'temperature'; title: string; note: string; bins: EffectBin[]; bands_ms?: number[][]; bands_c?: number[][] }[];
	/** How warm it was (°C) in the hours each bird was heard: the middle of them and the middle half. */
	temperatures?: { birds: (SpeciesRef & TemperatureRange)[]; all_hours: TemperatureRange | null; min_hours: number };
}
export interface TemperatureRange {
	hours: number;
	low: number;
	middle: number;
	high: number;
}

// -- records --------------------------------------------------------------------------------

export interface YearSummary {
	year: number;
	species: number;
	listening_days: number;
	new_species: number;
	top: (SpeciesRef & { days: number }) | null;
	busiest_day: { date: string; species: number };
}

export interface RecordsTopic extends TopicBase {
	yard_list: {
		total: number;
		curve: { date: string; species: number }[];
		estimate: { species: number; low: number; high: number; one_day: number; two_days: number } | null;
		listening_days: number;
	};
	/** Every bird's first day on the list, the newest first, with its number on the list. */
	firsts: (SpeciesRef & { date: string; number: number })[];
	firsts_this_year: (SpeciesRef & { date: string })[];
	records: { key: string; title: string; value: string; detail: string; link: string }[];
	streaks: (SpeciesRef & { longest: number; from: string; to: string; current: number })[];
	years: YearSummary[];
}

// -- reports and the year ----------------------------------------------------------------------

export type ReportPeriod = 'week' | 'month' | 'year';

/** What a stretch of days added up to. `per_day` and `species_per_day` are per day the station listened. */
export interface ReportTotals {
	species: number;
	detections: number;
	per_day: number | null;
	species_per_day: number | null;
	listening_days: number;
	days: number;
	hours: number;
}

/** A week (Monday to Sunday), month or year, set against the one before (engine: insights/reports.py). */
export interface Report {
	period: ReportPeriod;
	first: string;
	last: string;
	/** The last day counted: today, for a period still under way. */
	through: string;
	complete: boolean;
	today: string;
	/** The first day of the period before and after, where there is one to show. */
	previous: string | null;
	next: string | null;
	now: ReportTotals;
	/** The days of it that are over, which is what is compared: today isn't, until the evening. Null on a first day. */
	over: (ReportTotals & { last: string }) | null;
	/** The period before: the whole of it, or the same stretch of it while this one is under way. Null
	 * where the station didn't listen enough in both, or not about as much in each. */
	before: (ReportTotals & { first: string; last: string }) | null;
	/** Ranked by the days heard on. `new`: never heard here before this period. `days_over`: the days that are over. */
	birds: (SpeciesRef & { days: number; days_over: number; detections: number; days_before: number | null; new: boolean })[];
	birds_total: number;
	new: (SpeciesRef & { date: string })[];
	back: (SpeciesRef & { date: string; days_away: number })[];
	every_day: SpeciesRef[];
	/** Regulars of the period before that weren't heard in this one. */
	missing: (SpeciesRef & { days_before: number })[];
	busiest_day: { date: string; species: number; detections: number } | null;
	peak_hour: { hour: number; share: number } | null;
	back_after_days: number;
	/** Every day of a week or month; `to_come` for the days of a period still under way. */
	days?: { date: string; species: number | null; detections: number; listening: boolean; to_come: boolean }[];
	months?: { month: string; species: number | null; detections: number | null; listening_days: number }[];
}

/** A year at the station (engine: insights/year.py). */
export interface YearPage extends YearSummary {
	empty?: false;
	/** The year still under way. */
	current: boolean;
	/** Every year anything was heard in, newest first. */
	years: number[];
	new: (SpeciesRef & { date: string })[];
	top_birds: (SpeciesRef & { days: number })[];
	months: {
		month: string;
		species: number | null;
		listening_days: number;
		detections_per_day: number | null;
		new_species: number;
		top: (SpeciesRef & { days: number }) | null;
	}[];
	champions: {
		rarest: (SpeciesRef & { date: string; days_ever: number; confirmed: boolean; best_confidence: number }) | null;
		dawn: (SpeciesRef & { mornings: number; of: number }) | null;
		night: (SpeciesRef & { nights: number }) | null;
	};
}
export interface EmptyYear {
	year: number;
	empty: true;
	years: number[];
}

// -- trends ---------------------------------------------------------------------------------

export interface ChangeRow extends SpeciesRef {
	now: number;
	then: number;
	p: number;
}

export interface TrendsTopic extends TopicBase {
	species_per_day: { date: string; species: number | null; last_year: number | null }[];
	week: { this_week: number | null; week_before: number | null; a_year_ago: number | null; days: number[] };
	weekly: { this_year: (number | null)[]; last_year: (number | null)[]; current_week: number };
	monthly: { month: string; listening_days: number; species: number; detections_per_day: number | null; new_species: number }[];
	changes:
		| { available: false; from: string | null; up: []; down: []; steady: number }
		| { available: true; period: string[]; last_year: string[]; listening: number[]; up: ChangeRow[]; down: ChangeRow[]; steady: number };
	/** Days in the last `span` that stood out against what was usual around them (listening days only). */
	unusual: { busy: UnusualDay[]; quiet: UnusualDay[]; busy_days: number; quiet_days: number; span: number };
}
export interface UnusualDay {
	date: string;
	detections: number;
	species: number;
	/** The middle one of the listening days within two weeks either side. */
	usual: number;
}

// -- station accuracy -------------------------------------------------------------------------

export interface StationTopic extends TopicBase {
	listening: {
		days: { date: string; hours: number; estimated: boolean }[];
		share: number | null;
		hours: number;
		gaps: { from: string; to: string | null; hours: number }[];
		estimated_days: number;
		estimated_recent: number;
		measured_since: string | null;
	};
	reviews: {
		/**
		 * Spot checks: counted detections picked at random. From `min` answers on, `rate` is the share
		 * that were right, each day weighted by its detections, with a 95% range.
		 */
		spot: { picked: number; answered: number; right: number; days: number; waiting: number; min: number; rate: number | null; low: number | null; high: number | null };
		checked: number;
		confirmed: number;
		rate: number | null;
		/** Birds waiting in Review. */
		waiting: number;
		/** The share you confirmed (with a 95% range), and, from `estimate_min` answers, an estimate that
		 * allows for chance (with a 90% range), drawn toward the station's share by `pooled_weight` answers. */
		by_species: (SpeciesRef & {
			yes: number;
			no: number;
			unsure: number;
			rate: number | null;
			low: number | null;
			high: number | null;
			estimate: number | null;
			estimate_low: number | null;
			estimate_high: number | null;
		})[];
		often_wrong: (SpeciesRef & { yes: number; no: number; rate: number | null })[];
		/** Checked detections by the model's confidence: how often you agreed. */
		by_confidence: { from: number; to: number; yes: number; no: number; rate: number; low: number; high: number }[];
		estimate_min: number;
		pooled_weight: number;
	};
	confidence: { bins: { from: number; to: number; events: number }[]; words: Record<string, number>; days: number };
	/** The best score each bird reached each day, averaged by week (null: too few birds to say); and
	 * how the last four weeks stand against the twelve before. */
	clarity: { weeks: { week: string; score: number | null; bird_days: number }[]; change: number | null; differs?: boolean };
}

// -- explore ------------------------------------------------------------------------------------

export type Measure = 'days' | 'visits' | 'detections' | 'rate';
export type Grouping = 'day' | 'week' | 'month' | 'hour';

export interface ExploreQuery {
	species?: number[];
	from?: string;
	to?: string;
	measure?: Measure;
	by?: Grouping;
}

export interface ExploreResult {
	measure: Measure;
	by: Grouping;
	from: string;
	to: string;
	unit: string;
	series: { key: string; label: string; points: { x: string | number; y: number | null; n: number }[] }[];
	listening: { x: string; days: number; hours: number }[];
}

/**
 * Weekly points placed in their week of ``year`` (0 to 52), so two years line up week for week
 * even when one of them starts part-way through (a station that began listening in August).
 * Weeks start on Monday; the week holding January 1 is week 0.
 */
export function byWeekOfYear(points: { x: string | number; y: number | null }[], year: number): { x: number; y: number | null }[] {
	const slots: (number | null)[] = Array(53).fill(null);
	for (const p of points) {
		const days = Math.round((Date.parse(`${p.x}T00:00:00Z`) - Date.UTC(year, 0, 1)) / 86400000);
		const week = Math.floor((days + 6) / 7);
		if (week >= 0 && week < 53) slots[week] = p.y;
	}
	return slots.map((y, i) => ({ x: i, y }));
}

// -- one bird -------------------------------------------------------------------------------------

/** The four weeks of the year a bird is heard most (MM-DD to MM-DD), once the station knows most of a year. */
export type PeakWeeks =
	| { available: false; weeks: number; needed: number }
	| { available: true; even: true; share: number }
	| { available: true; even: false; from: string; to: string; share: number; year_share: number; now: boolean };

export interface BirdInsights {
	species: SpeciesRef;
	category: Category | null;
	seasons: { start: string; end: string; days: number; arrival: boolean; reliable: boolean; departed: boolean; delta_days: number | null }[];
	streak: { longest: number; from: string; to: string; current: number } | null;
	months: Record<string, (number | null)[]>;
	confidence: { bins: { from: number; to: number; events: number }[]; median: number | null };
	window: { basis: 'sunrise' | 'clock'; early: number; middle: number; late: number; events: number } | null;
	peak: PeakWeeks;
}

// -- client ------------------------------------------------------------------------------------------

function query(q: ExploreQuery | Record<string, string | number | undefined>): string {
	const params = new URLSearchParams();
	for (const [k, v] of Object.entries(q)) {
		if (v === undefined || v === '' || (Array.isArray(v) && !v.length)) continue;
		params.set(k, Array.isArray(v) ? v.join(',') : String(v));
	}
	const text = params.toString();
	return text ? `?${text}` : '';
}

export const insights = {
	front: () => request<InsightsFront>('/api/v2/insights'),
	migration: (year?: number) => request<MigrationTopic>(`/api/v2/insights/migration${query({ year })}`),
	rhythm: () => request<RhythmTopic>('/api/v2/insights/rhythm'),
	weather: () => request<WeatherTopic>('/api/v2/insights/weather'),
	records: () => request<RecordsTopic>('/api/v2/insights/records'),
	trends: () => request<TrendsTopic>('/api/v2/insights/trends'),
	station: () => request<StationTopic>('/api/v2/insights/station'),
	/** The week, month or year that `day` is in (without one: the one yesterday was in). */
	report: (period: ReportPeriod, day?: string) => request<Report>(`/api/v2/insights/reports${query({ period, day })}`),
	year: (year?: number) => request<YearPage | EmptyYear>(`/api/v2/insights/year${query({ year })}`),
	explore: (q: ExploreQuery) => request<ExploreResult>(`/api/v2/explore${query(q)}`),
	exploreCsvUrl: (q: ExploreQuery) => `/api/v2/explore.csv${query(q)}`,
	detectionsCsvUrl: (q: { species?: number[]; from?: string; to?: string }) => `/api/v2/export/detections.csv${query(q)}`,
	bird: (id: number) => request<BirdInsights>(`/api/v2/species/${id}/insights`)
};

/** The tabs across the top of Insights, in their order. */
export const INSIGHTS_TABS: { href: string; label: string }[] = [
	{ href: '/insights', label: 'This week' },
	{ href: '/insights/seasons', label: 'Seasons' },
	{ href: '/insights/daily-song', label: 'Daily song' },
	{ href: '/insights/year', label: 'Year & records' },
	{ href: '/insights/reports', label: 'Reports' }
];

/**
 * Research: the pages for anyone who wants the numbers behind the birds. They are a link away from
 * the tabs, each with a line saying what it holds.
 */
export const RESEARCH_PAGES: { href: string; icon: string; title: string; about: string }[] = [
	{ href: '/insights/explore', icon: 'filter', title: 'Explore the data', about: 'Chart any bird over any dates, and download the numbers.' },
	{ href: '/insights/station', icon: 'shield', title: 'Station accuracy', about: 'How often the station is right, how confident it is, and when it was listening.' },
	{ href: '/insights/weather', icon: 'cloud', title: 'Weather and song', about: 'How rain, wind and temperature affect song, and when each bird is heard.' },
	{ href: '/insights/arrivals', icon: 'list', title: 'Arrival dates', about: 'When each bird arrived over the last twelve months, compared with a year earlier.' },
	{ href: '/insights/nights', icon: 'moon', title: 'Night calls', about: 'Calls heard after dark, night by night.' },
	{ href: '/insights/days', icon: 'calendar', title: 'Busy and quiet days', about: 'Days that were much busier or quieter than usual.' }
];

/** Where a finding's link leads, in a few words: what its button says. */
export function linkLabel(link: string, bird?: string): string {
	const path = link.split(/[?#]/)[0];
	if (path === '/insights/seasons') return 'Who is arriving and leaving';
	if (path === '/insights/daily-song') return 'When birds sing through the day';
	if (path === '/insights/year') return 'The year so far';
	if (path === '/insights/nights') return 'Night calls, night by night';
	if (path === '/insights/weather') return 'Weather and song';
	if (path === '/insights/station') return 'Station accuracy';
	if (path === '/insights/reports') return 'Open the report';
	if (path === '/birds') return 'See who’s new and back';
	if (path.startsWith('/birds/')) return bird ? `Open ${bird}` : 'Open the bird';
	if (path.startsWith('/journal/')) return 'Open that day';
	if (path === '/review') return 'Listen in Review';
	return 'More';
}

/**
 * The yard list as it grew, a point for every day from the first bird to `end`, so a line drawn
 * through them keeps true time between one new bird and the next.
 */
export function yardListByDay(curve: { date: string; species: number }[], end: string): { x: string; y: number }[] {
	if (!curve.length) return [];
	const points: { x: string; y: number }[] = [];
	const day = new Date(`${curve[0].date}T00:00:00Z`);
	const last = Date.parse(`${end > curve[curve.length - 1].date ? end : curve[curve.length - 1].date}T00:00:00Z`);
	let i = 0;
	let count = 0;
	while (day.getTime() <= last && points.length <= 2000) {
		const iso = day.toISOString().slice(0, 10);
		while (i < curve.length && curve[i].date <= iso) count = curve[i++].species;
		points.push({ x: iso, y: count });
		day.setUTCDate(day.getUTCDate() + 1);
	}
	return points;
}
