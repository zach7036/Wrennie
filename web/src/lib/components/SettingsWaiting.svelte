<script lang="ts">
	/**
	 * In a settings page's place until its settings have arrived: a grey block while they are on
	 * their way, and when they didn't come, that they didn't, with a way to ask again (it asks by
	 * itself once the station answers). Never the form: what it starts out with isn't what is set.
	 */
	import { untrack } from 'svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { settingsEditor } from '$lib/settings.svelte';

	let { again, tall = 320 }: { again: () => void; tall?: number } = $props();

	/** Asked again by itself this often at most: where only the settings don't come through (something
	 * in between stops them) while everything else does, the station is "back" again at once each time. */
	const EVERY_MS = 5000;
	let asked = 0;
	$effect(() => {
		if (!connectivity.back) return;
		const timer = setTimeout(
			() => {
				if (!untrack(() => settingsEditor.failed)) return;
				asked = Date.now();
				again();
			},
			Math.max(0, asked + EVERY_MS - Date.now())
		);
		return () => clearTimeout(timer);
	});
</script>

{#if settingsEditor.failed}
	<section class="card empty" role="alert">
		<h2 class="section-title">These settings couldn’t be loaded</h2>
		<p>The station didn’t answer just now. Nothing has been changed.</p>
		<button class="btn btn-line" type="button" onclick={again}>Try again</button>
	</section>
{:else}
	<div class="skeleton" style="height: {tall}px; border-radius: 22px" aria-hidden="true"></div>
{/if}

<style>
	.empty {
		display: grid;
		justify-items: start;
		gap: 10px;
		padding: 26px;
	}
	p {
		margin: 0;
		color: var(--ink-2);
	}
</style>
