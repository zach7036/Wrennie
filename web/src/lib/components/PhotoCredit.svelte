<script lang="ts">
	/**
	 * Whose photo a bird's page is showing. The photo itself is left clear (its owner wanted it as
	 * clear as the one on Today): the credit is a line of words (`line`), put under
	 * what is written about the bird, where the credit for those words already is. A photo's
	 * licence asks for its maker's name and the licence beside it, so the line is always there
	 * when a photo is.
	 *
	 * Without `line`, this is only what came of asking for another photo (`note`), written over
	 * the foot of the photo it is placed with (its parent is the positioned box around it) for
	 * as long as that is worth saying.
	 */
	import { photos } from '$lib/photos.svelte';

	let { sci, note = null, line = false }: { sci: string; note?: string | null; line?: boolean } = $props();

	const pic = $derived(photos.get(sci));
</script>

{#if line}
	{#if photos.enabled && pic}
		<p class="credit-line">
			Photo: {pic.author} ·
			{#if pic.license_url}<a href={pic.license_url} target="_blank" rel="noopener noreferrer">{pic.license}</a>{:else}{pic.license}{/if}
			· <a href={pic.source_url} target="_blank" rel="noopener noreferrer">Wikimedia Commons</a>
		</p>
	{/if}
{:else if photos.enabled && note}
	<div class="photo-credit">
		<span class="pill note" role="status">{note}</span>
	</div>
{/if}

<style>
	.photo-credit {
		position: absolute;
		left: 12px;
		right: 12px;
		bottom: 12px;
		z-index: 1;
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 6px;
		pointer-events: none;
	}
	.pill {
		pointer-events: auto;
		max-width: 100%;
		padding: 4px 11px;
		border: 0;
		border-radius: 13px;
		background: color-mix(in oklab, var(--deep) 80%, transparent);
		backdrop-filter: blur(6px);
		color: var(--on-deep);
		font-size: 11.5px;
		font-weight: 500;
		line-height: 1.4;
	}
	.note {
		flex-basis: 100%;
		background: color-mix(in oklab, var(--deep) 92%, transparent);
	}
	/* (The line of words takes its size and colour from where it is put: `--credit-ink`.) */
	.credit-line {
		margin: 0;
		font-size: 12.5px;
		color: var(--credit-ink, var(--ink-3));
	}
	.credit-line a {
		color: inherit;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.credit-line a:hover {
		color: var(--credit-ink-hover, var(--ink));
	}
	@media (max-width: 760px) {
		.credit-line a {
			display: inline-block;
			padding: 6px 0;
		}
	}
</style>
