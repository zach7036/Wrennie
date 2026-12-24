/**
 * The tip about a bird that is often wrong: give just that bird a higher score. The station says
 * when it is time (once for each admin, and once for a bird that comes to be often wrong later) and
 * which birds to name; Settings → Detection opens it again.
 */

import { api, type ScoreTipInfo } from './api';

class ScoreTip {
	/** What the tip says, once it is time to give it; it waits for a page it may rise on. */
	due = $state<ScoreTipInfo | null>(null);
	/** It was asked for by name: there is nothing to mark as read. */
	again = $state(false);
	#looked = false;

	/** Is it time? Asked once per opening of the app, and again when someone leaves Review. */
	async look(anew = false) {
		if ((this.#looked && !anew) || this.due) return;
		this.#looked = true;
		try {
			const said = await api.scoreTip();
			if (said.show && !this.due) {
				this.again = false;
				this.due = said;
			}
		} catch {
			/* not answering: asked again when the app is next opened */
		}
	}

	async readAgain() {
		const said = await api.scoreTip().catch(() => null);
		if (!said) return;
		this.again = true;
		this.due = said;
	}

	async close() {
		const said = this.again ? null : this.due;
		this.due = null;
		if (!said) return;
		await api.sawScoreTip(said.birds.map((b) => b.species_id)).catch(() => {}); // (else it is said again next time)
	}
}

export const scoreTip = new ScoreTip();
