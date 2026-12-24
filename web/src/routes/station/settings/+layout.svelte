<script lang="ts">
	/**
	 * The top every settings page shares, so each page holds only its own cards:
	 *
	 * - the trail (Station › Settings › this page);
	 * - on a wide screen, the list of settings pages down the side;
	 * - the page's name (its one h1) and a line saying what it is for;
	 * - the column the page's cards stand in, 20 px apart and at most 760 px wide. A page that
	 *   needs the whole width (for something beside its cards) puts the class "settings-wide"
	 *   on its outermost element.
	 *
	 * A page that brings a trail or an h1 of its own is shown with its own: this one steps aside.
	 */
	import { page } from '$app/state';
	import Icon from '$components/Icon.svelte';
	import { SETTINGS_PAGES } from '$components/SettingsList.svelte';
	import { auth } from '$lib/auth.svelte';

	let { children } = $props();

	const path = $derived(page.url.pathname.replace(/\/$/, ''));
	const current = $derived(SETTINGS_PAGES.find((p) => path === p.href || path.startsWith(`${p.href}/`)) ?? null);
	const others = $derived(SETTINGS_PAGES.filter((p) => !p.admin || auth.can('admin')));
	// The list down the side is for going from one page to another: there is none on the list of
	// them all, nor for someone with only their own account to see.
	const beside = $derived(!!current && others.length > 1);
	const barred = $derived(!!current?.admin && !auth.can('admin'));
</script>

<div class="settings">
	<nav class="trail" aria-label="Breadcrumb">
		<a href="/station">Station</a>
		<Icon name="chevRight" size={14} />
		{#if current}
			<a href="/station/settings">Settings</a>
			<Icon name="chevRight" size={14} />
			<span aria-current="page">{current.label}</span>
		{:else}
			<span aria-current="page">Settings</span>
		{/if}
	</nav>

	<div class="lay" class:beside>
		{#if beside}
			<nav class="pages" aria-label="Settings pages">
				{#each others as p (p.key)}
					<a href={p.href} class:on={p === current} aria-current={p === current ? 'page' : undefined}>
						<Icon name={p.icon} size={19} />{p.label}
					</a>
				{/each}
			</nav>
		{/if}
		<div class="column">
			<header class="page-top top">
				<div>
					<h1 class="page-title">{current?.label ?? 'Settings'}</h1>
					<p class="lede">{current?.lede ?? 'How the station is set up, a page for each part of it. Each line says what is set there now.'}</p>
				</div>
			</header>
			<div class="body">
				{#if barred}
					<p class="card barred">
						Only the station’s admins can change how it listens. <a href="/station/settings/account">Your account</a> is yours to look after.
					</p>
				{:else}
					{@render children()}
				{/if}
			</div>
		</div>
	</div>
</div>

<style>
	.lay {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 28px;
		align-items: start;
	}
	.pages {
		display: none;
	}
	.pages a {
		display: flex;
		align-items: center;
		gap: 12px;
		height: 42px;
		padding: 0 12px;
		border-radius: 12px;
		color: var(--ink-2);
		font-size: 14.5px;
		font-weight: 550;
		white-space: nowrap;
	}
	.pages a:hover {
		color: var(--ink);
	}
	.pages a.on {
		background: var(--surface);
		box-shadow: inset 0 0 0 1px var(--line);
		color: var(--ink);
		font-weight: 650;
	}
	.column {
		min-width: 0;
	}
	.top {
		padding-top: 0;
	}
	.body {
		display: flex;
		flex-direction: column;
		gap: 20px;
		min-width: 0;
		max-width: 760px;
	}
	.body:has(> :global(.settings-wide)) {
		max-width: none;
	}
	/* A page with a top of its own keeps it: the shared one isn't said twice. */
	.settings:has(.body :global(.trail)) > .trail,
	.settings:has(.body :global(h1)) .top {
		display: none;
	}
	.barred {
		padding: 22px 24px;
		color: var(--ink-2);
	}
	.barred a {
		text-decoration: underline;
	}
	/* Room for the list down the side: a wide window, or a tablet's (which has no menu beside the page). */
	@media (min-width: 1180px), (min-width: 880px) and (max-width: 1023px) {
		.lay.beside {
			grid-template-columns: 208px minmax(0, 1fr);
		}
		.pages {
			position: sticky;
			top: 20px;
			display: grid;
			gap: 2px;
		}
	}
</style>
