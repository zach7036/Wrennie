<script lang="ts">
	/**
	 * The bar along the top of every page on a computer: search, the microphone's live sound, what
	 * is new, and whoever is signed in. They are the same four things wherever you are, so the
	 * pages under them hold only what is theirs.
	 */
	import { auth } from '$lib/auth.svelte';
	import { page } from '$app/state';
	import { listen } from '$lib/listen.svelte';
	import { searchUI } from '$lib/search.svelte';
	import AccountMenu from './AccountMenu.svelte';
	import Icon from './Icon.svelte';
	import LiveGlyph from './LiveGlyph.svelte';
	import NewsBell from './NewsBell.svelte';

	// The shortcut as this device writes it.
	const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K';
	const on = $derived(listen.playing);
	// On Live the page has its own button for the sound, large and in words: this one would say it twice.
	const onLive = $derived(page.url.pathname.startsWith('/live'));
</script>

<header>
	<button class="search" type="button" onclick={() => searchUI.show()} aria-keyshortcuts="Control+K Meta+K">
		<Icon name="search" size={17} />
		<span class="label">Search birds, days and settings</span>
		<kbd aria-hidden="true">{shortcut}</kbd>
	</button>
	<div class="right">
		{#if auth.canListen && listen.offered && !onLive}
			<button
				class="btn btn-line listen"
				class:on
				type="button"
				onclick={() => listen.toggle()}
				title={on ? 'Stop the live sound here. The station keeps listening and recording.' : 'Hear the microphone live. It keeps playing as you go from page to page.'}
			>
				{#if on}<LiveGlyph size={17} />Stop listening{:else}<Icon name="headphones" size={17} />Listen live{/if}
			</button>
		{/if}
		<NewsBell />
		<AccountMenu />
	</div>
</header>

<style>
	header {
		display: flex;
		align-items: center;
		gap: 14px;
		height: var(--topbar);
	}
	.search {
		display: flex;
		align-items: center;
		gap: 10px;
		flex: 0 1 460px;
		min-width: 0;
		height: 44px;
		padding: 0 12px 0 16px;
		border: 1px solid var(--line);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
		font-size: 14.5px;
		text-align: left;
	}
	.search:hover {
		border-color: var(--line-2);
		color: var(--ink-2);
	}
	.label {
		flex: 1;
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* The shortcut: a small key, well clear of the edge of the box it sits in. */
	kbd {
		flex: none;
		padding: 3px 8px;
		border: 1px solid var(--line-2);
		border-radius: 7px;
		font-family: var(--sans);
		font-size: 11.5px;
		font-weight: 500;
		line-height: 1.4;
		color: var(--ink-3);
	}
	.right {
		display: flex;
		align-items: center;
		gap: 10px;
		margin-left: auto;
	}
	/* Playing: filled, so a glance says the sound is on. */
	.listen.on {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
	.listen.on:hover:not(:disabled) {
		background: var(--primary);
		color: var(--on-primary);
		opacity: 0.9;
	}
</style>
