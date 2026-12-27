<script lang="ts">
	/**
	 * The last step of alerts on a phone. Wrennie's website asked the phone (a station at home has no
	 * secure page of its own to ask from), and opened this page with the answer, which is given to the
	 * station here. Nobody need be signed in on the phone: the code it scanned is in the address too.
	 */
	import { onMount } from 'svelte';
	import AuthShell from '$components/AuthShell.svelte';
	import { api, ApiError } from '$lib/api';
	import { deviceWord } from '$lib/device.svelte';
	import { readAnswer } from '$lib/phonelink';

	const word = deviceWord() === 'tablet' ? 'tablet' : 'phone';
	const told = readAnswer(location.hash);
	let done = $state(false);
	let error = $state<string | null>(null);
	let over = $state(false); // the code can't be used any more: trying again won't help

	async function finish() {
		if (!told) return;
		error = null;
		try {
			await api.finishPhone(told.code, told.answer);
			done = true;
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'The station could not be reached. Is it running?';
			over = e instanceof ApiError && e.status === 404;
		}
	}
	onMount(finish);
</script>

<svelte:head><title>Alerts on your {word} · Wrennie</title></svelte:head>

<AuthShell title={!told ? `Alerts on your ${word}` : done ? 'Alerts are on.' : error ? 'Not connected yet.' : `Connecting your ${word}…`} promise={false}>
	{#if !told}
		<p class="help">Start in Wrennie, under Settings → Notifications → My phone.</p>
	{:else if done}
		<p class="help" role="status">A test alert is on its way to this {word}. You can close this page.</p>
	{:else if error}
		<p class="form-error" role="alert">{error}</p>
		{#if !over}<button class="btn btn-ink lg" type="button" onclick={finish}>Try again</button>{/if}
	{:else}
		<p class="help" role="status">This takes a few seconds.</p>
	{/if}
</AuthShell>

<style>
	.help {
		font-size: 17px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.btn {
		align-self: flex-start;
	}
</style>
