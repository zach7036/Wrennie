<script lang="ts">
	/**
	 * The menu down the left of every page on a computer: Wrennie's name, the five places to go,
	 * what is waiting for you (Review), the birds being heard (Live activity), and at the foot how
	 * the station is doing, which is also the way to its page and its settings. Nothing in it is
	 * boxed: it is a list, not a dashboard.
	 *
	 * Live activity fills the room between Review and the foot, with as many lines as fit whole
	 * (none in a window too short for two). On Today and on Live it is left out: there the same
	 * thing is the page's own, and nothing is shown twice.
	 */
	import { page } from '$app/state';
	import { activity } from '$lib/activity.svelte';
	import { auth } from '$lib/auth.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { plural, time } from '$lib/format';
	import { live } from '$lib/live.svelte';
	import { station } from '$lib/station.svelte';
	import { degrees, tempUnit, weatherWord } from '$lib/weather';
	import BirdArt from './BirdArt.svelte';
	import Icon, { type IconName } from './Icon.svelte';
	import LiveGlyph from './LiveGlyph.svelte';
	import Wordmark from './Wordmark.svelte';

	const places: { href: string; label: string; icon: IconName }[] = [
		{ href: '/', label: 'Today', icon: 'home' },
		{ href: '/live', label: 'Live', icon: 'live' },
		{ href: '/journal', label: 'Journal', icon: 'calendar' },
		{ href: '/birds', label: 'Birds', icon: 'birds' },
		{ href: '/insights', label: 'Insights', icon: 'insights' }
	];

	const active = (href: string) => (href === '/' ? page.url.pathname === '/' : page.url.pathname.startsWith(href));
	const listening = $derived(live.connected && !connectivity.restarting && station.engine === 'ok' && !station.starting);

	// Live activity: on every page but Today, whose own first panel it is. (It was left off Live
	// as well, for "Just heard" there; but it belongs in the menu on that page too.)
	const HEAD = 34; // its heading's height, and a line's
	const LINE = 44;
	const MOST = 8;
	const wanted = $derived(page.url.pathname !== '/');
	let room = $state(0);
	const lines = $derived(Math.max(0, Math.min(MOST, Math.floor((room - HEAD) / LINE))));
	const shown = $derived(wanted && lines >= 2);
	$effect(() => {
		if (shown) return activity.watch();
	});
	const heard = $derived(
		activity.visits.slice(0, lines).map((v) => ({ ...v, ongoing: listening && activity.stationNow - v.end_utc_ms <= activity.gapMs }))
	);
	// Not listening just now because an update is being installed, or because Wrennie restarts or only just started.
	const onItsWay = $derived(!listening && (station.engine !== 'paused' || connectivity.restarting) && (connectivity.updating ? 'Updating…' : connectivity.restarting ? 'Restarting…' : live.connected && station.starting ? 'Starting…' : null));
	// (A share link's visitor is told whether it listens, not what is wrong with it.)
	const warn = $derived(!onItsWay && auth.can('viewer') && (station.engine === 'degraded' || station.engine === 'waiting'));
	const weather = $derived(station.info?.weather ?? null);
	const stateText = $derived(
		onItsWay ? onItsWay : !live.connected
			? 'Connecting…'
			: station.engine === 'ok'
				? 'Listening'
				: station.engine === 'paused'
					? station.pause?.by === 'sources'
						? 'Microphones off'
						: station.pause?.by === 'none'
							? 'Not listening'
							: 'Paused'
					: station.engine && !auth.can('viewer')
						? 'Not listening'
						: station.engine === 'degraded'
							? 'Needs a look'
							: station.engine === 'waiting'
								? 'Waiting for BirdNET'
								: station.engine
									? 'Not listening'
									: 'Checking…'
	);
</script>

