/**
 * What's new in Wrennie: said once to each person, the first time they open the app after a new
 * version is installed, and there to read again on the Station page. The station keeps track of
 * who has been told (so it is said once, whichever device they open), and writes the notes. Whoever set
 * the station up is welcomed with the main things Wrennie does, the first time they open it.
 */

import { api, type WhatsNewNote } from './api';

class WhatsNew {
	/** The notes on show, as the station orders them (none: nothing is showing). */
	showing = $state<WhatsNewNote[]>([]);
	/** They are being read again, from the Station page: there is nothing to mark as read. */
	again = $state(false);
	/** Wrennie is new to this person: nothing was updated, and there is nothing they looked at last. */
	first = $state(false);
	/** The version installed. */
	version = $state('');
	#looked: Promise<void> | null = null;

	/** Once per opening of the app: is there anything this person hasn't been told? */
	look(): Promise<void> {
		return (this.#looked ??= this.#ask());
	}

	async #ask() {
		try {
			const said = await api.whatsNew();
			this.version = said.version;
			if (said.unread.length && !this.showing.length) {
				this.again = false;
				this.first = said.first ?? false;
				this.showing = said.unread;
			}
		} catch {
			this.#looked = null; // not answering: asked again when the app is next opened
		}
	}

	/** Every version's notes, asked for by name. */
	async readAgain() {
		const said = await api.whatsNew();
		this.version = said.version;
		this.again = true;
		this.first = false;
		this.showing = said.notes;
	}

	/** Read: it isn't shown again until another version is installed. */
	async close() {
		const told = !this.again && this.showing.length > 0;
		this.showing = [];
		if (!told) return;
		try {
			await api.sawWhatsNew();
		} catch {
			/* not answering: it is said again next time, which is no harm */
		}
	}
}

export const whatsNew = new WhatsNew();
