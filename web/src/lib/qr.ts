/**
 * A QR code of a short text (a web address), as rows of dark and light squares: byte mode, error
 * correction level M, versions 1 to 10 (up to 213 characters). Written out here, after ISO/IEC
 * 18004, because one small picture isn't worth a package.
 */

// For versions 1 to 10 at level M: error correction codewords in each block, and the blocks.
const EC_PER_BLOCK = [10, 16, 26, 18, 24, 16, 18, 22, 22, 26];
const BLOCKS = [1, 1, 1, 2, 2, 4, 4, 4, 5, 5];

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
	EXP[i] = EXP[i + 255] = x;
	LOG[x] = i;
	x = (x << 1) ^ (x & 128 ? 0x11d : 0);
}
const times = (a: number, b: number) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

/** The error correction codewords for a block of data (Reed-Solomon over GF(256)). */
function correction(data: number[], degree: number): number[] {
	let generator = [1];
	for (let i = 0; i < degree; i++) {
		const next = new Array<number>(generator.length + 1).fill(0);
		generator.forEach((g, j) => {
			next[j] ^= g;
			next[j + 1] ^= times(g, EXP[i]);
		});
		generator = next;
	}
	const rest = [...data, ...new Array<number>(degree).fill(0)];
	for (let i = 0; i < data.length; i++) {
		const lead = rest[i];
		if (lead) generator.forEach((g, j) => (rest[i + j] ^= times(g, lead)));
	}
	return rest.slice(data.length);
}

/** How many modules carry data and correction in a version (all but the fixed patterns). */
function rawModules(version: number): number {
	let n = (16 * version + 128) * version + 64;
	if (version >= 2) {
		const align = Math.floor(version / 7) + 2;
		n -= (25 * align - 10) * align - 55;
		if (version >= 7) n -= 36;
	}
	return n;
}

function alignmentAt(version: number): number[] {
	if (version === 1) return [];
	const count = Math.floor(version / 7) + 2;
	const last = version * 4 + 10;
	const step = Math.ceil((last - 6) / (count - 1) / 2) * 2;
	const at = [6];
	for (let i = count - 2; i >= 0; i--) at.push(last - i * step);
	return at;
}

