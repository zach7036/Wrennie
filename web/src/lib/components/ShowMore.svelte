<script lang="ts" module>
	/** A couple over the limit isn't worth a button: those lists are shown whole. */
	const SLACK = 2;

	/** Whether a list of `total` needs capping at `limit`. Grids pass `slack` 0 to keep whole rows. */
	export const overLimit = (total: number, limit: number, slack = SLACK) => total > limit + slack;

	/**
	 * The part of a long list to show: the first `limit`, or all of it once the reader has asked for
	 * more. Pair it with <ShowMore> under the list.
	 */
	export function capped<T>(items: T[], limit: number, open: boolean, slack = SLACK): T[] {
		return open || !overLimit(items.length, limit, slack) ? items : items.slice(0, limit);
	}
</script>

<script lang="ts">
	import Icon from '$components/Icon.svelte';

	let {
		total,
		limit,
		open = $bindable(false),
		what = '',
		slack = SLACK
	}: {
		total: number;
		limit: number;
		open?: boolean;
		slack?: number;
		/** What the list holds, for the button: "Show all 130 birds". */
		what?: string;
	} = $props();
</script>

{#if overLimit(total, limit, slack)}
	<button class="show-more" aria-expanded={open} onclick={() => (open = !open)}>
		{open ? 'Show fewer' : `Show all ${total}${what ? ` ${what}` : ''}`}
		<span class="chev" class:up={open}><Icon name="chevDown" size={15} /></span>
	</button>
{/if}

<style>
	.show-more {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
		gap: 6px;
		padding: 6px 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
	}
	.show-more:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.chev {
		display: inline-flex;
		transition: transform 0.2s ease;
	}
	.chev.up {
		transform: rotate(180deg);
	}
	/* Room for a finger on a phone. */
	@media (max-width: 760px) {
		.show-more {
			min-height: 44px;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.chev {
			transition: none;
		}
	}
</style>
