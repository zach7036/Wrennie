<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import AuthShell from '$components/AuthShell.svelte';
	import { ApiError } from '$lib/api';
	import { auth } from '$lib/auth.svelte';

	let error = $state<string | null>(null);

	onMount(async () => {
		try {
			// Who is here already is asked first. A browser that has opened the link before (a television
			// switched on again) is still signed in by it, and then the station takes no request that
			// doesn't show it knows so. Someone signed in with an account goes in as themselves.
			await auth.load();
			if (auth.me?.kind !== 'user') await auth.openShareLink(page.params.token ?? '');
			// "?to=display" opens the wall display; anything else opens the station's front page.
			await goto(page.url.searchParams.get('to') === 'display' ? '/display' : '/', { replaceState: true });
		} catch (err) {
			error = err instanceof ApiError ? err.message : 'The station could not be reached.';
		}
	});

	const station = $derived(auth.me?.station ?? '');
</script>

<svelte:head><title>Shared station · Wrennie</title></svelte:head>

<!-- The line about recordings is for whoever runs a station; a visitor isn't told it is theirs. -->
<AuthShell title={error ? 'This link doesn’t work.' : station ? `Opening ${station}…` : 'Opening the station…'} promise={false}>
	{#if error}
		<p class="form-error" role="alert">{error}</p>
		<p class="help">Ask whoever shared it for a new link. If you have an account here, <a href="/login">sign in</a> instead.</p>
	{:else}
		<p class="help">You’ve been given a link to look around this station.</p>
	{/if}
</AuthShell>

<style>
	.help {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.help a {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
</style>
