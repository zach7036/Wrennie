<script lang="ts">
	/**
	 * Asking what to delete: the detections with their recordings, or only the recordings (the
	 * detections stay and still count). Either way it waits in Recently deleted for thirty days.
	 */
	import ConfirmDialog from './ConfirmDialog.svelte';
	import { number } from '$lib/format';

	type What = 'detections' | 'recordings';

	let {
		open = $bindable(false),
		count,
		recordings = true,
		busy = false,
		onconfirm
	}: {
		open?: boolean;
		/** How many are being deleted. */
		count: number;
		/** Whether there is a recording to delete on its own (a detection without one can only go whole). */
		recordings?: boolean;
		busy?: boolean;
		onconfirm: (what: What) => void | Promise<void>;
	} = $props();

	let what = $state<What>('detections');
	const one = $derived(count === 1);

	// Each time it opens, it starts from the usual choice.
	$effect(() => {
		if (open) what = 'detections';
	});

	const action = $derived(what === 'recordings' ? (one ? 'Delete the recording' : 'Delete the recordings') : one ? 'Delete the detection' : 'Delete the detections');
</script>

<ConfirmDialog bind:open title={one ? 'Delete this one?' : `Delete these ${number(count)}?`} {action} danger {busy} onconfirm={() => onconfirm(what)}>
	{#if recordings}
		<div class="choice" role="radiogroup" aria-label="What to delete">
			<label class:on={what === 'detections'}>
				<input type="radio" name="delete-what" value="detections" bind:group={what} />
				<span>
					<strong>{one ? 'The detection and its recording' : 'The detections and their recordings'}</strong>
					<span>{one ? 'It leaves' : 'They leave'} your counts, as if never heard.</span>
				</span>
			</label>
			<label class:on={what === 'recordings'}>
				<input type="radio" name="delete-what" value="recordings" bind:group={what} />
				<span>
					<strong>Only the {one ? 'recording' : 'recordings'}</strong>
					<span>The {one ? 'detection stays and still counts' : 'detections stay and still count'}; you just can’t play {one ? 'it' : 'them'}.</span>
				</span>
			</label>
		</div>
		<p>Either way {one ? 'it waits' : 'they wait'} in Recently deleted for 30 days, and can be put back from there.</p>
	{:else}
		<p>
			{one ? 'This detection leaves' : 'These detections leave'} your counts, as if never heard. {one ? 'It waits' : 'They wait'} in Recently deleted for 30 days, and can be put
			back from there.
		</p>
	{/if}
</ConfirmDialog>

<style>
	.choice {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	label {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 12px 14px;
		border: 1px solid var(--line);
		border-radius: 14px;
		cursor: pointer;
	}
	label.on {
		border-color: var(--moss);
		background: var(--moss-soft);
	}
	input {
		margin-top: 3px;
		accent-color: var(--moss);
	}
	label > span {
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	strong {
		font-size: 14.5px;
		color: var(--ink);
	}
</style>
