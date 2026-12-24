/**
 * A spreadsheet file made on this device from what a page is showing: comma-separated, the way
 * Excel, Numbers, LibreOffice and Google Sheets all read it. Nothing here depends on how a person
 * likes numbers or times shown: a spreadsheet wants them plain.
 */

/**
 * One field: quoted when it holds a comma, a quote or a line break. Text a spreadsheet would take
 * for a formula (it starts with =, +, - or @) gets a leading apostrophe, so it stays text.
 */
export function csvField(value: string | number): string {
	let v = String(value);
	if (typeof value === 'string' && /^[=+\-@\t\r]/.test(v)) v = `'${v}`;
	return /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export const toCsv = (rows: (string | number)[][]): string => rows.map((r) => r.map(csvField).join(',')).join('\r\n') + '\r\n';

const clocks = new Map<string, Intl.DateTimeFormat>();

/** A moment as a spreadsheet reads it, on the station's clock: 2026-10-01 08:05. */
export function stamp(ms: number, tz: string): string {
	let clock = clocks.get(tz);
	if (!clock) {
		clock = new Intl.DateTimeFormat('en-CA', {
			timeZone: tz,
			year: 'numeric',
			month: '2-digit',
			day: '2-digit',
			hour: '2-digit',
			minute: '2-digit',
			hourCycle: 'h23'
		});
		clocks.set(tz, clock);
	}
	const parts = clock.formatToParts(ms);
	const part = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
	return `${part('year')}-${part('month')}-${part('day')} ${part('hour')}:${part('minute')}`;
}

/** Hand `text` to the person as a file called `name`. The mark at its start tells Excel it is UTF-8. */
export function saveCsv(name: string, text: string): void {
	const mark = String.fromCharCode(0xfeff);
	const url = URL.createObjectURL(new Blob([mark, text], { type: 'text/csv;charset=utf-8' }));
	const a = document.createElement('a');
	a.href = url;
	a.download = name;
	document.body.append(a);
	a.click();
	a.remove();
	setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
