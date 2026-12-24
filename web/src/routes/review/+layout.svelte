<script lang="ts">
	/**
	 * Review's three pages (the birds to check, the answers given, what was set aside) are for
	 * people who can answer: anyone else is told so here. Each page puts its own top on (ReviewTop),
	 * with the way to the other two.
	 */
	import Icon from '$components/Icon.svelte';
	import { auth } from '$lib/auth.svelte';

	let { children } = $props();
</script>

{#if !auth.can('member')}
	<section class="card closed">
		<span class="icon-tile mark"><Icon name="review" size={24} /></span>
		<h1 class="page-title">Review is for the station’s members</h1>
		<p>Checking detections needs an account that can review. Whoever runs the station can change yours in Station → People.</p>
		<a class="btn btn-ink" href="/">Back to Today</a>
	</section>
{:else}
	{@render children()}
{/if}

<style>
	.closed {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 14px;
		max-width: 620px;
		padding: 32px;
	}
	.closed p {
		color: var(--ink-2);
	}
	.mark {
		width: 52px;
		height: 52px;
		border-radius: 999px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
</style>
