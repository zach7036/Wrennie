import { redirect } from '@sveltejs/kit';

// "Your list" was every bird that counts, to look through and untick. The Birds page does that
// now, under "Identified by BirdNET", where a bird its owner knows can be confirmed without listening: the
// old address, and links and bookmarks to it, land there.
export function load(): never {
	redirect(307, '/birds?show=unconfirmed');
}
