<script lang="ts">
	/**
	 * Alerts on the device in hand: a switch that asks the browser for them, and says in plain words
	 * why it can't when it can't. As a row of a settings group (``row``) it stands among the other
	 * places alerts go; without, it is a switch for a card of someone's own account.
	 */
	import { onMount } from 'svelte';
	import SettingRow from './SettingRow.svelte';
	import { api } from '$lib/api';

	let {
		row = false,
		id,
		onchange
	}: {
		row?: boolean;
		/** The row's id, for a link to it. */
		id?: string;
		/** Called once this device has been turned on or off (the station's list of places may have changed). */
		onchange?: () => void | Promise<void>;
	} = $props();

	// What this browser can do, and whether it's asked for alerts.
	let mode = $state<'checking' | 'insecure' | 'unsupported' | 'unavailable' | 'denied' | 'off' | 'on' | 'busy'>('checking');
	let key = $state<string | null>(null);
	let note = $state<string | null>(null);

	function bytes(base64url: string): Uint8Array {
		const padded = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
		return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
	}

	async function registration() {
		return navigator.serviceWorker.ready;
	}

	onMount(async () => {
		if (!window.isSecureContext) return void (mode = 'insecure');
		if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) return void (mode = 'unsupported');
		try {
			const info = await api.pushInfo();
			if (!info.available || !info.public_key) return void (mode = 'unavailable');
			key = info.public_key;
			if (Notification.permission === 'denied') return void (mode = 'denied');
			const sub = await (await registration()).pushManager.getSubscription();
			mode = sub ? 'on' : 'off';
		} catch {
			mode = 'unavailable';
		}
	});

	async function turnOn() {
		if (!key) return;
		mode = 'busy';
		note = null;
		try {
			if ((await Notification.requestPermission()) !== 'granted') return void (mode = 'denied');
			const reg = await registration();
			const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) as BufferSource });
			const json = sub.toJSON();
			await api.pushSubscribe({ endpoint: json.endpoint!, keys: json.keys as Record<string, string> });
			mode = 'on';
			// (On the Notifications page itself, what to choose is right there.)
			note = row ? 'Alerts will come to this device.' : 'Alerts will come to this device. Choose which birds in Settings → Notifications.';
			await onchange?.();
		} catch (e) {
			mode = 'off';
			note = e instanceof Error ? e.message : String(e);
		}
	}

	async function turnOff() {
		mode = 'busy';
		try {
			const sub = await (await registration()).pushManager.getSubscription();
			if (sub) {
				await api.pushUnsubscribe(sub.endpoint).catch(() => {});
				await sub.unsubscribe();
			}
			mode = 'off';
			note = null;
			await onchange?.();
		} catch (e) {
			mode = 'on';
			note = e instanceof Error ? e.message : String(e);
		}
	}

	const says = $derived(
		mode === 'insecure'
			? 'This needs Wrennie opened over https (or on the station itself): browsers only allow alerts on a secure address.'
			: mode === 'unsupported'
				? 'This browser can’t receive alerts. On an iPhone, add Wrennie to the Home Screen first, then open it from there.'
				: mode === 'unavailable'
					? 'The station can’t send these yet: it needs Wrennie’s “push” extra (the installer includes it).'
					: mode === 'denied'
						? 'This browser said no to notifications from Wrennie. Allow them in its settings for this site, then come back.'
						: 'A notification when something worth hearing turns up, even with Wrennie closed.'
	);
</script>

{#snippet toggle()}
	<input
		class="switch"
		type="checkbox"
		checked={mode === 'on'}
		disabled={mode !== 'on' && mode !== 'off'}
		onchange={(e) => ((e.target as HTMLInputElement).checked ? turnOn() : turnOff())}
	/>
{/snippet}

{#snippet told()}
	<p class="hint" role="status">{note}</p>
{/snippet}

{#if row}
	<SettingRow label control="switch" icon="bell" {id} title="Alerts on this device" hint={says} below={note ? told : undefined}>
		{@render toggle()}
	</SettingRow>
{:else}
	<div class="push">
		<label class="switch-row">
			<span class="text">
				<span class="title">Alerts on this device</span>
				<span class="hint">{says}</span>
			</span>
			{@render toggle()}
		</label>
		{#if note}<p class="hint" role="status">{note}</p>{/if}
	</div>
{/if}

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
