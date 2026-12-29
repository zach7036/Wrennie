/**
 * Whether the station is answering this device. While it isn't, the app shows what the station
 * said a while ago where the service worker kept it, says so plainly, and knocks now and then so
 * it can say the moment the station answers again.
 *
 * Also: whether the station was updated while this page was open. The page then belongs to the
 * version before, and may ask the station for what it no longer says (a page left open over two
 * updates stayed on its placeholder for good). So the station is asked which version of
 * the app it has whenever the live feed comes back (as after its restart), when the page is looked
 * at again, and every few minutes. A page of the version before says so, and the next page opened
 * is loaded afresh (routes/+layout.svelte). This works at a plain http address too, where a browser
 * has no service worker to tell of a new version.
 *
 * And: whether an update is being installed. The station restarts at the end of one, so it doesn't
 * answer for a while, and that is as it should be: the app says what is going on instead of
 * warning of it (someone worried by a warning may pull the plug). Only when the station stays away
 * for longer than an update can explain is it said to be out of reach.
 */

import { updated } from '$app/state';
import type { Updating } from './api';

/** How often to ask a station that isn't answering whether it's there again. */
const KNOCK_EVERY_MS = 5000;
/** A page that loads itself again doesn't do so twice within this: nobody is there to stop it. */
const AFRESH_EVERY_MS = 10 * 60 * 1000;
const AFRESH_KEY = 'wrennie.afresh';
/** How long a station that was being updated may stay away before that is a problem. (One that has to
 * go back to its old version is away for some five minutes.) */
const AWAY_MS = 10 * 60 * 1000;
const UPDATING_KEY = 'wrennie.updating';

class Connectivity {
	/** When the answers on screen were fetched, while the station can't be reached. */
	keptAt = $state<number | null>(null);
	/** The station isn't answering: it's off or restarting, or this device has left its network. */
	down = $state(false);
	/** It wasn't answering and now is: what's on screen may be old, or missing, until it's loaded again. */
	back = $state(false);
	/** The update being installed, as the station last said it. It is kept in the browser too, for a page
	 * opened (or loaded again) while the station restarts. */
	updating = $state<Updating | null>(null);
	/** It was being updated, and has been away for longer than that explains. */
	#overdue = $state(false);
	#patience: ReturnType<typeof setTimeout> | null = null;
	/** This page is being loaded again: nothing on it needs to ask before it goes. */
	reloading = false;
	#waiting: ServiceWorker | null = null;
	#knocking: ReturnType<typeof setInterval> | null = null;

	constructor() {
		try {
			const kept = JSON.parse(localStorage.getItem(UPDATING_KEY) ?? 'null');
			if (kept && Math.abs(Date.now() - kept.at) < AWAY_MS) this.updating = kept.updating;
		} catch {
			/* no storage: a page opened just then says that the station isn't answering */
		}
	}

	/** The station isn't answering because it restarts, at the end of an update. */
	get restarting(): boolean {
		return this.down && this.updating !== null && !this.#overdue;
	}

	/** The station said whether an update is being installed. */
	sawUpdating(updating: Updating | null) {
		this.updating = updating;
		try {
			if (updating) localStorage.setItem(UPDATING_KEY, JSON.stringify({ at: Date.now(), updating }));
			else localStorage.removeItem(UPDATING_KEY);
		} catch {
			/* no storage: this page still knows */
		}
	}

	/** The station was updated since this page was loaded: it has a newer version of the app. */
	get outdated(): boolean {
		return updated.current;
	}

	/** Ask the station whether it has a newer version of the app than this page. */
	async check(): Promise<boolean> {
		return updated.current || (await updated.check());
	}

	/** Every API answer passes through here. */
	saw(res: Response) {
		if (res.headers.get('X-Wrennie-Offline')) {
			const at = Number(res.headers.get('X-Wrennie-Kept-At'));
			this.keptAt = Number.isFinite(at) && at > 0 ? at : Date.now();
			this.#lost();
		} else {
			this.keptAt = null;
			this.#found();
		}
	}

	/** A request got no answer at all. */
	unanswered() {
		this.#lost();
	}

	/** Ask the station whether it's there. (Its health is never kept, so the answer is its own.) */
	async knock(): Promise<boolean> {
		try {
			const res = await fetch('/api/v2/health', { cache: 'no-store', headers: { Accept: 'application/json' } });
			// A gateway's "nothing behind me" is something else answering in the station's place.
			if (res.status >= 502 && res.status <= 504) return false;
		} catch {
			return false;
		}
		this.keptAt = null;
		this.#found();
		return true;
	}

	/** The person has seen that the station is back (they moved on, or loaded the page again). */
	settled() {
		this.back = false;
	}

	#lost() {
		this.back = false;
		if (this.down) return;
		this.down = true;
		if (this.updating) this.#patience = setTimeout(() => (this.#overdue = true), AWAY_MS);
		this.#knocking = setInterval(() => void this.knock(), KNOCK_EVERY_MS);
	}

	#found() {
		if (this.#knocking) clearInterval(this.#knocking);
		this.#knocking = null;
		if (this.#patience) clearTimeout(this.#patience);
		this.#patience = null;
		this.#overdue = false;
		if (!this.down) return;
		this.down = false;
		// (It restarted, so the new version runs by now. The station says shortly how it stands.)
		if (this.updating) this.updating = { ...this.updating, stage: 'finishing' };
		this.back = true;
		void this.check(); // it may have been away to be updated
	}

	/** Watch for a new version of the app: from the station itself, and from the service worker
	 * SvelteKit registers where the browser allows one (https). */
	async watch() {
		document.addEventListener('visibilitychange', () => document.visibilityState === 'visible' && void this.check());
		if (!('serviceWorker' in navigator)) return;
		const registration = await navigator.serviceWorker.getRegistration();
		if (!registration) return;
		const offer = async (worker: ServiceWorker | null) => {
			if (!worker || !navigator.serviceWorker.controller) return;
			this.#waiting = worker;
			// (A page that is of the new version already has nothing to be asked.)
			if (!(await this.check())) worker.postMessage('skip-waiting');
		};
		void offer(registration.waiting);
		registration.addEventListener('updatefound', () => {
			const next = registration.installing;
			next?.addEventListener('statechange', () => next.state === 'installed' && void offer(next));
		});
		navigator.serviceWorker.addEventListener('controllerchange', async () => {
			if (!this.reloading && (await this.check())) this.#load();
		});
		// Look for a new version now and then (a station's app changes when it's updated).
		setInterval(() => registration.update().catch(() => {}), 30 * 60 * 1000);
	}

	#load() {
		this.reloading = true;
		location.reload();
	}

	/** The person chose to use the new version, or opened another page of it. */
	reload() {
		this.#waiting?.postMessage('skip-waiting');
		this.#load();
	}

	/** Load the page again with nobody asked: one that couldn't be drawn, or a display on a wall. */
	afresh() {
		try {
			if (Date.now() - Number(sessionStorage.getItem(AFRESH_KEY) ?? 0) < AFRESH_EVERY_MS) return;
			sessionStorage.setItem(AFRESH_KEY, String(Date.now()));
		} catch {
			return; // no storage to tell that it just did: the page says what to do instead
		}
		this.reload();
	}

	/** Signed out: nothing of theirs stays in the browser. */
	forget() {
		navigator.serviceWorker?.controller?.postMessage('forget');
		if ('caches' in globalThis) caches.delete('wrennie-data-v1').catch(() => {});
	}
}

export const connectivity = new Connectivity();