const MASKS: ((x: number, y: number) => boolean)[] = [
	(x, y) => (x + y) % 2 === 0,
	(_, y) => y % 2 === 0,
	(x) => x % 3 === 0,
	(x, y) => (x + y) % 3 === 0,
	(x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
	(x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
	(x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0,
	(x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0
];

/** How hard a pattern is to read: the standard's four penalties. The mask with the least is used. */
function penalty(m: boolean[][]): number {
	const size = m.length;
	let score = 0;
	const lines = [m, m.map((_, x) => m.map((row) => row[x]))];
	for (const way of lines) {
		for (const line of way) {
			let run = 1;
			for (let i = 1; i <= size; i++) {
				if (i < size && line[i] === line[i - 1]) run++;
				else {
					if (run >= 5) score += run - 2;
					run = 1;
				}
			}
			const text = line.map((d) => (d ? '1' : '0')).join('');
			for (let i = 0; i + 11 <= size; i++) {
				const part = text.slice(i, i + 11);
				if (part === '10111010000' || part === '00001011101') score += 40;
			}
		}
	}
	let dark = 0;
	for (let y = 0; y < size; y++) {
		for (let x = 0; x < size; x++) {
			if (m[y][x]) dark++;
			if (x && y && m[y][x] === m[y - 1][x] && m[y][x] === m[y][x - 1] && m[y][x] === m[y - 1][x - 1]) score += 3;
		}
	}
	return score + Math.floor(Math.abs((dark * 20) / (size * size) - 10)) * 10;
}

/** The code for ``text``: rows of squares, true where dark. Without the quiet edge it needs around it. */
export function qrCode(text: string): boolean[][] {
	const bytes = [...new TextEncoder().encode(text)];
	let version = 0;
	let room = 0;
	for (let v = 1; v <= 10 && !version; v++) {
		room = Math.floor(rawModules(v) / 8) - EC_PER_BLOCK[v - 1] * BLOCKS[v - 1];
		if (4 + (v < 10 ? 8 : 16) + bytes.length * 8 <= room * 8) version = v;
	}
	if (!version) throw new Error('Too long for a QR code');

	// The text as bits: what it is (bytes), its length, itself, then filled up to the room there is.
	const bits: number[] = [];
	const put = (value: number, length: number) => {
		for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1);
	};
	put(4, 4);
	put(bytes.length, version < 10 ? 8 : 16);
	for (const b of bytes) put(b, 8);
	put(0, Math.min(4, room * 8 - bits.length));
	while (bits.length % 8) bits.push(0);
	for (let pad = 0xec; bits.length < room * 8; pad ^= 0xec ^ 0x11) put(pad, 8);
	const data: number[] = [];
	for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(''), 2));

	// Cut into blocks (the later ones a codeword longer), each with its correction, then woven together.
	const count = BLOCKS[version - 1];
	const degree = EC_PER_BLOCK[version - 1];
	const short = Math.floor(room / count);
	const blocks: { data: number[]; ec: number[] }[] = [];
	for (let i = 0, from = 0; i < count; i++) {
		const length = short + (i >= count - (room % count) ? 1 : 0);
		const part = data.slice(from, from + length);
		from += length;
		blocks.push({ data: part, ec: correction(part, degree) });
	}
	const woven: number[] = [];
	for (let i = 0; i <= short; i++) for (const b of blocks) if (i < b.data.length) woven.push(b.data[i]);
	for (let i = 0; i < degree; i++) for (const b of blocks) woven.push(b.ec[i]);

	// The fixed patterns: finders, alignment, timing, and room for the format and version.
	const size = version * 4 + 17;
	const m = Array.from({ length: size }, () => new Array<boolean>(size).fill(false));
	const fixed = Array.from({ length: size }, () => new Array<boolean>(size).fill(false));
	const set = (x: number, y: number, dark: boolean) => {
		if (x < 0 || y < 0 || x >= size || y >= size) return;
		m[y][x] = dark;
		fixed[y][x] = true;
	};
	for (let i = 0; i < size; i++) {
		set(6, i, i % 2 === 0);
		set(i, 6, i % 2 === 0);
	}
	for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]]) {
		for (let dy = -4; dy <= 4; dy++)
			for (let dx = -4; dx <= 4; dx++) {
				const ring = Math.max(Math.abs(dx), Math.abs(dy));
				set(cx + dx, cy + dy, ring !== 2 && ring !== 4);
			}
	}
	const at = alignmentAt(version);
	at.forEach((cy, i) =>
		at.forEach((cx, j) => {
			const corner = (i === 0 && j === 0) || (i === 0 && j === at.length - 1) || (i === at.length - 1 && j === 0);
			if (corner) return;
			for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
		})
	);
	const format = (mask: number) => {
		const value = mask; // (level M is 00 in the two bits before it)
		let rest = value;
		for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >>> 9) * 0x537);
		const code = ((value << 10) | rest) ^ 0x5412;
		const bit = (i: number) => ((code >>> i) & 1) === 1;
		for (let i = 0; i <= 5; i++) set(8, i, bit(i));
		set(8, 7, bit(6));
		set(8, 8, bit(7));
		set(7, 8, bit(8));
		for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
		for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i));
		for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i));
		set(8, size - 8, true);
	};
	format(0);
	if (version >= 7) {
		let rest = version;
		for (let i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >>> 11) * 0x1f25);
		const code = (version << 12) | rest;
		for (let i = 0; i < 18; i++) {
			const dark = ((code >>> i) & 1) === 1;
			const a = size - 11 + (i % 3);
			const b = Math.floor(i / 3);
			set(a, b, dark);
			set(b, a, dark);
		}
	}

	// The data, in its zigzag from the bottom right, two columns at a time.
	let i = 0;
	for (let right = size - 1; right >= 1; right -= 2) {
		if (right === 6) right = 5;
		for (let v = 0; v < size; v++) {
			for (let j = 0; j < 2; j++) {
				const x = right - j;
				const y = ((right + 1) & 2) === 0 ? size - 1 - v : v;
				if (!fixed[y][x] && i < woven.length * 8) {
					m[y][x] = ((woven[i >>> 3] >>> (7 - (i & 7))) & 1) === 1;
					i++;
				}
			}
		}
	}

	// The mask that leaves it easiest to read.
	const flip = (mask: number) => {
		for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fixed[y][x] && MASKS[mask](x, y)) m[y][x] = !m[y][x];
	};
	let best = 0;
	let least = Infinity;
	for (let mask = 0; mask < 8; mask++) {
		flip(mask);
		format(mask);
		const score = penalty(m);
		if (score < least) [best, least] = [mask, score];
		flip(mask);
	}
	flip(best);
	format(best);
	return m;
}

/** The dark squares as one path, for an SVG whose box is the code's size in squares. */
export function qrPath(code: boolean[][]): string {
	return code.map((row, y) => row.map((dark, x) => (dark ? `M${x} ${y}h1v1h-1z` : '')).join('')).join('');
}
