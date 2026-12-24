/** Whether "Search everything" is open, and the birds it can find (asked for once it's first opened). */

import { api } from './api';
import type { Bird } from './search';

const FRESH_MS = 5 * 60 * 1000;

class SearchUI {
	open = $state(false);
	birds = $state<Bird[]>([]);
	#loadedAt = 0;

	show() {
		this.open = true;
		if (Date.now() - this.#loadedAt > FRESH_MS) {
			this.#loadedAt = Date.now();
			api.species('name').then(
				(list) => (this.birds = list.items.map(({ species_id, common_name, sci_name }) => ({ species_id, common_name, sci_name }))),
				() => (this.#loadedAt = 0) // try again next time
			);
		}
	}

	hide() {
		this.open = false;
	}

	toggle() {
		if (this.open) this.hide();
		else this.show();
	}
}

export const searchUI = new SearchUI();
