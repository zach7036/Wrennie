import { redirect } from '@sveltejs/kit';

// The week's findings now open Insights itself, so "What's new" has no page of its own. Its old
// address still works: links, bookmarks and the bell's "The week's news" land on the overview.
export function load(): never {
	redirect(307, '/insights');
}
