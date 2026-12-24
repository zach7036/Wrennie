<script lang="ts">
	import { beforeNavigate } from '$app/navigation';
	import Icon from './Icon.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { settingsEditor } from '$lib/settings.svelte';

	let { dirty, onsave, onreset }: { dirty: boolean; onsave: () => void; onreset: () => void } = $props();

	// Changes not saved yet: ask before leaving the page (closing the tab gets the browser's own question).
	beforeNavigate(({ cancel, willUnload }) => {
		if (!dirty || connectivity.reloading) return; // (reloading for another page: asked already)
		if (willUnload) cancel();
		else if (!confirm('Leave without saving your changes?')) cancel();
	});

	// After a save: whether the station has taken it up, from its heartbeat.
	const after = $derived.by(() => {
		const s = settingsEditor.current;
		if (!settingsEditor.savedAt || !s || dirty) return null;
		if (s.applied_revision === s.revision) return { tone: 'moss', text: 'Saved. The station is using these settings.' };
		if (settingsEditor.appOnly) return { tone: 'moss', text: 'Saved.' };
		if (s.applied_revision === null) return { tone: 'quiet', text: 'Saved. The station will use these settings when it starts listening.' };
		return { tone: 'quiet', text: 'Saved. The station is taking them up…' };
	});
</script>

<!-- (While there is something to save, what floats over the page keeps out of the way: data-asking.) -->
<div class="bar" class:show={dirty || !!after || !!settingsEditor.error} data-asking={dirty ? "" : undefined}>
	{#if settingsEditor.error}
		<p class="form-error" role="alert">{settingsEditor.error}</p>
	{:else if after}
		<div class="said">
			<p class="status {after.tone}" role="status">
				{#if after.tone === 'moss'}<Icon name="check" size={15} weight={2.4} />{/if}{after.text}
			</p>
			{#if settingsEditor.effects.length && after.tone !== 'moss'}
				<ul class="effects">
					{#each settingsEditor.effects as e (e.key)}<li>{e.text}</li>{/each}
				</ul>
			{/if}
		</div>
	{:else if dirty}
		<p class="status quiet">You have changes that aren’t saved yet.</p>
	{/if}
	{#if dirty}
		<div class="actions">
			<button class="btn btn-line" type="button" onclick={onreset} disabled={settingsEditor.saving}>Undo changes</button>
			<button class="btn btn-ink" type="button" onclick={onsave} disabled={settingsEditor.saving}>
				{settingsEditor.saving ? 'Saving…' : 'Save changes'}
			</button>
		</div>
	{/if}
</div>

<style>
	/* It floats over the foot of the page while there is something to save, clear of the player. */
	.bar {
		display: none;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 10px 16px;
		position: sticky;
		bottom: calc(16px + var(--player-room, 0px));
		z-index: 5;
		padding: 12px 14px 12px 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
		box-shadow: var(--shadow-lg);
	}
	.bar.show {
		display: flex;
	}
	.bar > .form-error {
		flex: 1 1 260px;
	}
	.said {
		display: flex;
		flex-direction: column;
		gap: 4px;
		flex: 1 1 260px;
		min-width: 0;
	}
	.actions {
		display: flex;
		justify-content: flex-end;
		gap: 10px;
		flex-wrap: wrap;
		margin-left: auto;
	}
	.status {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 14px;
		font-weight: 600;
	}
	.status.moss {
		color: var(--moss-ink);
	}
	.status.quiet {
		color: var(--ink-2);
	}
	.effects {
		margin: 0;
		padding-left: 20px;
		font-size: 13px;
		color: var(--ink-3);
	}
	@media (max-width: 1023px) {
		/* The bar of tabs lies along the bottom of a phone or a tablet. */
		.bar {
			bottom: calc(92px + var(--player-room, 0px) + env(safe-area-inset-bottom));
		}
	}
	@media (max-width: 480px) {
		.bar {
			padding: 12px 14px;
		}
		.actions .btn {
			flex: 1 1 auto;
		}
	}
</style>
