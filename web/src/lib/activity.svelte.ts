/**
 * Live activity for the menu down the left of the app: the day's latest visits, a line each, so
 * what the station is hearing is in sight on every page (as it was in the old app's menu, which
 * its owner missed). Today and Live show the same thing as their own, larger, and
 * the menu leaves it to them there.
 *
 * It is read from the same answer as the Today page (kept by the installed app for when the
 * station can't be reached), again when a bird is heard and once a minute; and only while the
 * menu is showing it.
 */
import { api, type NowVisit } from './api';
import { live } from './live.svelte';

class Activity {
	visits = $state<NowVisit[]>([]);
	/** How long after its last call a visit is still under way. */
	gapMs = $state(0);
	/** The station's clock when it answered, and this device's when the answer came. */
	generated = $state(0);
	arrived = $state(0);
	/** This device's clock, ticking on, so that "now" stops being said by itself. */
	clock = $state(Date.now());
	loaded = $state(false);
	#watchers = 0;
	#stop: (() => void) | null = null;

	/** The station's time now, as near as this device can tell. */
	get stationNow(): number {
		return this.generated ? this.generated + (this.clock - this.arrived) : 0;
	}

	async refresh() {
		try {
			const now = await api.now();
			this.visits = now.activity?.visits ?? [];
			this.gapMs = now.activity?.gap_ms ?? 0;
			this.generated = now.generated_utc_ms;
			this.arrived = this.clock = Date.now();
			this.loaded = true;
		} catch {
			/* the station isn't answering: what was last known stays, and the app's banner says so */
		}
	}

	/** An answer may have changed what it lists: read it again, if anything is showing it. */
	again() {
		if (this.#watchers) void this.refresh();
	}

	/** Keep it fresh for as long as something shows it; returns what to call when it no longer does. */
	watch(): () => void {
		if (++this.#watchers === 1) {
			void this.refresh();
			let pending: ReturnType<typeof setTimeout> | null = null;
			const off = live.subscribe(() => {
				pending ??= setTimeout(() => {
					pending = null;
					void this.refresh();
				}, 2500);
			});
			const timer = setInterval(() => void this.refresh(), 60_000);
			const beat = setInterval(() => (this.clock = Date.now()), 20_000);
			this.#stop = () => {
				off();
				clearInterval(timer);
				clearInterval(beat);
				if (pending) clearTimeout(pending);
			};
		}
		return () => {
			if (--this.#watchers === 0) {
				this.#stop?.();
				this.#stop = null;
			}
		};
	}
}

export const activity = new Activity();
