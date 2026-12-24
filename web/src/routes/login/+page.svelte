<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import AuthShell from '$components/AuthShell.svelte';
	import { ApiError } from '$lib/api';
	import { auth } from '$lib/auth.svelte';

	let name = $state('');
	let password = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	/** Where to go after signing in: back where they were, but never off the station. */
	const next = $derived.by(() => {
		const wanted = page.url.searchParams.get('next') ?? '/';
		return wanted.startsWith('/') && !wanted.startsWith('//') && !wanted.startsWith('/login') ? wanted : '/';
	});

	const station = $derived(auth.me?.station ?? '');

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		if (!name.trim() || !password) {
			error = 'Enter your name and your password.';
			return;
		}
		busy = true;
		error = null;
		try {
			await auth.login(name.trim(), password);
			await goto(next, { replaceState: true });
		} catch (err) {
			error = err instanceof ApiError ? err.message : 'The station could not be reached. Is it running?';
			password = '';
		} finally {
			busy = false;
		}
	}

	function fillDemo() {
		name = 'demo';
		password = 'maple-lane';
	}
</script>

<svelte:head><title>Sign in · Wrennie</title></svelte:head>

<AuthShell title={station ? `Sign in to ${station}.` : 'Sign in to your station.'}>
	{#if auth.expired}
		<p class="aside">You were signed out. Sign in again to carry on.</p>
	{/if}
	{#if auth.me?.demo}
		<p class="aside">
			This is the demo station. Sign in as <span class="code">demo</span> with the password
			<span class="code">maple-lane</span>.
			<button type="button" class="fill" onclick={fillDemo}>Fill it in</button>
		</p>
	{/if}
	<form onsubmit={submit}>
		<label class="field">
			<span class="label">Name</span>
			<input bind:value={name} autocomplete="username" autocapitalize="none" spellcheck="false" required maxlength="60" />
		</label>
		<label class="field">
			<span class="label">Password</span>
			<input bind:value={password} type="password" autocomplete="current-password" required maxlength="1024" />
		</label>
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		<!-- Solid from the start: the fields say themselves when one of them has been left empty. -->
		<button class="btn btn-ink lg" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
	</form>
	<!-- (No link by mail: a station sends none. The page says how a new password is set, by whom.) -->
	<p class="help">Forgot your password? <a href="/login/forgot">How to set a new one</a></p>
</AuthShell>

<style>
	form {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	/* The two fields and the button are a size larger here: they are all the page is for. */
	form .field input {
		min-height: 52px;
		border-radius: 14px;
		font-size: 16px;
	}
	form .btn {
		margin-top: 6px;
	}
	.aside {
		padding: 12px 14px;
		border-radius: 12px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
		line-height: 1.5;
	}
	.fill {
		border: 0;
		background: none;
		padding: 0 0 0 4px;
		color: var(--moss-ink);
		font-weight: 700;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.help {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	.help a {
		color: var(--ink);
		font-weight: 650;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.code {
		font-size: 0.92em;
	}
</style>
