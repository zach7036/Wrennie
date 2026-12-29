<script lang="ts">
	import '@fontsource-variable/newsreader/opsz.css';
	import '@fontsource-variable/newsreader/opsz-italic.css';
	import '@fontsource-variable/instrument-sans/wght.css';
	import '@fontsource/dm-mono/400.css';
	import '@fontsource/dm-mono/500.css';
	import '$lib/styles/app.css';

	import { afterNavigate, beforeNavigate, goto, onNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import MobileBar from '$components/MobileBar.svelte';
	import NewBirdMoment from '$components/NewBirdMoment.svelte';
	import PlayerBar from '$components/PlayerBar.svelte';
	import WhatsNew from '$components/WhatsNew.svelte';
	import ScoreTip from '$components/ScoreTip.svelte';
	import { scoreTip } from '$lib/scoretip.svelte';
	import { whatsNew } from '$lib/whatsnew.svelte';
	import SearchEverything from '$components/SearchEverything.svelte';
	import Sidebar from '$components/Sidebar.svelte';
	import TabBar from '$components/TabBar.svelte';
	import TopBar from '$components/TopBar.svelte';
	import { arrived, land, leaving, scrolled } from '$lib/address.svelte';
	import { auth } from '$lib/auth.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { time } from '$lib/format';
	import { listen } from '$lib/listen.svelte';
	import { live } from '$lib/live.svelte';
	import { news } from '$lib/news.svelte';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { photos } from '$lib/photos.svelte';
	import { searchUI } from '$lib/search.svelte';
	import { station } from '$lib/station.svelte';
	import { onMount, untrack } from 'svelte';
	import Icon from '$components/Icon.svelte';

	let { children } = $props();
	let unreachable = $state<string | null>(null);
	let trying = $state(false);

	// Pages anyone may open: signing in (and what to do about a forgotten password), setting up a
	// new station, share links, and the last step of alerts on a phone.
	const open = $derived(
		page.url.pathname === '/login' || page.url.pathname.startsWith('/login/') || page.url.pathname === '/setup' || page.url.pathname === '/phone' || page.url.pathname.startsWith('/share/')
	);
	const inside = $derived(auth.signedIn && !auth.expired);
	// The setup wizard, after the station is claimed: its own focused pages, for admins.
	const wizard = $derived(page.url.pathname.startsWith('/setup/'));
	// Display mode: the station on a wall, with nothing of the app around it.
	const display = $derived(page.url.pathname === '/display');

	let stopStation: (() => void) | null = null;

	/** The station's details, the review count and the live feed, while someone is signed in. */
	function startStation() {
		station.load();
		station.refreshHealth();
		station.refreshReviewCount();
		station.refreshSoftware();
		photos.load();
		void news.load();
		live.start();
		// Whether there is a microphone to hear (the menu's button to play it), and the sound itself
		// again if it was playing when this page was loaded afresh.
		void listen.look();
		void listen.resume();
		const unsubscribe = live.subscribe(() => station.reviewCountSoon());
		const timer = setInterval(() => {
			station.load();
			station.refreshSoftware();
			void news.load();
			photos.load(true); // new birds get their photos in the background
			void listen.look(); // the microphone may have been shared, or kept back, in Settings
			void connectivity.check();
		}, 5 * 60 * 1000);
		// (Every ten seconds while an update is installed: it is over within minutes.)
		let asked = 0;
		const healthTimer = setInterval(() => {
			asked = (asked + 1) % 6;
			if (!asked || (connectivity.updating && !connectivity.down)) void station.refreshHealth();
		}, 10 * 1000);
		stopStation = () => {
			unsubscribe();
			clearInterval(timer);
			clearInterval(healthTimer);
			live.stop();
			listen.shutDown();
			nowPlaying.close();
		};
	}

	onMount(() => {
		connectivity.watch();
		auth.load().catch(() => (unreachable = 'The station couldn’t be reached'));
		return () => stopStation?.();
	});

	/** "Try again" on the banner: ask the station now, instead of waiting for the next knock. */
	async function tryAgain() {
		trying = true;
		await Promise.all([connectivity.knock(), new Promise((done) => setTimeout(done, 600))]);
		trying = false;
	}

	// The station answers again: what the whole app shows (its name, its state, the review count,
	// the photos) is fetched afresh. A page that came up empty offers to load itself again; one
	// that never opened (nobody was known to be signed in) simply does.
	$effect(() => {
		if (!connectivity.back) return;
		untrack(() => {
			if (unreachable && !auth.me) return location.reload();
			if (!inside) return;
			station.load();
			station.refreshHealth();
			station.refreshReviewCount();
			photos.load(true);
			void listen.look();
		});
	});

	// Ctrl/⌘K opens Search everything from anywhere in the app.
	function onKey(e: KeyboardEvent) {
		if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k' && inside && !wizard && !display) {
			e.preventDefault();
			searchUI.toggle();
		}
	}

	// A link to one part of a page (as search gives for a setting): the part often appears a moment
	// after the page does, so wait for it, bring it into view and mark it briefly.
	beforeNavigate(leaving);

	// The station was updated while the app was open: the next page is loaded afresh, from the new
	// version, instead of by the one before. (Its address is in place already.)
	onNavigate(({ from, to }) => {
		if (!connectivity.outdated || !to || from?.url.pathname === to.url.pathname) return;
		connectivity.reload();
		return new Promise<void>(() => {});
	});
	// A display on a wall has nobody to press anything: it loads the new version by itself.
	$effect(() => {
		if (display && connectivity.outdated) connectivity.afresh();
	});

	// A page that couldn't be drawn says so, instead of staying as it was, on its placeholder. If
	// that is because it belongs to an older version, it loads itself again.
	let mend: (() => void) | null = null;
	async function broke(e: unknown, reset: () => void) {
		mend = reset;
		reportError(e);
		if (await connectivity.check()) connectivity.afresh();
	}

	afterNavigate(({ to, type }) => {
		mend?.(); // another page: draw it
		mend = null;
		if (type !== 'enter') connectivity.settled(); // a page opened since the station came back is up to date
		const id = to?.url.hash ? decodeURIComponent(to.url.hash.slice(1)) : '';
		// Back and Forward return to where the page was scrolled to (see lib/address.svelte.ts).
		arrived(type === 'popstate' && !id);
		if (id) land(id);
	});

	// Where someone belongs: setting up a new station, signing in, or in the app.
	$effect(() => {
		const me = auth.me;
		if (!me) return;
		const path = page.url.pathname;
		if (me.setup_needed) {
			if (path !== '/setup') goto('/setup', { replaceState: true });
		} else if (!inside) {
			if (!open || path === '/setup') goto(`/login?next=${encodeURIComponent(path === '/setup' ? '/' : path + page.url.search)}`, { replaceState: true });
		} else if (path === '/setup') {
			goto(me.moved_welcome ? '/setup/moved' : me.setup_finished === false ? '/setup/station' : '/', { replaceState: true });
		} else if (wizard && me.role !== 'admin') {
			goto('/', { replaceState: true });
		}
	});

	// What changed in a version just installed is said once, to someone with an account, in the app
	// itself (not while they are setting up, or on the display for a wall).
	$effect(() => {
		if (inside && !wizard && !display && !open && auth.me?.kind === 'user') void whatsNew.look();
	});

	// A tip for admins about a bird that is often wrong, one pop-up at a time: an opening of the app
	// that told of a new version says nothing more.
	$effect(() => {
		if (inside && !wizard && !display && !open && auth.me?.kind === 'user' && auth.can('admin'))
			void whatsNew.look().then(() => {
				if (!whatsNew.showing.length) void scoreTip.look();
			});
	});

	$effect(() => {
		if (inside && !stopStation) startStation();
		if (!inside && stopStation) {
			stopStation();
			stopStation = null;
		}
	});
