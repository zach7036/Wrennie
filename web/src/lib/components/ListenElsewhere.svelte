<script lang="ts">
	/**
	 * The microphone in another app: an address that VLC, a network speaker or Home Assistant can
	 * play. It holds a key that opens that one stream and nothing else; the station keeps only the
	 * key's hash, so the address is shown once, when it is made.
	 */
	import Icon from './Icon.svelte';
	import { api, ApiError, type ListeningAddress } from '$lib/api';
	import { copyText } from '$lib/copy';
	import { dayMonth } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let { open = $bindable(false) }: { open?: boolean } = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let address = $state<ListeningAddress | null>(null);
	/** The address just made, shown this once. */
	let made = $state<string | null>(null);
	/** It starts with an address only this device can open. */
	let onlyHere = $state(false);
	let asking = $state<'new' | 'off' | null>(null);
	let busy = $state(false);
	let error = $state<string | null>(null);
	let copied = $state(false);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			made = null;
			asking = null;
			error = null;
			copied = false;
			dialog.showModal();
			api.listeningAddress().then(
				(v) => (address = v),
				(e) => (error = said(e))
			);
		} else if (!open && dialog.open) dialog.close();
	});

	const said = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

	async function make() {
		busy = true;
		error = null;
		try {
			const got = await api.makeListeningAddress();
			address = got;
			// The address people reach the station at, when it has been told; otherwise the one in use now.
			made = `${got.web_address || location.origin}${got.path}`;
			onlyHere = !got.web_address && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
			asking = null;
			copied = false;
		} catch (e) {
			error = said(e);
		} finally {
			busy = false;
		}
	}

	async function turnOff() {
		busy = true;
		error = null;
		try {
			address = await api.removeListeningAddress();
			made = null;
			asking = null;
		} catch (e) {
			error = said(e);
		} finally {
			busy = false;
		}
	}

	async function copy() {
		if (made) copied = await copyText(made, dialog ?? document.body);
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="elsewhere-title" onclose={() => (open = false)} onclick={(e) => e.target === dialog && !busy && (open = false)}>
	<div class="box">
		<h2 id="elsewhere-title">Play in other apps</h2>
		<p class="lead">
			VLC, a network speaker or Home Assistant can play the station’s microphone from an address. Whoever has the address can listen, and
			that is all it lets them do. The station makes the sound into MP3 only while something is playing it.
		</p>

		{#if error}<p class="form-error" role="alert">{error}</p>{/if}

		{#if !address}
			{#if !error}<div class="skeleton" style="height: 72px; border-radius: 12px" aria-hidden="true"></div>{/if}
		{:else if !address.available}
			<p class="note">This station’s sound library is too old to make MP3, so there is no address to give.</p>
		{:else if made}
			<div class="made">
				<span class="label">Here’s the address. Copy it now: it won’t be shown again.</span>
				<code>{made}</code>
				{#if onlyHere}
					<span class="hint">
						This one starts with an address only this device can open. Tell the station its web address
						(<a href="/station/settings/station#address-title">Settings → Station</a>) and it will start with that.
					</span>
				{/if}
				<span class="hint">In VLC: Media → Open Network Stream. In Home Assistant: a media player’s “Play media” with this address.</span>
			</div>
		{:else if asking}
			<p class="note" role="status">
				{asking === 'new'
					? 'The address in use now will stop working, in every app that has it. Make a new one?'
					: 'The address will stop working, in every app that has it. Turn it off?'}
			</p>
		{:else if address.on}
			<p class="note">
				There is an address{address.created_utc_ms ? `, made ${dayMonth(address.created_utc_ms, station.tz)}` : ''}. It was shown when it was made
				and isn’t kept anywhere it could be read, so if it is lost, make a new one.
				{#if address.listeners}{address.listeners === 1 ? 'One app is' : `${address.listeners} apps are`} playing it now.{/if}
			</p>
		{:else}
			<p class="note">There is no address yet.</p>
		{/if}
		{#if address && !address.listening_allowed}
			<p class="note warn">
				Listening in is turned off (<a href="/station/settings/listening#live-title">Settings → Listening</a>), so the address plays nothing until
				it is turned on.
			</p>
		{/if}

		<footer>
			{#if made}
				<button class="btn btn-ink" type="button" onclick={copy}><Icon name={copied ? 'check' : 'link'} size={16} />{copied ? 'Copied' : 'Copy the address'}</button>
				<button class="btn btn-line" type="button" onclick={() => (open = false)}>Done</button>
			{:else if asking}
				<button class="btn btn-line" type="button" disabled={busy} onclick={() => (asking = null)}>Keep it</button>
				<button class="btn btn-ink" type="button" disabled={busy} onclick={asking === 'new' ? make : turnOff}>
					{busy ? 'Working…' : asking === 'new' ? 'Make a new address' : 'Turn it off'}
				</button>
			{:else}
				<button class="btn btn-line" type="button" onclick={() => (open = false)}>Close</button>
				{#if address?.available && address.on}
					<button class="btn btn-line" type="button" onclick={() => (asking = 'off')}>Turn it off</button>
					<button class="btn btn-ink" type="button" onclick={() => (asking = 'new')}>Make a new address</button>
				{:else if address?.available}
					<button class="btn btn-ink" type="button" disabled={busy} onclick={make}>{busy ? 'Working…' : 'Make an address'}</button>
				{/if}
			{/if}
		</footer>
	</div>
</dialog>

<style>
	dialog {
		width: min(560px, calc(100vw - 24px));
		max-height: calc(100dvh - 24px);
		margin: auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: 22px;
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
	}
	dialog::backdrop {
		background: color-mix(in srgb, var(--deep) 55%, transparent);
	}
	.box {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 24px;
	}
	h2 {
		font-size: 24px;
		line-height: 1.15;
		letter-spacing: -0.02em;
	}
	.lead,
	.note {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.note.warn {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
	}
	.note a,
	.hint a {
		font-weight: 600;
		text-decoration: underline;
	}
	.made {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px 16px;
		border-radius: 14px;
		background: var(--sunken);
	}
	.label {
		font-size: 13.5px;
		font-weight: 600;
	}
	code {
		padding: 10px 12px;
		border-radius: 10px;
		background: var(--surface);
		border: 1px solid var(--line);
		font-family: var(--code);
		font-size: 12.5px;
		overflow-wrap: anywhere;
		user-select: all;
	}
	.hint {
		font-size: 12.5px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	footer {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
		margin-top: 4px;
	}
</style>
