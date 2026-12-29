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
 * warning of it (someone worried by a warning may pull the plug). The same goes for a restart that was
 * asked for on this device. Only when the station stays away for longer than that can explain is it said
 * to be out of reach.
 */

import { updated } from '$app/state';
import type { Updating } from './api';

/** How often to ask a station that isn't answering whether it's there again. */
const KNOCK_EVERY_MS = 5000;
/** A page that loads itself again doesn't do so twice within this: nobody is there to stop it. */
const AFRESH_EVERY_MS = 10 * 60 * 1000;
const AFRESH_KEY = 'wrennie.afresh';

/** Why the station is restarting, where this page knows of it: to finish an update, or because someone
 * asked for it here (of Wrennie, of the computer, or to finish restoring a backup). */
export type Restart = 'update' | 'restore' | 'wrennie' | 'computer';

/** How long it may stay away for each before that is a problem. (An update that has to go back to the
 * old version takes some five minutes.) */
const AWAY_MS: Record<Restart, number> = { update: 10 * 60 * 1000, restore: 10 * 60 * 1000, wrennie: 3 * 60 * 1000, computer: 6 * 60 * 1000 };

/** What the pages say of each: the banner, a page that has nothing to show yet, and the Station page. */
const RESTARTING: Record<Restart, { what: string; more: string; title: string; opens: string; listens: string }> = {
	update: {
		what: 'Wrennie is restarting to finish the update.',
		more: 'This page will reconnect when it’s ready.',
		title: 'Wrennie is restarting',
		opens: 'It’s finishing an update. This page will open when Wrennie is ready.',
		listens: 'Listening will start again when the update is done.'
	},
	restore: {
		what: 'Wrennie is restarting to restore your backup.',
		more: 'This page will reconnect when it’s ready.',
		title: 'Wrennie is restarting',
		opens: 'It’s restoring your backup. This page will open when Wrennie is ready.',
		listens: 'Listening will start again when your backup is restored.'
	},
	wrennie: {
		what: 'Wrennie is restarting.',
		more: 'This page will reconnect when it’s ready.',
		title: 'Wrennie is restarting',
		opens: 'This page will open when it’s ready.',
		listens: 'Listening will start again when Wrennie is ready.'
	},
	computer: {
		what: 'The computer is restarting.',
		more: 'This usually takes a minute or two. This page will reconnect when Wrennie is ready.',
		title: 'The computer is restarting',
		opens: 'This usually takes a minute or two. This page will open when Wrennie is ready.',
		listens: 'Listening will start again when Wrennie is ready.'
	}
};
const UPDATING_KEY = 'wrennie.updating';
const ASKED_KEY = 'wrennie.restarting';
/** How often a station that was asked to restart is looked at until it goes, and how many times. */
const WATCH_EVERY_MS = 2000;
const WATCHES = 45;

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
	/** The restart asked for here, until the station is back from it (kept in the browser as well). */
	#asked = $state<{ what: Exclude<Restart, 'update'>; at: number } | null>(null);
	/** It is restarting, and has been away for longer than that explains. */
	#overdue = $state(false);
	#patience: ReturnType<typeof setTimeout> | null = null;
	#watching: ReturnType<typeof setInterval> | null = null;
	/** This page is being loaded again: nothing on it needs to ask before it goes. */
	reloading = false;
	#waiting: ServiceWorker | null = null;
	#knocking: ReturnType<typeof setInterval> | null = null;

	constructor() {
		try {
			const kept = JSON.parse(localStorage.getItem(UPDATING_KEY) ?? 'null');
			if (kept && Math.abs(Date.now() - kept.at) < AWAY_MS.update) this.updating = kept.updating;
			const asked = JSON.parse(localStorage.getItem(ASKED_KEY) ?? 'null');
			if (asked && asked.what in AWAY_MS && Math.abs(Date.now() - asked.at) < AWAY_MS[asked.what as Restart]) this.#asked = asked;
		} catch {
			/* no storage: a page opened just then says that the station isn't answering */
		}
	}

	/** Why the station isn't answering, when that is because it restarts: what to say of it. */
	get restarting() {
		const why = this.#why;
		return this.down && why && !this.#overdue ? { why, ...RESTARTING[why] } : null;
	}

	get #why(): Restart | null {
		return this.updating ? 'update' : (this.#asked?.what ?? null);
	}

	/** The station was asked to restart, and does so within seconds (null: that is over, or it was turned
	 * off instead). It is looked at more often until it goes, so that every page can say so. */
	expect(what: Exclude<Restart, 'update'> | null) {
		this.#asked = what && { what, at: Date.now() };
		try {
			if (this.#asked) localStorage.setItem(ASKED_KEY, JSON.stringify(this.#asked));
			else localStorage.removeItem(ASKED_KEY);
		} catch {
			/* no storage: this page still knows */
		}
		this.#unwatch();
		if (!what) return;
		let looks = 0;
		let looking = false;
		this.#watching = setInterval(async () => {
			if (this.down || ++looks > WATCHES) return this.#unwatch();
			if (looking) return; // (a computer that is off answers nothing at all, for a good while)
			looking = true;
			if (!(await this.knock()) && this.#asked) this.#lost();
			looking = false;
		}, WATCH_EVERY_MS);
	}

	#unwatch() {
		if (this.#watching) clearInterval(this.#watching);
		this.#watching = null;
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

	/** Whether this answer is a gateway's "nothing behind me" (Tailscale's https address, a proxy), given in
	 * the station's place while it is away. (The station's own refusals are JSON.) */
	gateway(res: Response): boolean {
		return res.status >= 502 && res.status <= 504 && !(res.headers.get('Content-Type') ?? '').includes('json');
	}

	/** Every API answer passes through here. */
	saw(res: Response) {
		if (this.gateway(res)) return this.#lost();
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
			if (this.gateway(res)) return false;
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
		this.#unwatch();
		// (One asked for a good while ago has long been and gone: this is something else.)
		if (this.#asked && Date.now() - this.#asked.at >= AWAY_MS[this.#asked.what]) this.expect(null);
		const why = this.#why;
		if (why) {
			const since = why === 'update' || !this.#asked ? Date.now() : this.#asked.at;
			this.#patience = setTimeout(() => (this.#overdue = true), since + AWAY_MS[why] - Date.now());
		}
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
		this.expect(null);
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