<nav aria-label="Main">
	<a href="/" class="brand" aria-label="Wrennie home"><Wordmark height={32} /></a>

	<ul>
		{#each places as item (item.href)}
			<li>
				<a href={item.href} class:active={active(item.href)} aria-current={active(item.href) ? 'page' : undefined}>
					{#if item.href === '/live'}<LiveGlyph size={20} />{:else}<Icon name={item.icon} size={20} />{/if}
					<span class="label">{item.label}</span>
				</a>
			</li>
		{/each}
	</ul>

	<!-- Review is for people who can answer. -->
	{#if auth.can('member')}
		<p class="group">For you</p>
		<ul>
			<li>
				<a href="/review" class:active={active('/review')} aria-current={active('/review') ? 'page' : undefined}>
					<Icon name="review" size={20} />
					<span class="label">Review</span>
					{#if station.waiting > 0}<span class="badge mono" aria-label="{station.waiting} to check">{station.waiting}</span>{/if}
				</a>
			</li>
		</ul>
	{/if}

	<!-- (The room left between Review and the foot: Live activity has as many lines as fit in it.) -->
	<div class="grow" bind:clientHeight={room}>
		{#if shown}
			<section class="heard" aria-labelledby="menu-heard">
				<h2 class="group" id="menu-heard"><span class="pulse" class:off={!listening}></span>Live activity</h2>
				{#if heard.length}
					<ol>
						{#each heard as v (`${v.species_id}:${v.start_utc_ms}`)}
							<li>
								<a class="heard-row" href="/birds/{v.species_id}">
									<BirdArt sci={v.sci_name} size={30} radius={9} />
									<span class="heard-text">
										<span class="heard-name bird-name">{v.common_name}</span>
										<!-- When, and how often in this visit once it is more than once: "Now ×3", "2:12 PM ×5". -->
										<span class="heard-line">
											{#if v.ongoing}
												<span class="heard-when now">Now</span>
											{:else}
												<span class="heard-when mono">{time(v.end_utc_ms, station.tz)}</span>
											{/if}
											{#if v.events > 1}<span class="heard-count mono" title="{plural(v.events, 'detection')} in this visit"><span aria-hidden="true">×{v.events}</span><span class="visually-hidden">, {plural(v.events, 'detection')}</span></span>{/if}
										</span>
									</span>
								</a>
							</li>
						{/each}
					</ol>
				{:else if activity.loaded}
					<p class="heard-none">Nothing heard yet today.</p>
				{/if}
			</section>
		{/if}
	</div>

	<!-- How the station is doing, and the way to its page (for people with an account). -->
	<svelte:element
		this={auth.can('viewer') ? 'a' : 'div'}
		class="station"
		class:active={active('/station')}
		href={auth.can('viewer') ? '/station' : undefined}
		aria-current={auth.can('viewer') && active('/station') ? 'page' : undefined}
		title={auth.can('viewer') ? 'The station: its health, tools and settings' : undefined}
	>
		<span class="pulse" class:off={!listening} class:warn></span>
		<span class="station-text">
			<span class="station-state">{stateText}</span>
			<span class="station-name">
				{station.info?.name ?? 'Your station'}{#if weather && weather.temp_c !== null}{' · '}<span
						title="{weatherWord(weather.condition_code) || 'The weather'} this hour{weather.own ? ', by the station’s own sensors' : ''}">{degrees(weather.temp_c)}{tempUnit()}</span
					>{/if}
			</span>
		</span>
		{#if auth.can('viewer')}
			<span class="visually-hidden">Station</span>
			{#if station.newer}<span class="new" role="img" aria-label="An update is available"></span>{/if}
			<span class="chev" aria-hidden="true"><Icon name="chevRight" size={16} /></span>
		{/if}
	</svelte:element>
</nav>

<style>
	nav {
		/* The menu's measures, as designed; a shorter window brings its lines a little closer. */
		--row: 42px;
		--top: 24px;
		--foot: 16px;
		--after-brand: 24px;
		position: sticky;
		top: 0;
		height: 100dvh;
		width: var(--sidebar);
		display: flex;
		flex-direction: column;
		padding: var(--top) 14px var(--foot);
		border-right: 1px solid var(--line);
		background: var(--paper);
		/* (A window too short even for the closest step is rare: a quiet scrollbar then.) */
		overflow-y: auto;
		scrollbar-width: thin;
		scrollbar-color: var(--line-2) transparent;
	}
	/* Nothing in the menu is squashed to make it fit: only the empty stretch gives way. */
	nav > * {
		flex-shrink: 0;
	}
	@media (max-height: 645px) {
		nav {
			--row: 38px;
			--top: 16px;
			--foot: 10px;
			--after-brand: 16px;
		}
	}
	.brand {
		display: flex;
		align-items: center;
		padding: 0 10px var(--after-brand);
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 2px;
	}
	ul a {
		display: flex;
		align-items: center;
		gap: 12px;
		height: var(--row);
		padding: 0 12px;
		border-radius: 11px;
		color: var(--ink-2);
		font-size: 15px;
		font-weight: 550;
		transition: background-color 0.16s ease;
	}
	ul a:hover {
		background: var(--sunken);
		color: var(--ink);
	}
	ul a.active {
		background: var(--moss-soft);
		color: var(--ink);
		font-weight: 650;
	}
	ul a.active :global(svg),
	ul a.active :global(.bars) {
		color: var(--moss);
	}
	.label {
		flex-grow: 1;
	}
	.group {
		padding: 22px 12px 8px;
		font-size: 12px;
		font-weight: 600;
		line-height: 1;
		letter-spacing: 0.02em;
		color: var(--ink-3);
	}
	.badge {
		min-width: 22px;
		height: 22px;
		padding: 0 7px;
		border-radius: 999px;
		display: grid;
		place-items: center;
		font-size: 12px;
		font-weight: 700;
		background: var(--gold);
		color: var(--on-gold);
	}
	.grow {
		flex: 1 1 0;
		min-height: 12px;
		/* (Its own height is the room there is: what is in it never makes it taller.) */
		overflow: hidden;
	}
	/* Live activity: a heading like "For you", and a line for each of the latest visits. */
	.heard .group {
		display: flex;
		align-items: center;
		gap: 8px;
		height: 34px;
		margin: 0;
		padding: 12px 12px 0;
		box-sizing: border-box;
	}
	.heard .group .pulse {
		width: 7px;
		height: 7px;
	}
	.heard ol {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.heard-row {
		display: flex;
		align-items: center;
		gap: 10px;
		height: 44px;
		padding: 0 12px;
		border-radius: 11px;
		color: var(--ink);
		transition: background-color 0.16s ease;
	}
	.heard-row:hover {
		background: var(--sunken);
		color: var(--ink);
	}
	.heard-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.heard-name {
		font-size: 14px;
		line-height: 1.25;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.heard-when {
		font-size: 12px;
		line-height: 1.25;
		color: var(--ink-3);
	}
	.heard-when.now {
		font-weight: 650;
		color: var(--moss-ink);
	}
	.heard-line {
		display: flex;
		align-items: baseline;
		gap: 6px;
		min-width: 0;
	}
	.heard-count {
		flex: none;
		font-size: 12px;
		line-height: 1.25;
		color: var(--ink-2);
		font-variant-numeric: tabular-nums;
	}
	.heard-none {
		padding: 6px 12px;
		font-size: 13px;
		color: var(--ink-3);
	}
	.station {
		display: flex;
		align-items: center;
		gap: 12px;
		padding: 10px 12px;
		border-radius: 11px;
		color: var(--ink);
		transition: background-color 0.16s ease;
	}
	a.station:hover,
	.station.active {
		background: var(--sunken);
		color: var(--ink);
	}
	.station.active {
		background: var(--moss-soft);
	}
	.pulse.warn {
		background: var(--gold);
		animation: none;
	}
	.station-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
		flex: 1;
	}
	.station-state {
		font-size: 14px;
		font-weight: 650;
		line-height: 1.25;
	}
	.station-name {
		font-size: 12.5px;
		line-height: 1.3;
		color: var(--ink-3);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.new {
		width: 9px;
		height: 9px;
		border-radius: 999px;
		background: var(--gold);
	}
	.chev {
		display: grid;
		color: var(--ink-3);
	}
</style>