</script>

{#snippet shown()}
	<svelte:boundary onerror={broke}>
		{@render children()}
		{#snippet failed()}
			<div class="offline card" role="alert">
				<h1>This page couldn’t be shown</h1>
				<p>{connectivity.outdated ? 'Wrennie was updated while it was open.' : 'Something went wrong while drawing it.'} Reload it to try again.</p>
				<button class="btn btn-ink" type="button" onclick={() => connectivity.reload()}>Reload</button>
			</div>
		{/snippet}
	</svelte:boundary>
{/snippet}

{#if unreachable && !auth.me && connectivity.restarting}
	<div class="offline card">
		<h1>Wrennie is restarting</h1>
		<p>It’s finishing an update. This page will open when Wrennie is ready.</p>
	</div>
{:else if unreachable && !auth.me}
	<div class="offline card">
		<h1>The station isn’t answering</h1>
		<p>{unreachable}. Check that Wrennie is running, then reload this page.</p>
	</div>
{:else if open || (inside && (wizard || display))}
	{@render shown()}
{:else if inside}
<div class="shell">
	<a class="skip" href="#main">Skip to content</a>
	<div class="sidebar"><Sidebar /></div>
	<div class="mobilebar"><MobileBar /></div>
	<!-- The top bar belongs to the app, not to the page: "Skip to content" lands past it. -->
	<div class="column">
		<div class="wrap">
		<div class="topbar"><TopBar /></div>
		<main id="main" tabindex="-1">
		{#if connectivity.restarting}
			<p class="banner update-note" role="status">
				<span class="banner-text"><strong>Wrennie is restarting to finish the update.</strong> This page will reconnect when it’s ready.</span>
			</p>
		{:else if connectivity.down}
			<div class="banner offline-note" role="status">
				<span class="banner-icon"><Icon name="alert" size={18} /></span>
				<span class="banner-text">
					<strong>Can’t reach the station.</strong>
					{#if connectivity.keptAt}
						You may be seeing a saved copy from {time(connectivity.keptAt, station.tz)}. Everything else will load once the station answers.
					{:else}
						Check that it’s turned on and that this device is on the same network. Nothing new can load until it answers.
					{/if}
				</span>
				<button class="btn btn-line small" type="button" onclick={tryAgain} disabled={trying}>{trying ? 'Trying…' : 'Try again'}</button>
			</div>
		{:else if connectivity.updating?.stage === 'installing' && !connectivity.outdated}
			<p class="banner update-note" role="status">
				<span class="banner-text">
					<strong>Installing {connectivity.updating.version ? `Wrennie ${connectivity.updating.version}` : 'an update'}.</strong>
					This can take a few minutes. Please keep {connectivity.updating.pi ? 'your Pi' : 'the station'} plugged in.
				</span>
			</p>
		{:else if connectivity.back && !connectivity.outdated && !connectivity.updating}
			<p class="banner update-note" role="status">
				<span class="banner-text"><strong>The station is back.</strong> Reload this page to see the latest.</span>
				<button class="btn btn-ink small" type="button" onclick={() => location.reload()}>Reload</button>
			</p>
		{/if}
		{#if connectivity.outdated && !connectivity.restarting}
			<p class="banner update-note" role="status">
				<span class="banner-text"><strong>Wrennie was updated.</strong> Reload to use the new version.</span>
				<button class="btn btn-ink small" type="button" onclick={() => connectivity.reload()}>Reload</button>
			</p>
		{/if}
		{#if station.error && !station.info && connectivity.restarting}
			<div class="offline card">
				<h1>Wrennie is restarting</h1>
				<p>It’s finishing an update. This page will open when Wrennie is ready.</p>
			</div>
		{:else if station.error && !station.info}
			<div class="offline card">
				<h1>The station isn’t answering</h1>
				<p>{station.error}. Check that the Wrennie engine is running, then reload this page.</p>
			</div>
		{:else}
			{@render shown()}
		{/if}
		</main>
		</div>
	</div>
	<SearchEverything />
	<NewBirdMoment />
	<WhatsNew />
	<ScoreTip />
	<PlayerBar />
	<div class="tabbar"><TabBar /></div>
</div>
{/if}

<svelte:window onkeydown={onKey} onscroll={scrolled} />

<style>
	.shell {
		display: grid;
		grid-template-columns: var(--sidebar) minmax(0, 1fr);
		min-height: 100dvh;
	}
	.column {
		min-width: 0;
		padding: 0 clamp(20px, 3vw, 40px) calc(56px + var(--player-room));
	}
	/* On a wide screen the page keeps a width that reads well, in the middle of what is left. */
	.wrap {
		max-width: 1200px;
		margin: 0 auto;
	}
	.topbar {
		margin-bottom: 8px;
	}
	.tabbar,
	.mobilebar {
		display: none;
	}
	.offline {
		max-width: 560px;
		margin: 12vh auto 0;
		padding: 32px;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.offline h1 {
		font-size: 30px;
	}
	.offline p {
		color: var(--ink-2);
	}
	.offline .btn {
		align-self: flex-start;
		margin-top: 6px;
	}
	@media (max-width: 1023px) {
		.shell {
			grid-template-columns: minmax(0, 1fr);
		}
		.sidebar,
		.topbar {
			display: none;
		}
		.tabbar {
			display: block;
		}
		.mobilebar {
			display: block;
			position: sticky;
			top: 0;
			z-index: 20;
		}
		.column {
			padding: 18px 16px calc(96px + var(--player-room) + env(safe-area-inset-bottom));
		}
	}
	.banner {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		flex-wrap: wrap;
		margin-bottom: 18px;
		padding: 10px 14px;
		border-radius: 14px;
		font-size: 14px;
	}
	/* The station isn't answering: the one thing on the page that must not be missed. */
	.offline-note {
		justify-content: flex-start;
		border: 1px solid color-mix(in oklab, var(--danger) 35%, transparent);
		background: var(--danger-soft);
		color: var(--ink);
	}
	.banner-icon {
		display: grid;
		flex: none;
		color: var(--danger);
	}
	.banner-text {
		flex: 1 1 220px;
		min-width: 0;
	}
	.offline-note .btn {
		flex: none;
		background: var(--surface);
	}
	.update-note {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.banner .small {
		height: 32px;
		padding: 0 12px;
		font-size: 13px;
	}
	/* For keyboards: the first thing Tab reaches, shown only then. */
	.skip {
		position: fixed;
		left: 12px;
		top: -60px;
		z-index: 100;
		padding: 10px 16px;
		border-radius: 12px;
		background: var(--primary);
		color: var(--on-primary);
		font-weight: 600;
		transition: top 0.12s ease;
	}
	.skip:focus {
		top: 12px;
	}
	main:focus {
		outline: none;
	}
</style>
