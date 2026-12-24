/**
 * How recordings are played for whoever is listening: lowered in pitch, louder, with rumble or hiss
 * left out, at full or half speed. The aids are that person's own (kept with their account, so
 * they follow them to every device); they change only what is heard, never what the station
 * detects or keeps. Speed is for the moment, and starts at full each time the app opens.
 */

import type { ListeningAids } from './api';
import { prefs } from './prefs.svelte';

export const NO_AIDS: ListeningAids = { pitch: 0, boost_db: 0, low_cut_hz: 0, high_cut_hz: 0 };

export const PITCHES = [
	{ value: 0, label: 'As it is' },
	{ value: -6, label: 'Half an octave lower' },
	{ value: -12, label: 'An octave lower' },
	{ value: -18, label: 'An octave and a half lower' },
	{ value: -24, label: 'Two octaves lower' }
];
export const BOOSTS = [
	{ value: 0, label: 'Off' },
	{ value: 6, label: '+6 dB' },
	{ value: 12, label: '+12 dB' },
	{ value: 18, label: '+18 dB' },
	{ value: 24, label: '+24 dB' }
];
export const LOW_CUTS = [
	{ value: 0, label: 'Off' },
	{ value: 250, label: 'Below 250 Hz' },
	{ value: 500, label: 'Below 500 Hz' },
	{ value: 1000, label: 'Below 1 kHz' },
	{ value: 1500, label: 'Below 1.5 kHz' }
];
export const HIGH_CUTS = [
	{ value: 0, label: 'Off' },
	{ value: 8000, label: 'Above 8 kHz' },
	{ value: 4000, label: 'Above 4 kHz' },
	{ value: 2000, label: 'Above 2 kHz' }
];

class Player {
	/** 1, or 0.5 for half speed (an octave lower too, as a slowed tape is). */
	speed = $state(1);

	get aids(): ListeningAids {
		return { ...NO_AIDS, ...prefs.own.listening };
	}

	/** Whether anything changes what a recording sounds like right now. */
	get active(): boolean {
		const a = this.aids;
		return a.pitch !== 0 || a.boost_db !== 0 || a.low_cut_hz !== 0 || a.high_cut_hz !== 0 || this.speed !== 1;
	}

	set<K extends keyof ListeningAids>(key: K, value: ListeningAids[K]) {
		const next = { ...this.aids, [key]: value };
		const plain = (Object.keys(NO_AIDS) as (keyof ListeningAids)[]).every((k) => next[k] === NO_AIDS[k]);
		prefs.choose('listening', plain ? null : next);
	}

	reset() {
		prefs.choose('listening', null);
		this.speed = 1;
	}

	/** The address of a recording as this person hears it. */
	heard(src: string): string {
		const pitch = this.aids.pitch;
		return pitch ? `${src}${src.includes('?') ? '&' : '?'}pitch=${pitch}` : src;
	}

	/** The address to download a recording from, in a given form. */
	download(src: string, format: string): string {
		const params = [`format=${format}`, 'download=true'];
		if (this.aids.pitch) params.push(`pitch=${this.aids.pitch}`);
		return `${src}${src.includes('?') ? '&' : '?'}${params.join('&')}`;
	}
}

export const player = new Player();
