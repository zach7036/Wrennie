import { longDate, number, plural } from '$lib/format';
import type { YearPage, YearSummary } from '$lib/insights';

// A year at the station as a picture to share (1080 × 1350, the shape phones and social apps
// show whole). It's drawn here in the browser from numbers the page already has, so making one
// sends nothing anywhere; sharing it is up to the person holding the phone.

const W = 1080;
const H = 1350;
const LEFT = 96;
// The app's forest colours, as plain hex so every browser's canvas takes them.
const INK = '#19221d';
const PAPER = '#f8f5f0';
const MOSS = '#7bc495';

function wrap(ctx: CanvasRenderingContext2D, text: string, width: number): string[] {
	const lines: string[] = [];
	let line = '';
	for (const word of text.split(' ')) {
		const next = line ? `${line} ${word}` : word;
		if (line && ctx.measureText(next).width > width) {
			lines.push(line);
			line = word;
		} else line = next;
	}
	if (line) lines.push(line);
	return lines;
}

/** Small capitals, spaced out (a browser too old for canvas letter-spacing just sets them tight). */
function spaced(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, px: number) {
	ctx.letterSpacing = `${px}px`;
	ctx.fillText(text, x, y);
	ctx.letterSpacing = '0px';
}

export async function yearImage(
	y: YearSummary,
	opts: { station: string; current: boolean; champions?: YearPage['champions'] }
): Promise<Blob> {
	const css = getComputedStyle(document.documentElement);
	const serif = css.getPropertyValue('--serif').trim() || 'Georgia, serif';
	const sans = css.getPropertyValue('--sans').trim() || 'system-ui, sans-serif';
	const mono = css.getPropertyValue('--mono').trim() || 'monospace';
	// The page's fonts may not have been needed at these weights yet.
	await Promise.all([
		document.fonts.load(`400 280px ${serif}`),
		document.fonts.load(`italic 400 44px ${serif}`),
		document.fonts.load(`500 38px ${sans}`),
		document.fonts.load(`400 24px ${mono}`)
	]).catch(() => {});

	const canvas = document.createElement('canvas');
	canvas.width = W;
	canvas.height = H;
	const ctx = canvas.getContext('2d');
	if (!ctx) throw new Error('This browser can’t draw pictures');

	ctx.fillStyle = INK;
	ctx.fillRect(0, 0, W, H);
	const glow = ctx.createRadialGradient(W * 0.9, H * 0.08, 0, W * 0.9, H * 0.08, W);
	glow.addColorStop(0, 'rgba(123, 196, 149, 0.24)');
	glow.addColorStop(1, 'rgba(123, 196, 149, 0)');
	ctx.fillStyle = glow;
	ctx.fillRect(0, 0, W, H);

	ctx.fillStyle = PAPER;
	ctx.globalAlpha = 0.72;
	ctx.font = `400 24px ${mono}`;
	spaced(ctx, `${opts.current ? 'YOUR YEAR SO FAR' : 'YEAR IN BIRDS'} · ${y.year}`, LEFT, 150, 5);
	ctx.globalAlpha = 1;
	ctx.font = `italic 400 44px ${serif}`;
	ctx.fillText(opts.station, LEFT, 216);

	// The facts, two by two; a name or a date keeps a line of its own, so a number is never left
	// hanging at the end of one. The Records page's card has four; the Year page adds the birds
	// that stood out, and then everything is set a little smaller to make room for six.
	const facts: [string, string[]][] = [];
	if (y.top) facts.push(['Bird of the year', [y.top.common_name, `heard on ${plural(y.top.days, 'day')}`]]);
	facts.push(['Biggest day', [longDate(y.busiest_day.date), `${y.busiest_day.species} species`]]);
	const c = opts.champions;
	if (c?.dawn) facts.push(['Dawn chorus champion', [c.dawn.common_name, `first on ${plural(c.dawn.mornings, 'morning')}`]]);
	if (c?.night) facts.push(['Night owl', [c.night.common_name, `heard on ${plural(c.night.nights, 'night')}`]]);
	// (A rare bird nobody has checked is too often a mistake to put on a picture.)
	if (c?.rarest?.confirmed) facts.push(['Rarest find', [c.rarest.common_name, longDate(c.rarest.date)]]);
	facts.push(['New to the yard', [plural(y.new_species, 'species', 'species')]]);
	facts.push(['Days listening', [number(y.listening_days)]]);
	const shown = facts.slice(0, 6);
	const roomy = shown.length <= 4;

	ctx.font = `400 ${roomy ? 320 : 250}px ${serif}`;
	ctx.fillText(number(y.species), LEFT - (roomy ? 14 : 11), roomy ? 560 : 494);
	ctx.font = `400 ${roomy ? 58 : 50}px ${serif}`;
	ctx.fillText(y.species === 1 ? 'species of bird' : 'species of birds', LEFT, roomy ? 646 : 570);

	const gap = 48;
	const col = (W - 2 * LEFT - gap) / 2;
	const [first, line, between, most] = roomy ? [56, 50, 84, 3] : [50, 44, 66, 2];
	let top = roomy ? 790 : 690;
	for (let row = 0; row < shown.length; row += 2) {
		let tallest = 0;
		shown.slice(row, row + 2).forEach(([label, parts], i) => {
			const x = LEFT + i * (col + gap);
			ctx.fillStyle = MOSS;
			ctx.font = `400 ${roomy ? 22 : 20}px ${mono}`;
			spaced(ctx, label.toUpperCase(), x, top, 4);
			ctx.fillStyle = PAPER;
			ctx.font = `500 ${roomy ? 38 : 34}px ${sans}`;
			const lines = parts.flatMap((part) => wrap(ctx, part, col)).slice(0, most);
			lines.forEach((text, j) => ctx.fillText(text, x, top + first + j * line));
			tallest = Math.max(tallest, first + (lines.length - 1) * line);
		});
		top += tallest + between;
	}

	ctx.strokeStyle = 'rgba(248, 245, 240, 0.18)';
	ctx.lineWidth = 2;
	ctx.beginPath();
	ctx.moveTo(LEFT, H - 136);
	ctx.lineTo(W - LEFT, H - 136);
	ctx.stroke();
	ctx.fillStyle = PAPER;
	ctx.globalAlpha = 0.66;
	ctx.font = `400 26px ${sans}`;
	ctx.fillText('Heard by a Wrennie station. Birds identified by BirdNET.', LEFT, H - 84);
	ctx.globalAlpha = 1;

	return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('The picture couldn’t be made'))), 'image/png'));
}
