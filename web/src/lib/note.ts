/**
 * A station's note for its front page: plain text with a little Markdown, read into parts the
 * page draws itself. Nothing in a note is ever treated as HTML, so a note can't carry a script,
 * a picture from elsewhere or a form: only paragraphs, lists, bold, italic and links, and links
 * only to web pages and mail.
 */

export type Inline = { t: 'text'; v: string } | { t: 'b'; v: string } | { t: 'i'; v: string } | { t: 'link'; v: string; href: string };
export type Block = { type: 'p'; lines: Inline[][] } | { type: 'ul'; items: Inline[][] };

/** An address a note may link to, or null: web pages and mail only (never javascript: or data:). */
export function safeHref(raw: string): string | null {
	const href = raw.trim();
	if (/^https?:\/\/[^\s<>"']+$/i.test(href)) return href;
	if (/^mailto:[^\s<>"'@]+@[^\s<>"'@]+$/i.test(href)) return href;
	return null;
}

// [label](address) · a bare web address · **bold** · *italic* or _italic_
const INLINE = /\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)|(https?:\/\/[^\s<>"')\]]+)|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|\b_([^_\n]+)_\b/g;

export function parseInline(line: string): Inline[] {
	const out: Inline[] = [];
	let last = 0;
	const text = (v: string) => {
		if (!v) return;
		const before = out[out.length - 1];
		if (before?.t === 'text') before.v += v;
		else out.push({ t: 'text', v });
	};
	for (const m of line.matchAll(INLINE)) {
		text(line.slice(last, m.index));
		last = m.index + m[0].length;
		if (m[1] !== undefined) {
			const href = safeHref(m[2]);
			if (href) out.push({ t: 'link', v: m[1], href });
			else text(m[1]); // an address a note may not link to: its words stay, the link goes
		} else if (m[3] !== undefined) {
			// A full stop or comma after an address belongs to the sentence, not the address.
			const trimmed = m[3].replace(/[.,;:!?]+$/, '');
			const href = safeHref(trimmed);
			if (href) out.push({ t: 'link', v: trimmed.replace(/^https?:\/\//i, ''), href });
			else text(trimmed);
			text(m[3].slice(trimmed.length));
		} else if (m[4] !== undefined) out.push({ t: 'b', v: m[4] });
		else out.push({ t: 'i', v: m[5] ?? m[6] });
	}
	text(line.slice(last));
	return out;
}

/** A note as paragraphs and lists. A blank line starts a new one; a line starting "- " is a list item. */
export function parseNote(note: string): Block[] {
	const blocks: Block[] = [];
	for (const chunk of note.replace(/\r\n?/g, '\n').split(/\n\s*\n/)) {
		const lines = chunk
			.split('\n')
			.map((l) => l.trim())
			.filter(Boolean);
		if (!lines.length) continue;
		let paragraph: Inline[][] = [];
		let list: Inline[][] = [];
		const flush = () => {
			if (paragraph.length) blocks.push({ type: 'p', lines: paragraph });
			if (list.length) blocks.push({ type: 'ul', items: list });
			paragraph = [];
			list = [];
		};
		for (const line of lines) {
			const item = /^[-*•]\s+(.*)$/.exec(line);
			if (item) {
				if (paragraph.length) flush();
				list.push(parseInline(item[1]));
			} else {
				if (list.length) flush();
				paragraph.push(parseInline(line));
			}
		}
		flush();
	}
	return blocks;
}
