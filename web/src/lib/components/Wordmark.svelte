<script lang="ts">
	/**
	 * Wrennie's mark and its name in its own lettering, side by side: how the app signs itself (the
	 * top of the menu, the sign-in page, the display). Read aloud as "Wrennie" once, by whoever
	 * places it (a link's label, or the ``label`` here when it stands alone).
	 */
	import { WORD_BOX, WORD_PATH } from '$lib/wordmark';
	import Logo from './Logo.svelte';

	let { height = 34, label = '' }: { height?: number; label?: string } = $props();
	// The lettering stands about two thirds as tall as the bird beside it.
	const letters = $derived(Math.round(height * 0.68));
	const width = $derived(Math.round((letters * WORD_BOX[2]) / WORD_BOX[3]));
</script>

<span class="wordmark" role={label ? 'img' : undefined} aria-label={label || undefined} style:gap="{Math.round(height * 0.3)}px">
	<Logo {height} />
	<svg class="letters" viewBox={WORD_BOX.join(' ')} {width} height={letters} aria-hidden="true" focusable="false">
		<path fill="currentColor" fill-rule="evenodd" d={WORD_PATH} />
	</svg>
</span>

<style>
	.wordmark {
		display: inline-flex;
		align-items: center;
		color: var(--logo, var(--forest));
	}
	.letters {
		display: block;
		flex: none;
	}
	@media (prefers-color-scheme: dark) {
		:global(:root:not([data-theme='light'])) .wordmark {
			color: var(--logo, var(--cream));
		}
	}
	:global(:root[data-theme='dark']) .wordmark {
		color: var(--logo, var(--cream));
	}
</style>
