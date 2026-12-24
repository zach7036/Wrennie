/**
 * Birds' photos, by scientific name: loaded once while someone is signed in, and looked up by
 * every bird picture. A bird without a photo (or with photos off) is shown by a plain tile with
 * Wrennie's mark; one whose photo the station hasn't looked for yet is known to be on its way.
 */

import { api, type PhotoCredit } from './api';

class Photos {
	enabled = $state(false);
	items = $state<Record<string, PhotoCredit>>({});
	/** The list has come (or couldn't be had): until then nobody knows which birds have a photo. */
	ready = $state(false);
	/** Photos were just turned on and are on their way: each page shows them as they come. */
	fetching = $state(false);
	/** The birds the station hasn't looked for a photo of yet (it will, within minutes). */
	#waiting = $state<ReadonlySet<string>>(new Set());
	#loaded = false;
	#watching: ReturnType<typeof setInterval> | null = null;
	#following: ReturnType<typeof setTimeout> | null = null;

	async load(force = false) {
		if (this.#loaded && !force) return;
		try {
			const gallery = await api.photos();
			this.enabled = gallery.enabled;
			this.items = gallery.items;
			this.#waiting = new Set(gallery.waiting ?? []);
			this.#loaded = true;
			this.#follow();
		} catch {
			/* no photos, then: each bird's tile holds its place */
		} finally {
			this.ready = true;
		}
	}

	get(sci: string): PhotoCredit | undefined {
		return this.enabled ? this.items[sci] : undefined;
	}

	/** Whether this bird's photo is still to be looked for: its picture says it is on its way. */
	coming(sci: string): boolean {
		return this.enabled && this.#waiting.has(sci);
	}

	/** The photo's address; ``small`` for lists (120 px), ``large`` for bigger pictures (500 px). */
	url(photo: PhotoCredit, size: 'small' | 'large'): string {
		return `/api/v2/species/${photo.id}/photo?size=${size}&v=${photo.v}`;
	}

	/**
	 * While a bird's photo is still to be looked for (a new station, a bird just heard for the first
	 * time), look again every quarter minute, so it appears without a reload. This ends by itself:
	 * the station looks for each bird's photo within minutes, and then it is no longer waiting,
	 * whether one was found or not.
	 */
	#follow() {
		if (this.#following || this.#watching || !this.enabled || !this.#waiting.size) return;
		this.#following = setTimeout(() => {
			this.#following = null;
			void this.load(true);
		}, 15_000);
	}

	/**
	 * Photos were just turned on: the station fetches them a few at a time over the next minute or
	 * so. Look again every few seconds, so each appears without a reload, until none has come for
	 * half a minute (or three minutes have gone by: the station may be offline).
	 */
	watch() {
		this.stop();
		this.fetching = true;
		const began = Date.now();
		let seen = Object.keys(this.items).length;
		let since = Date.now();
		this.#watching = setInterval(async () => {
			await this.load(true);
			const now = Object.keys(this.items).length;
			if (now !== seen) {
				seen = now;
				since = Date.now();
			}
			if (Date.now() - began > 180_000 || (now > 0 && Date.now() - since > 30_000)) this.stop();
		}, 3_000);
	}

	stop() {
		if (this.#watching) clearInterval(this.#watching);
		this.#watching = null;
		this.fetching = false;
		this.#follow(); // (birds still waiting are looked in on, more slowly)
	}

	/** After "Wrong photo?": show the new photo (or none) straight away. */
	put(sci: string, photo: PhotoCredit | null) {
		const next = { ...this.items };
		if (photo) next[sci] = photo;
		else delete next[sci];
		this.items = next;
		if (this.#waiting.has(sci)) this.#waiting = new Set([...this.#waiting].filter((name) => name !== sci));
	}
}

export const photos = new Photos();
