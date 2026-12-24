/**
 * How the app looks and reads for whoever is using it: the theme, a 12- or 24-hour clock, how
 * numbers are written, °C or °F and the wind's unit.
 *
 * Each choice follows, in order: what this person chose for themselves (kept with their account,
 * so it's the same wherever they sign in), what the station's admins chose for everyone
 * (Settings → Appearance & units), and otherwise this device's own customs. A copy stays on the
 * device so the app looks right before the station answers; for a share link's visitor, who has no
 * account, that copy is all there is.
 */

import { GUIDES, api, session, type Me, type Preferences, type StationAppearance } from './api';

export type ThemeMode = 'auto' | 'light' | 'dark';
export type Clock = '12' | '24';
export type Numbers = 'point' | 'comma' | 'space';
export type Temperature = 'c' | 'f';
export type Wind = 'mph' | 'kmh' | 'ms';

const KEY = 'wrennie.prefs';
const THEME_KEY = 'wrennie.theme'; // read by app.html before the first paint

const FAHRENHEIT_REGIONS = new Set(['US', 'LR', 'MM', 'BS', 'BZ', 'KY', 'PW', 'FM', 'MH', 'PR', 'GU', 'VI', 'AS', 'MP', 'UM']);
const MILES_REGIONS = new Set(['US', 'GB', 'LR', 'MM', 'PR', 'GU', 'VI', 'AS', 'MP', 'UM']);

/** What this device is set up for (its language and region), for choices nobody has made. */
function deviceCustoms(): { clock: Clock; numbers: Numbers; temperature: Temperature; wind: Wind } {
	const out: { clock: Clock; numbers: Numbers; temperature: Temperature; wind: Wind } = { clock: '12', numbers: 'point', temperature: 'c', wind: 'kmh' };
	try {
		out.clock = new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions().hour12 ? '12' : '24';
		const parts = new Intl.NumberFormat().formatToParts(12345.6);
		const decimal = parts.find((p) => p.type === 'decimal')?.value ?? '.';
		const group = parts.find((p) => p.type === 'group')?.value ?? ',';
		out.numbers = decimal === '.' ? 'point' : /\s/.test(group) ? 'space' : 'comma';
		const region = new Intl.Locale(navigator.language).maximize().region;
		if (region) {
			out.temperature = FAHRENHEIT_REGIONS.has(region) ? 'f' : 'c';
			out.wind = MILES_REGIONS.has(region) ? 'mph' : 'kmh';
		}
	} catch {
		/* an old browser: the plain defaults */
	}
	return out;
}

const NOTHING_CHOSEN: StationAppearance = { theme: null, temperature: null, wind: null, clock: null, numbers: null, guides: [...GUIDES] };

class Prefs {
	/** What this person chose for themselves; a missing choice follows the station's. */
	own = $state<Preferences>({});
	/** What the station's admins chose for everyone; null follows each device. */
	station = $state<StationAppearance>({ ...NOTHING_CHOSEN });
	/** Whether choices are kept with an account (otherwise only on this device). */
	account = $state(false);
	/** Why the last choice couldn't be kept with the account, if it couldn't. */
	error = $state<string | null>(null);
	readonly device = deviceCustoms();
	#saving: Promise<unknown> = Promise.resolve();
	/** This browser's choices from before accounts kept them, not handed over to an account yet. */
	#fromBefore = false;

	constructor() {
		try {
			const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null');
			if (saved && typeof saved === 'object') this.own = saved;
			else {
				// First run since choices moved here: bring along what this browser remembered.
				const theme = localStorage.getItem(THEME_KEY);
				if (theme === 'light' || theme === 'dark') this.own.theme = theme;
				this.#fromBefore = Object.keys(this.own).length > 0;
			}
		} catch {
			/* private mode or storage blocked: nothing remembered */
		}
	}

	get clock(): Clock {
		return this.own.clock ?? this.station.clock ?? this.device.clock;
	}
	get numbers(): Numbers {
		return this.own.numbers ?? this.station.numbers ?? this.device.numbers;
	}
	get temperature(): Temperature {
		return this.own.temperature ?? this.station.temperature ?? this.device.temperature;
	}
	get wind(): Wind {
		return this.own.wind ?? this.station.wind ?? this.device.wind;
	}
	/** Light, dark, or whatever the device is set to. */
	get theme(): ThemeMode {
		return this.own.theme ?? this.station.theme ?? 'auto';
	}

	/** What the station is told with every request, so the sentences it writes read this person's way. */
	get formats(): string {
		return `clock=${this.clock};numbers=${this.numbers};temperature=${this.temperature};wind=${this.wind}`;
	}

	/** The station said who this is: take up its choices, and theirs if they have an account. */
	adopt(me: Me) {
		const appearance = me.appearance;
		if (!appearance) return;
		this.station = { ...NOTHING_CHOSEN, ...appearance.station };
		this.account = me.kind === 'user';
		if (this.account) {
			// The account's choices win. What this browser remembered from before accounts kept
			// them (see the constructor) is handed over once, to an account that has chosen nothing.
			if (this.#fromBefore && Object.keys(appearance.prefs).length === 0) this.#keep();
			else this.own = { ...appearance.prefs };
			this.#fromBefore = false;
			this.#remember();
		}
		this.#applyTheme();
	}

	/** Choose something for yourself; ``null`` goes back to following the station. */
	choose<K extends keyof Preferences>(key: K, value: Preferences[K] | null) {
		const next = { ...this.own };
		if (value === null || value === undefined) delete next[key];
		else next[key] = value;
		this.own = next;
		this.#fromBefore = false;
		this.#remember();
		if (key === 'theme') this.#applyTheme();
		if (this.account) this.#keep();
	}

	/** The station's choices changed (an admin saved Settings → Appearance & units). */
	stationChose(appearance: StationAppearance) {
		this.station = { ...NOTHING_CHOSEN, ...appearance };
		this.#applyTheme();
	}

	#remember() {
		try {
			localStorage.setItem(KEY, JSON.stringify(this.own));
		} catch {
			/* not remembered on this device, but still applied */
		}
	}

	/** Keep the choices with the account, one save at a time so the last one wins. */
	#keep() {
		const prefs = { ...this.own };
		this.#saving = this.#saving
			.then(() => api.savePrefs(prefs))
			.then(
				() => (this.error = null),
				(e) => (this.error = e instanceof Error ? e.message : String(e))
			);
	}

	#applyTheme() {
		const mode = this.theme;
		const root = document.documentElement;
		if (mode === 'auto') delete root.dataset.theme;
		else root.dataset.theme = mode;
		try {
			if (mode === 'auto') localStorage.removeItem(THEME_KEY);
			else localStorage.setItem(THEME_KEY, mode);
		} catch {
			/* storage unavailable */
		}
	}
}

export const prefs = new Prefs();

session.formats = () => prefs.formats;
