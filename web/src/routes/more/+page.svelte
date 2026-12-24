<script lang="ts">
	/**
	 * "More", the last tab on a phone: the places that don't have a tab of their own. (On a computer
	 * they are all in the menu, so this page is only ever reached from the tab.)
	 */
	import Icon, { type IconName } from '$components/Icon.svelte';
	import { auth } from '$lib/auth.svelte';
	import { plural } from '$lib/format';
	import { station } from '$lib/station.svelte';

	const places = $derived(
		[
			{ href: '/insights', icon: 'insights', title: 'Insights', text: 'What your recordings add up to: seasons, daily rhythm, records and trends', show: true, count: 0 },
			{
				href: '/review',
				icon: 'review',
				title: 'Review',
				text: station.waiting > 0 ? `${plural(station.waiting, 'bird')} to check` : 'Nothing to check right now',
				show: auth.can('member'),
				count: station.waiting
			},
			{ href: '/recordings', icon: 'headphones', title: 'Recordings', text: 'Every recording the station has kept', show: auth.can('viewer'), count: 0 },
			{ href: '/station', icon: 'station', title: 'Station', text: 'Its health, its tools and all of its settings', show: auth.can('viewer'), count: 0 }
		].filter((p) => p.show) as { href: string; icon: IconName; title: string; text: string; count: number }[]
	);
</script>

<svelte:head><title>More · Wrennie</title></svelte:head>

<div class="page">
	<h1 class="page-title">More</h1>
	<ul class="card">
		{#each places as p (p.href)}
			<li>
				<a href={p.href}>
					<span class="icon-tile" aria-hidden="true"><Icon name={p.icon} size={20} /></span>
					<span class="text">
						<span class="title">{p.title}</span>
						<span class="sub">{p.text}</span>
					</span>
					{#if p.count > 0}<span class="badge mono" aria-hidden="true">{p.count}</span>{/if}
					<span class="chev" aria-hidden="true"><Icon name="chevRight" size={18} /></span>
				</a>
			</li>
		{/each}
	</ul>
</div>

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: 18px;
		max-width: 640px;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 6px 16px;
	}
	li + li {
		border-top: 1px solid var(--line);
	}
	a {
		display: flex;
		align-items: center;
		gap: 14px;
		padding: 14px 0;
		color: var(--ink);
	}
	.text {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
	}
	.title {
		font-size: 16px;
		font-weight: 650;
	}
	.sub {
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-3);
	}
	.badge {
		display: grid;
		place-items: center;
		min-width: 24px;
		height: 24px;
		padding: 0 8px;
		border-radius: 999px;
		background: var(--gold);
		color: var(--on-gold);
		font-size: 12.5px;
		font-weight: 700;
	}
	.chev {
		display: grid;
		color: var(--ink-3);
	}
</style>
