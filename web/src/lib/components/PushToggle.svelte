<script lang="ts">
	/**
	 * Pop-ups on the device in hand, as a switch for a card of someone's own account. It says in plain
	 * words why it can't when it can't.
	 */
	import { onMount } from 'svelte';
	import { deviceWord, Popups, type PopupMode } from '$lib/device.svelte';

	const popups = new Popups();
	const word = deviceWord();
	onMount(() => void popups.check());

	const SAYS: Partial<Record<PopupMode, string>> = {
		busy: window.isSecureContext ? 'Your browser asks if that’s OK.' : 'Answer in the window that opened.',
		insecure:
			word === 'computer'
				? 'This needs a secure (https) address, or your station’s address at home.'
				: `A ${word} only shows them from a secure (https) address. Settings → Notifications has a way that works without one.`,
		unsupported: 'This browser can’t show them. On an iPhone, add Wrennie to the Home Screen first, then open it from there.',
		unavailable: 'The station can’t send these yet. It needs Wrennie’s “push” extra, which the installer includes.',
		denied: 'This browser is blocking notifications. Allow them for this page in its settings, then come back.'
	};
	const says = $derived(SAYS[popups.mode] ?? (word === 'computer' ? 'A pop-up for new, returning and rare birds, even with Wrennie closed, as long as your browser is running.' : 'A notification for new, returning and rare birds, even with Wrennie closed.'));
</script>

<div class="push">
	<label class="switch-row">
		<span class="text">
			<span class="title">Alerts on this device</span>
			<span class="hint">{says}</span>
		</span>
		<input
			class="switch"
			type="checkbox"
			checked={popups.mode === 'on'}
			disabled={popups.mode !== 'on' && popups.mode !== 'off'}
			onchange={async (e) => {
				const box = e.currentTarget;
				await (box.checked ? popups.turnOn() : popups.turnOff());
				box.checked = popups.mode === 'on';
			}}
		/>
	</label>
	{#if popups.note}<p class="hint" role="status">{popups.note}</p>{/if}
</div>

<style>
	.push {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
</style>
