/**
 * Where, on a chart, the station moved to Wrennie: from that day its birds are named by another
 * model (BirdNET V3.0 instead of V2.4), which hears some birds better and some less well. A step in
 * a line there may be the model's and not the birds', so charts that cross the day mark it, and say
 * so once (components/insights/MoveNote.svelte).
 */
import { station } from './station.svelte';

const DAY = 86_400_000;
const utc = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

/**
 * The place of the move in a row of days, of weeks (by their first day) or of months ("2026-12"),
 * oldest first. Null when it isn't in it, or has nothing before it to be compared with.
 */
export function movedAt(xs: (string | number)[], on: string | null | undefined = station.info?.moved_on): number | null {
	if (!on || xs.length < 2) return null;
	const all = xs.map(String);
	if (all.every((x) => /^\d{4}-\d{2}$/.test(x))) {
		const at = all.indexOf(on.slice(0, 7));
		return at > 0 ? at : null;
	}
	if (!all.every((x) => /^\d{4}-\d{2}-\d{2}$/.test(x))) return null;
	const last = all.length - 1;
	let at = -1;
	while (at < last && all[at + 1] <= on) at++;
	if (at < 1) return null;
	// (The last one lasts as long as the one before it did: a move after that isn't on the chart.)
	if (at === last && utc(on) >= utc(all[last]) + (utc(all[last]) - utc(all[last - 1]))) return null;
	return at;
}

/** Which day of ``year`` the move was on (0: January 1), or null when it was in another year. */
export function movedIn(year: number, on: string | null | undefined = station.info?.moved_on): number | null {
	if (!on || Number(on.slice(0, 4)) !== year) return null;
	return Math.round((utc(on) - Date.UTC(year, 0, 1)) / DAY);
}

/** The month of ``year`` (0: January) the move was in, when there is a month before it. */
export function monthMoved(year: number, on: string | null | undefined = station.info?.moved_on): number | null {
	if (!on || Number(on.slice(0, 4)) !== year) return null;
	const month = Number(on.slice(5, 7)) - 1;
	return month > 0 ? month : null;
}
