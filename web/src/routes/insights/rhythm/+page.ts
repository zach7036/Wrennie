import { redirect } from '@sveltejs/kit';

// This page's parts moved when Insights was tidied. Its old address still works:
// links and bookmarks land on the page that has them now.
export function load(): never {
	redirect(307, '/insights/daily-song');
}
