/**
 * What is new at the station today, for the bell at the top of the app: a bird never heard here
 * before, one back after a long time, a rarity, a day far busier or quieter than usual. They are
 * the same findings the Today page opens with, so the two never disagree. The bell shows a gold
 * dot until its list has been opened; what has been seen is remembered on this device.
 */

import { api, type Story } from './api';

const SEEN_KEY = 'wrennie.news.seen';
/** How many read findings are remembered: far more than a day ever has. */
const KEPT = 80;

/** What makes a finding itself: its kind, its bird and its moment. */
const key = (s: Story) => `${s.kind}:${s.sci_name ?? ''}:${s.utc_ms}`;

class News {
	items = $state<Story[]>([]);
	#seen = $state<string[]>([]);

	constructor() {
		try {
			const kept = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]');
			if (Array.isArray(kept)) this.#seen = kept.filter((k) => typeof k === 'string');
		} catch {
			/* no storage here, or something else's value: the dot comes back with the next page load */
		}
	}

	async load() {
		try {
			const now = await api.now();
			// The newest first, whatever order the page tells them in.
			this.items = [...now.stories].sort((a, b) => b.utc_ms - a.utc_ms);
		} catch {
			/* not answering: the app says so itself */
		}
	}

	/** How many haven't been looked at yet. */
	get fresh(): number {
		return this.items.filter((s) => this.isFresh(s)).length;
	}

	/** Whether this one arrived since the list was last opened. */
	isFresh(story: Story): boolean {
		return !this.#seen.includes(key(story));
	}

	/** The list has been read: nothing in it is new any more. */
	markSeen() {
		const now = this.items.map(key);
		this.#seen = [...now, ...this.#seen.filter((k) => !now.includes(k))].slice(0, KEPT);
		try {
			localStorage.setItem(SEEN_KEY, JSON.stringify(this.#seen));
		} catch {
			/* remembered until the page is reloaded */
		}
	}
}

export const news = new News();
