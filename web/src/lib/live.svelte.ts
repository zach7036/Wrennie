/** Live detections over server-sent events: one idle connection instead of polling. */
import type { BirdEvent } from './api';
import { connectivity } from './connectivity.svelte';

type Listener = (event: BirdEvent) => void;

/** How long to wait before asking again after a refusal: a little longer each time, a minute at most. */
const FIRST_WAIT_MS = 3000;
const LONGEST_WAIT_MS = 60_000;

class LiveFeed {
	connected = $state(false);
	recent = $state<BirdEvent[]>([]);
	#source: EventSource | null = null;
	#listeners = new Set<Listener>();
	#again: ReturnType<typeof setTimeout> | null = null;
	#wait = FIRST_WAIT_MS;
	#lost = false;
	#wanted = false;

	start() {
		if (this.#wanted || typeof EventSource === 'undefined') return;
		this.#wanted = true;
		document.addEventListener('visibilitychange', this.#looked);
		this.#open();
	}

	/** The page is looked at again while the next try is some way off: try now. */
	#looked = () => {
		if (document.visibilityState === 'visible' && this.#again) this.#open();
	};

	#open() {
		if (this.#again) clearTimeout(this.#again);
		this.#again = null;
		const source = new EventSource('/api/v2/stream');
		source.onopen = () => {
			this.connected = true;
			this.#wait = FIRST_WAIT_MS;
			if (this.#lost) void connectivity.check(); // the station was started again: with a new version?
			this.#lost = false;
		};
		source.onerror = () => {
			this.connected = false;
			this.#lost = true;
			// A connection that drops is made again by the browser itself. An answer that isn't the feed
			// ends it for good, though, and while the station restarts, whatever stands in front of it
			// (Tailscale's https address, a proxy) answers in its place: so it is asked again from here.
			if (source.readyState !== EventSource.CLOSED || this.#source !== source) return;
			this.#source = null;
			this.#again = setTimeout(() => this.#open(), this.#wait);
			this.#wait = Math.min(this.#wait * 1.6, LONGEST_WAIT_MS);
		};
		source.addEventListener('detection', (message) => {
			const event = JSON.parse((message as MessageEvent).data) as BirdEvent;
			this.recent = [event, ...this.recent.filter((e) => e.id !== event.id)].slice(0, 60);
			for (const listener of this.#listeners) listener(event);
		});
		this.#source = source;
	}

	/** Close the stream (on signing out); ``start`` opens it again. */
	stop() {
		this.#wanted = false;
		document.removeEventListener('visibilitychange', this.#looked);
		if (this.#again) clearTimeout(this.#again);
		this.#again = null;
		this.#wait = FIRST_WAIT_MS;
		this.#lost = false;
		this.#source?.close();
		this.#source = null;
		this.connected = false;
		this.recent = [];
	}

	/** Call ``listener`` for every new detection; returns an unsubscribe function. */
	subscribe(listener: Listener): () => void {
		this.#listeners.add(listener);
		return () => this.#listeners.delete(listener);
	}
}

export const live = new LiveFeed();
