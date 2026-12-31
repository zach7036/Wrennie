/**
 * The two numbers of the station's location, as people write them or copy them from a map:
 * "41.8781", "41,8781", "−87.6298", "87.6298° W", "41°52′41″N". A number that can't be read is never
 * taken for an empty box, which would clear the station's location without a word.
 */

export type Which = 'latitude' | 'longitude';

const LIMIT = { latitude: 90, longitude: 180 };
const ONE = String.raw`[-+]?\d{1,3}(?:[.,]\d+)?`;
const WHOLE = new RegExp(`^(${ONE})$`);
const PARTS = /^([-+]?\d{1,3})[° ]\s*(\d{1,2}(?:[.,]\d+)?)(?:['′ ]\s*(?:(\d{1,2}(?:[.,]\d+)?)["″]?)?)?$/;

const plain = (text: string) =>
	text
		.trim()
		.replace(/[−–—‒﹣－]/g, '-')
		.replace(/[º˚]/g, '°')
		.replace(/[’‘`´]/g, "'")
		.replace(/[“”]|''/g, '"')
		.replace(/^\((.*)\)$/, '$1');

/** Whether a number's sign says one direction and its letter another ("-41.8781 N"): there is no telling
 * which of them was meant. ("-87.6298 W" says the same thing twice.) */
const contrary = (number: string, letter: string) => (/[NE]/.test(letter) ? number.startsWith('-') : number.startsWith('+'));

/** A number as it was typed, and the letter that says its direction, if it has one. */
function sides(said: string, which: Which): { number: string; letter: string | null } {
	const letters = which === 'latitude' ? 'NS' : 'EW';
	const side = new RegExp(`^([${letters}])\\s*(.*)$|^(.*?)\\s*([${letters}])$`, 'i').exec(said);
	return side ? { number: (side[2] ?? side[3]).trim(), letter: (side[1] ?? side[4]).toUpperCase() } : { number: said, letter: null };
}

/** What to say of a number whose sign and letter don't agree (null: they do). */
function atOdds(text: string, which: Which): string | null {
	const { number, letter } = sides(plain(text), which);
	if (!letter || !contrary(number, letter)) return null;
	return `The ${number.startsWith('-') ? 'minus' : 'plus'} sign and the ${letter} don’t agree. Remove the one that’s wrong.`;
}

/** The number a box holds, null for an empty one, undefined when it can't be read as one. */
export function degrees(text: string, which: Which): number | null | undefined {
	let said = plain(text);
	if (said === '') return null;
	const { number: bare, letter } = sides(said, which);
	said = bare;
	const number = (s: string) => Number(s.replace(',', '.'));
	let value: number;
	const whole = WHOLE.exec(said.replace(/\s*°$/, '').replace(/^([-+])\s+/, '$1'));
	const parts = whole ? null : PARTS.exec(said);
	if (whole) value = number(whole[1]);
	else if (parts) {
		const [minutes, seconds] = [number(parts[2]), number(parts[3] ?? '0')];
		if (minutes >= 60 || seconds >= 60) return undefined;
		value = (Math.abs(number(parts[1])) + minutes / 60 + seconds / 3600) * (parts[1].startsWith('-') ? -1 : 1);
		value = Math.round(value * 1e6) / 1e6;
	} else return undefined;
	if (letter && contrary(said, letter)) return undefined;
	if (letter === 'S' || letter === 'W') value = -Math.abs(value);
	return Math.abs(value) <= LIMIT[which] ? value : undefined;
}

/** Both numbers, when both were pasted into one box ("41.8781, -87.6298", as maps copy them). */
export function pair(text: string): { latitude: string; longitude: string } | null {
	const said = plain(text);
	if (!/[.,]\d|[°NSEW]/i.test(said)) return null; // ("41, 88" is as likely one number, mistyped)
	const ways = [
		/^(.*?[\d°'"NS])\s*[,;]\s+(\S.*)$/i, // 41.8781, -87.6298 · 41,8781; -87,6298
		/^([^,;]*?\.\d+[^,;\s]*)\s*[,;\s]\s*(\S.*\..*)$/, // 41.8781,-87.6298 · 41.8781 -87.6298
		/^(.+[NS])\s+(.+[EW])$/i // 41.8781° N 87.6298° W
	];
	for (const way of ways) {
		const cut = way.exec(said);
		const [latitude, longitude] = cut ? [degrees(cut[1], 'latitude'), degrees(cut[2], 'longitude')] : [];
		if (typeof latitude === 'number' && typeof longitude === 'number') return { latitude: String(latitude), longitude: String(longitude) };
	}
	return null;
}

/** What to say of each box that stands in the way of saving. */
export function problems(latitude: string, longitude: string): Partial<Record<Which, string>> {
	const out: Partial<Record<Which, string>> = {};
	const [lat, lon] = [degrees(latitude, 'latitude'), degrees(longitude, 'longitude')];
	const odds = { latitude: atOdds(latitude, 'latitude'), longitude: atOdds(longitude, 'longitude') };
	if (odds.latitude) out.latitude = odds.latitude;
	else if (lat === undefined) out.latitude = 'Enter a number from −90 to 90, like 41.8781.';
	else if (lat === null && lon !== null) out.latitude = 'Enter the latitude as well.';
	if (odds.longitude) out.longitude = odds.longitude;
	else if (lon === undefined) out.longitude = 'Enter a number from −180 to 180, like −87.6298.';
	else if (lon === null && lat !== null) out.longitude = 'Enter the longitude as well.';
	return out;
}

/** Minutes a time zone is ahead of UTC on a day. */
function ahead(zone: string, day: Date): number {
	const at = (timeZone: string) => new Date(day.toLocaleString('en-US', { timeZone })).getTime();
	return Math.round((at(zone) - at('UTC')) / 60_000);
}

/**
 * The number that was probably meant, when the time zone says a minus sign was left out (or put in):
 * 87.63 in a Chicago time zone is a place in China, where a station would expect China's birds.
 */
export function signDoubt(latitude: string, longitude: string, zone: string): { which: Which; meant: number } | null {
	const [lat, lon] = [degrees(latitude, 'latitude'), degrees(longitude, 'longitude')];
	if (typeof lat !== 'number' || typeof lon !== 'number' || !/^[A-Z][A-Za-z]+\//.test(zone) || zone.startsWith('Etc/')) return null;
	let january: number, july: number;
	try {
		const year = new Date().getUTCFullYear();
		january = ahead(zone, new Date(Date.UTC(year, 0, 15)));
		july = ahead(zone, new Date(Date.UTC(year, 6, 15)));
	} catch {
		return null; // a zone this browser doesn't know
	}
	const middle = Math.min(january, july) / 4; // (the sun is overhead at noon here, give or take)
	const away = (degree: number) => Math.abs(((degree - middle + 540) % 360) - 180);
	if (away(lon) > 50 && away(-lon) < 35) return { which: 'longitude', meant: -lon };
	// Where clocks change, summer time says which half of the world it is.
	if (Math.abs(lat) > 15 && january !== july && lat > 0 !== july > january) return { which: 'latitude', meant: -lat };
	return null;
}
