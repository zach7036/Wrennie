<script lang="ts">
	/**
	 * Asking before something that matters: what will happen, in a sentence or two (and choices, if
	 * there are any), then Cancel or the action by name. Esc and a click outside cancel.
	 */
	import type { Snippet } from 'svelte';

	let {
		open = $bindable(false),
		title,
		action,
		danger = false,
		busy = false,
		onconfirm,
		children
	}: {
		open?: boolean;
		title: string;
		/** The button that goes ahead, named for what it does: "Delete recordings". */
		action: string;
		danger?: boolean;
		busy?: boolean;
		onconfirm: () => void | Promise<void>;
		children?: Snippet;
	} = $props();

	// (Its own id: a page with two of these had both named after the first one's heading, so a
	// screen reader announced "Pause listening?" for the box that asks about restarting.)
	const uid = $props.id();
	let dialog = $state<HTMLDialogElement | null>(null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="{uid}-title" onclose={() => (open = false)} onclick={(e) => e.target === dialog && !busy && (open = false)}>
	<div class="box">
		<h2 id="{uid}-title">{title}</h2>
		<div class="what">{@render children?.()}</div>
		<footer>
			<button class="btn btn-line" type="button" disabled={busy} onclick={() => (open = false)}>Cancel</button>
			<button class="btn {danger ? 'btn-danger' : 'btn-ink'}" type="button" disabled={busy} onclick={() => onconfirm()}>{busy ? 'Working…' : action}</button>
		</footer>
	</div>
</dialog>

<style>
	dialog {
		width: min(480px, calc(100vw - 24px));
		margin: 14vh auto auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
	}
	.box {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 26px;
	}
	h2 {
		font-size: 22px;
		line-height: 1.2;
		letter-spacing: -0.02em;
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 12px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	footer {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
		margin-top: 8px;
	}
	/* Going ahead with something that can't be undone is the one filled red button. */
	.btn-danger,
	.btn-danger:hover:not(:disabled) {
		border-color: transparent;
		background: var(--danger);
		color: var(--surface);
	}
	.btn-danger:hover:not(:disabled) {
		opacity: 0.9;
	}
	@media (max-width: 480px) {
		.box {
			padding: 20px;
		}
		footer .btn {
			flex: 1 1 auto;
		}
	}
</style>
