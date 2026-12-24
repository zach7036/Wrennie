import { redirect } from '@sveltejs/kit';

// "Everything waiting" listed every detection nobody had decided. Review asks about birds now, one
// at a time, and what it doesn't ask about is under Set aside: the old address, and links and
// bookmarks to it, land there.
export function load(): never {
	redirect(307, '/review/set-aside');
}
