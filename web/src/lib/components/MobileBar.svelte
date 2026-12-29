<script lang="ts">
	/**
	 * The bar along the top of a phone: Wrennie's mark with the station's name and state, and the
	 * same things the computer's top bar holds (search, the live sound, what is new, you).
	 */
	import { page } from '$app/state';
	import { connectivity } from '$lib/connectivity.svelte';
	import { live } from '$lib/live.svelte';
	import { searchUI } from '$lib/search.svelte';
	import { station } from '$lib/station.svelte';
	import AccountMenu from './AccountMenu.svelte';
	import Icon from './Icon.svelte';
	import ListenToggle from './ListenToggle.svelte';
	import Logo from './Logo.svelte';
	import NewsBell from './NewsBell.svelte';

	const listening = $derived(live.connected && !connectivity.restarting && station.engine === 'ok' && !station.starting);

	const onLive = $derived(page.url.pathname.startsWith('/live'));
</script>

<header>
	<a href="/" class="brand" aria-label="Wrennie home">
		<Logo height={30} />
		<span class="words">
			<span class="name">Wrennie</span>
			<!-- (Only the name is cut short when it's long: the dot's pulse spreads past its own box.) -->
			<span class="state"><span class="pulse" class:off={!listening}></span><span class="station">{station.info?.name ?? ''}</span></span>
		</span>
	</a>
	<div class="tools" role="group" aria-label="Tools">
		<button class="tool" type="button" onclick={() => searchUI.show()} aria-label="Search"><Icon name="search" size={20} /></button>
		<!-- The microphone's sound, played and paused from any page but Live, which has its own button. -->
		{#if !onLive}<ListenToggle size={40} icon={19} />{/if}
		<NewsBell />
		<AccountMenu />
	</div>
</header>

<style>
	header {
		position: sticky;
		top: 0;
		z-index: 20;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
		padding: calc(8px + env(safe-area-inset-top)) 14px 8px;
		background: color-mix(in oklab, var(--paper) 90%, transparent);
		border-bottom: 1px solid var(--line);
		backdrop-filter: blur(14px);
		-webkit-backdrop-filter: blur(14px);
	}
	.brand {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		color: var(--forest);
	}
	@media (prefers-color-scheme: dark) {
		:global(:root:not([data-theme='light'])) .brand {
			color: var(--cream);
		}
	}
	:global(:root[data-theme='dark']) .brand {
		color: var(--cream);
	}
	.words {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.name {
		font-size: 17px;
		font-weight: 700;
		letter-spacing: -0.02em;
		line-height: 1.15;
		color: var(--ink);
	}
	.state {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
		font-size: 12px;
		/* (Dark enough to read with anything behind the bar, which is a little see-through.) */
		color: var(--ink-2);
	}
	.station {
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.state .pulse {
		width: 7px;
		height: 7px;
	}
	.tools {
		display: flex;
		align-items: center;
		gap: 6px;
		flex: none;
	}
	.tool {
		display: grid;
		place-items: center;
		width: 40px;
		height: 40px;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: 50%;
		background: var(--surface);
		color: var(--ink-2);
	}
</style>
