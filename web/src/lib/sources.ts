/** Microphones and streams being edited (Settings → Listening and the setup wizard). */

import type { SourceProbe, SourceSetting } from './api';

export type SourceRow = SourceSetting & { key: number; probe?: SourceProbe | 'testing' };

let nextKey = 0;

/** Rows to edit from saved sources. A saved password is never sent back: ``password_set`` says there is one. */
export const toRows = (sources: SourceSetting[]): SourceRow[] => sources.map((src) => ({ ...src, password: null, key: nextKey++ }));

/** A new microphone or stream, named so it doesn't clash with the others. */
export function newRow(kind: 'alsa' | 'stream', rows: SourceRow[]): SourceRow {
	const base = kind === 'alsa' ? 'Microphone' : 'Stream';
	const taken = new Set(rows.map((r) => r.name.toLowerCase()));
	let name = base;
	for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${base} ${n}`;
	return { key: nextKey++, name, kind, device: 'default', url: '', enabled: true, delay_s: 0, channel: 'mix', username: null, password: null, password_set: false };
}

/** What is saved for a row (``password``: null keeps the saved one, '' forgets it, text replaces it). */
export const plainSource = (r: SourceRow) => ({
	name: r.name,
	kind: r.kind,
	device: r.device,
	url: r.url,
	enabled: r.enabled,
	delay_s: Number(r.delay_s) || 0,
	channel: r.channel ?? 'mix',
	username: r.username ?? null,
	password: r.password ?? null
});

export const sameSources = (rows: SourceRow[], saved: SourceSetting[]) =>
	JSON.stringify(rows.map(plainSource)) === JSON.stringify(toRows(saved).map(plainSource));
