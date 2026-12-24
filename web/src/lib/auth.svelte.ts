/**
 * Who is using the app: signed in (with a role), visiting through a share link, or nobody yet.
 * The station decides what each may do (engine/src/wrennie/auth/policy.py); the app only hides what
 * someone can't use.
 */

import { connectivity } from './connectivity.svelte';
import { api, session, type Level, type Me } from './api';
import { prefs } from './prefs.svelte';

const ORDER: Level[] = ['public', 'guest', 'viewer', 'member', 'admin'];

class Auth {
	me = $state<Me | null>(null);
	/** Set when the station answers 401: whoever was here is signed out. */
	expired = $state(false);
	/** Bumped by every sign-in, setup, share link or sign-out, so a slower lookup can't undo it. */
	#changes = 0;

	constructor() {
		session.csrf = () => this.me?.csrf ?? null;
		session.signedOut = () => {
			if (this.me && this.me.kind !== 'anonymous') this.expired = true;
		};
	}

	get loaded(): boolean {
		return this.me !== null;
	}

	get signedIn(): boolean {
		return !!this.me && this.me.kind !== 'anonymous';
	}

	get guest(): boolean {
		return this.me?.kind === 'guest';
	}

	/** Whether the current person may do what needs ``level``. */
	can(level: Exclude<Level, 'public'>): boolean {
		return ORDER.indexOf(this.me?.level ?? 'public') >= ORDER.indexOf(level);
	}

	/** Whether they may hear the live microphone (a share link may not include it). */
	get canListen(): boolean {
		return this.can('viewer') || !!this.me?.can_listen;
	}

	get name(): string {
		return this.me?.user?.display_name ?? (this.guest ? 'Visitor' : '');
	}

	/** Ask the station who this is (kept only if nobody signed in or out while it was asking). */
	async load(): Promise<Me> {
		const before = this.#changes;
		const me = await api.me();
		if (this.#changes === before) {
			this.me = me;
			this.expired = false;
			prefs.adopt(me);
		}
		return this.me ?? me;
	}

	#became(me: Me) {
		this.#changes++;
		this.me = me;
		this.expired = false;
		prefs.adopt(me);
	}

	async login(name: string, password: string) {
		this.#became(await api.login(name, password));
	}

	async setup(body: { code: string; name: string; display_name?: string; password: string }) {
		this.#became(await api.setup(body));
	}

	async openShareLink(token: string) {
		this.#became(await api.openShareLink(token));
	}

	async logout() {
		try {
			await api.logout();
		} finally {
			connectivity.forget(); // nothing of theirs stays in this browser
			this.#became(await api.me());
		}
	}
}

export const auth = new Auth();
