/**
 * Plain-language descriptions of how a bird has been turning up. One wording, used everywhere
 * (docs/INSIGHTS.md, "The words Wrennie uses"). New here, back and gone quiet are Insights →
 * Migration's calls, passed in from `api.movement`, so the Birds page, a bird's page and Insights agree.
 */

import type { Movement, Presence } from './api';

/** The bird's entries in this fortnight's movement, when it has any. */
export interface Moves {
	arrival?: Movement['arrivals'][number] | null;
	gone?: Movement['departed'][number] | null;
}
import { shiftDate, shortDate, time } from './format';

export type Tone = 'moss' | 'ember' | 'quiet';

export interface StatusLabel {
	text: string;
	tone: Tone;
}

export function presenceLabel(p: Presence, lastDate: string | null, moves: Moves = {}): StatusLabel {
	const { arrival, gone } = moves;
	if (arrival?.first_ever) return { text: arrival.faint_before ? 'First confirmed' : 'New here', tone: 'ember' };
	if (arrival?.away_days) return { text: `Back after ${arrival.away_days} days`, tone: 'ember' };
	if (p.heard_today) return { text: 'Heard today', tone: 'moss' };
	if (p.days_last_7 > 0) return { text: `${p.days_last_7} of the last 7 days`, tone: 'moss' };
	if (gone) return { text: gone.departed ? 'Gone for now' : 'Gone quiet', tone: 'quiet' };
	return { text: lastDate ? `Last heard ${shortDate(lastDate)}` : 'Not heard yet', tone: 'quiet' };
}

/** "Today 8:40 AM", "Yesterday 6:12 PM" or "Sep 12". */
export function lastHeard(ms: number, lastDate: string, today: string, tz: string): string {
	if (lastDate === today) return `Today ${time(ms, tz)}`;
	if (lastDate === shiftDate(today, -1)) return `Yesterday ${time(ms, tz)}`;
	return shortDate(lastDate);
}

export const toneClass: Record<Tone, string> = { moss: 'chip-moss', ember: 'chip-ember', quiet: 'chip-quiet' };
