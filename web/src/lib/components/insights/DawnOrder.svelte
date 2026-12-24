<script lang="ts">
	/**
	 * Who sings first: each bird's usual first song against sunrise, the earliest at the top. The dot
	 * is the middle morning, the bar the middle half of mornings; the words beside it say the same.
	 */
	import BirdArt from '$components/BirdArt.svelte';
	import type { DawnItem } from '$lib/insights';

	let { items, photos = true }: { items: DawnItem[]; photos?: boolean } = $props();
	const lo = $derived(Math.min(-30, ...items.map((i) => i.q1)) - 10);
	const hi = $derived(Math.max(60, ...items.map((i) => i.q3)) + 10);
	const pos = (m: number) => ((m - lo) / (hi - lo)) * 100;
	const words = (m: number) => (m === 0 ? 'At sunrise' : `${Math.abs(m)} min ${m < 0 ? 'before' : 'after'}`);
</script>

<div class="dawn" class:plain={!photos}>
	<div class="axis-top" aria-hidden="true">
		<span></span>
		<span class="scale"><span style:left="{pos(0)}%">Sunrise</span></span>
		<span></span>
	</div>
	{#each items as item (item.species_id)}
		<div class="order-row">
			<a class="who" href="/birds/{item.species_id}">
				{#if photos}<span class="pic"><BirdArt sci={item.sci_name} size={32} radius={9} /></span>{/if}
				<span class="bird-name">{item.common_name}</span>
			</a>
			<span class="track" aria-hidden="true">
				<span class="sun" style:left="{pos(0)}%"></span>
				<span class="iqr" style:left="{pos(item.q1)}%" style:width="{pos(item.q3) - pos(item.q1)}%"></span>
				<span class="dot" style:left="{pos(item.median)}%"></span>
			</span>
			<span class="when">{words(item.median)}</span>
		</div>
	{/each}
</div>

<style>
	.dawn {
		display: flex;
		flex-direction: column;
		gap: 8px;
		--who: 210px;
		--when: 112px;
	}
	.dawn.plain {
		--who: 150px;
		--when: 104px;
	}
	.axis-top,
	.order-row {
		display: grid;
		grid-template-columns: var(--who) minmax(0, 1fr) var(--when);
		gap: 14px;
		align-items: center;
	}
	.axis-top {
		height: 16px;
		font-size: 12px;
		font-weight: 600;
		color: var(--ember);
	}
	.scale {
		position: relative;
		height: 16px;
	}
	.scale span {
		position: absolute;
		transform: translateX(-50%);
		white-space: nowrap;
	}
	.order-row {
		font-size: 14px;
	}
	.who {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		color: var(--ink);
	}
	.pic {
		display: grid;
		flex: none;
	}
	.who .bird-name {
		font-size: 16px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.who:hover {
		color: var(--moss-ink);
	}
	.track {
		position: relative;
		height: 18px;
	}
	.sun {
		position: absolute;
		top: -6px;
		bottom: -6px;
		width: 0;
		border-left: 1px dashed var(--ember);
	}
	.iqr {
		position: absolute;
		top: 7px;
		height: 4px;
		border-radius: 2px;
		background: var(--heat-2);
	}
	.dot {
		position: absolute;
		top: 4px;
		width: 10px;
		height: 10px;
		margin-left: -5px;
		border-radius: 999px;
		background: var(--moss);
		box-shadow: 0 0 0 2px var(--surface);
	}
	.when {
		font-size: 13.5px;
		color: var(--ink-2);
		white-space: nowrap;
	}
	@media (max-width: 700px) {
		.dawn,
		.dawn.plain {
			--who: 118px;
			--when: 92px;
		}
		.axis-top,
		.order-row {
			gap: 10px;
		}
		.pic {
			display: none;
		}
		/* A name runs to a second line here rather than being cut short, and its row is tall enough
		   for a thumb. */
		.who {
			min-height: 44px;
		}
		.who .bird-name {
			font-size: 14.5px;
			line-height: 1.25;
			white-space: normal;
			overflow: visible;
		}
		.dawn {
			gap: 0;
		}
		.when {
			font-size: 12.5px;
		}
	}
</style>
