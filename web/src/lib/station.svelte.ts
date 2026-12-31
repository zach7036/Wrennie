import { api, type Health, type Station, type UpdateState } from './api';
import { auth } from './auth.svelte';
import { connectivity } from './connectivity.svelte';
import { number } from './format';

/** The newer version someone chose not to hear about again, in this browser. */
const SEEN_KEY = 'wrennie.update.seen';

/** What to say while the station isn't listening yet, a moment after a start: Wrennie's own, or only its
 * microphones' ("Restart listening", the end of a pause). */
export function startingLine(health: Health): string {
	const engine = health.engine;
	if (health.status !== 'ok' || !engine || engine.updated_utc_ms - engine.started_utc_ms < 60_000) return 'Wrennie just started. It will be listening in a moment.';
	const what = engine.sources.length > 1 ? 'microphones are' : engine.sources[0]?.kind === 'stream' ? 'stream is' : 'microphone is';
	return `The ${what} starting. Wrennie will be listening in a moment.`;
}

type Heard = NonNullable<Health['engine']>['sources'][number];
/** A microphone or stream that is connected and gives nothing but silence, for longer than any yard is quiet. */
export const silent = (source: Heard) => source.state === 'running' && (source.silent_minutes ?? null) !== null;
/** For how long, in the check-up's words. */
export const silentFor = (minutes: number) => (minutes < 120 ? `${minutes} minutes` : `${number(Math.floor(minutes / 60))} hours`);

class StationState {
	info = $state<Station | null>(null);
	/** How many birds Review asks about. */
	reviewCount = $state(0);
	error = $state<string | null>(null);
	/** Whether the listening engine is running, from /health. */
	engine = $state<Health['status'] | null>(null);
	/** Why nothing is captured, when that is on purpose (paused, or every microphone off). */
	pause = $state<Health['pause']>(null);
	/** Wrennie or its microphones started a moment ago, and it will be listening shortly. */
	starting = $state(false);
	/** Updating, for whoever runs the station: what runs here and what the last look found. */
	software = $state<UpdateState | null>(null);
	#seen = $state<string | null>(null);

	constructor() {
		try {
			this.#seen = localStorage.getItem(SEEN_KEY);
		} catch {
			/* no storage: the notice just comes back */
		}
	}

	/** A newer version that is out, until it is installed (or is being installed) or put aside ("Not now"). */
	get newer(): string | null {
		if (connectivity.updating) return null;
		const latest = this.software?.latest;
		return latest?.available && latest.version && latest.version !== this.#seen ? latest.version : null;
	}

	/** Don't mention this version again in this browser. */
	putAside(version: string) {
		this.#seen = version;
		try {
			localStorage.setItem(SEEN_KEY, version);
		} catch {
			/* it stays aside until the page is reloaded */
		}
	}

	/**
	 * What the number beside Review counts: the birds asked about, and nothing else (not the birds
	 * that wait with nothing to play, nor spot checks: those are on Review's own page, in words).
	 */
	get waiting(): number {
		return this.reviewCount;
	}

	get tz(): string {
		return this.info?.timezone ?? 'UTC';
	}

	async load() {
		try {
			this.info = await api.station();
			this.error = null;
		} catch (e) {
			this.error = e instanceof Error ? e.message : 'The station couldn’t be reached';
		}
	}

	async refreshHealth() {
		// (Anyone may ask whether it listens; the details come only to people with an account.)
		try {
			this.sawHealth(await api.health());
		} catch {
			/* keep the last known state */
		}
	}

	/** Any page that asks for the station's health tells the rest of the app what it heard. */
	sawHealth(health: Health) {
		this.engine = health.status;
		this.pause = health.pause ?? null;
		this.starting = health.starting ?? false;
		const before = connectivity.updating;
		connectivity.sawUpdating(health.updating ?? null);
		if (before && !connectivity.updating) void this.refreshSoftware(); // it is over: how did it go?
	}

	async refreshSoftware() {
		if (!auth.can('admin')) return; // only whoever runs the station can do anything about it
		try {
			this.software = await api.updateState();
		} catch {
			/* keep what was known */
		}
	}

	/** Whoever asks for Review's queue tells the rest of the app how many birds it asks about. */
	sawQueue(queue: { total: number }) {
		this.reviewCount = queue.total;
	}

	#soon: ReturnType<typeof setTimeout> | null = null;

	/**
	 * A bird was just stored: ask again shortly, and once, however many come in meanwhile. (A page
	 * that wakes is told of every detection it slept through: hundreds after a night, and each
	 * used to be a question of its own to the station.)
	 */
	reviewCountSoon() {
		this.#soon ??= setTimeout(() => {
			this.#soon = null;
			void this.refreshReviewCount();
		}, 2000);
	}

	async refreshReviewCount() {
		if (!auth.can('member')) return; // only people who can answer are asked
		try {
			this.sawQueue(await api.reviewQueue(1));
		} catch {
			/* keep the last known count */
		}
	}
}

export const station = new StationState();
