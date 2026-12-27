<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount, tick } from 'svelte';
	import AuthShell from '$components/AuthShell.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import { ApiError } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { oldApp } from '$lib/oldapp';

	// A new station opens on a welcome; "Begin" brings the form that makes it someone's.
	let begun = $state(false);
	let codeField = $state<HTMLInputElement | null>(null);
	let nameField = $state<HTMLInputElement | null>(null);
	// The code came with the address: whoever sent its owner here held it for them.
	let handed = $state(false);

	let code = $state('');
	let displayName = $state('');
	let name = $state('');
	let nameTouched = $state(false);
	let password = $state('');
	let again = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	// A station the installer moved from BirdNET-Pi is set up already: all it needs is its owner.
	const moved = $derived(!!auth.me?.moved);
	const old = $derived(oldApp());

	/** What Wrennie does, in the order it does it. */
	const DOES: { icon: IconName; name: string; text: string }[] = [
		{ icon: 'mic', name: 'Listen', text: 'A microphone outside listens around the clock.' },
		{ icon: 'sparkle', name: 'Identify', text: 'BirdNET identifies each bird, right on the station itself.' },
		{ icon: 'birds', name: 'Explore', text: 'See what’s singing now and what was heard each day.' },
		{ icon: 'insights', name: 'Understand', text: 'Learn about arrivals, the dawn chorus and the effect of weather.' }
	];

	async function begin() {
		begun = true;
		await tick();
		(handed ? nameField : codeField)?.focus();
	}

	// The setup code can come with the address (…/setup#code=ABCD-2345): the installer ends with that
	// link, and the page that moved a station here opens it (the old app’s “Move to Wrennie”), so nobody
	// has to copy a code. It is taken out of the address at once, so the browser’s history doesn’t keep it.
	onMount(() => {
		const given = /^#code=([A-Za-z0-9]{4}-?[A-Za-z0-9]{4})$/.exec(location.hash);
		if (!given) return;
		code = given[1].toUpperCase();
		handed = true;
		void goto(location.pathname, { replaceState: true, noScroll: true, keepFocus: true });
	});

	// The sign-in name follows the name they give, until they change it themselves.
	$effect(() => {
		if (!nameTouched) name = displayName.trim().toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9._-]/g, '').slice(0, 60);
	});

	const problem = $derived.by(() => {
		if (password && password.length < 8) return 'Use at least 8 characters for the password.';
		if (again && again !== password) return 'The two passwords are different.';
		return null;
	});

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		if (problem) return;
		busy = true;
		error = null;
		try {
			await auth.setup({ code: code.trim(), name: name.trim(), display_name: displayName.trim() || undefined, password });
			// On to the rest of setting up; or, on a station that has moved, to what came over with it.
			await goto(auth.me?.moved_welcome ? '/setup/moved' : '/setup/station', { replaceState: true });
		} catch (err) {
			error = err instanceof ApiError ? err.message : 'The station couldn’t be reached. Is it running?';
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Set up · Wrennie</title></svelte:head>

{#if !begun}
	<AuthShell
		overline="Welcome"
		title={moved ? 'Your station has moved to Wrennie.' : 'Let’s put your yard on the air.'}
		lede={moved
			? `Wrennie now runs your station, with everything from ${old} brought over. You just need to create your account.`
			: 'Create your account, then follow five short steps. You can change everything later.'}
		wide
	>
		<ol class="does">
			{#each DOES as d (d.name)}
				<li>
					<span class="icon-tile" aria-hidden="true"><Icon name={d.icon} size={20} /></span>
					<span class="words">
						<span class="what">{d.name}</span>
						<span class="how">{d.text}</span>
					</span>
				</li>
			{/each}
		</ol>
		<button class="btn btn-ink lg begin" type="button" onclick={begin}>Begin<Icon name="arrowRight" size={18} /></button>
	</AuthShell>
{:else}
	<AuthShell
		title="Make this station yours."
		lede={handed
			? 'Your setup code is already filled in. Just add your name and a password.'
			: 'Enter the setup code the installer showed at the end. It proves the station is yours.'}
		wide
	>
		<form onsubmit={submit}>
			<label class="field">
				<span class="label">Setup code</span>
				<input
					bind:this={codeField}
					bind:value={code}
					autocomplete="one-time-code"
					autocapitalize="characters"
					spellcheck="false"
					placeholder="ABCD-2345"
					required
					maxlength="20"
				/>
				{#if handed}
					<span class="hint">This is filled in for you and proves the station is yours. You don’t need to change it.</span>
				{:else}
					<span class="hint">It’s also saved on the station, in a file called <span class="code">setup-code</span> in its data folder.</span>
				{/if}
			</label>
			<div class="field-row">
				<label class="field">
					<span class="label">Your name</span>
					<input bind:this={nameField} bind:value={displayName} autocomplete="name" required maxlength="60" placeholder="Ann Smith" />
				</label>
				<label class="field">
					<span class="label">Name to sign in with</span>
					<input
						bind:value={name}
						oninput={() => (nameTouched = true)}
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						required
						maxlength="60"
					/>
				</label>
			</div>
			<div class="pair">
				<div class="field-row">
					<label class="field">
						<span class="label">Password</span>
						<input bind:value={password} type="password" autocomplete="new-password" required maxlength="1024" aria-describedby="password-hint" />
					</label>
					<label class="field">
						<span class="label">Password again</span>
						<input bind:value={again} type="password" autocomplete="new-password" required maxlength="1024" />
					</label>
				</div>
				<!-- What is wrong with the passwords is said where the advice about them was. -->
				{#if problem}
					<p class="form-error" id="password-hint" role="alert">{problem}</p>
				{:else}
					<p class="under" id="password-hint">At least 8 characters. A few words together are easy to remember and hard to guess.</p>
				{/if}
			</div>
			{#if error && !problem}<p class="form-error" role="alert">{error}</p>{/if}
			<button class="btn btn-ink lg" type="submit" disabled={busy || !!problem}>
				{busy ? 'Setting up…' : 'Create my account'}
			</button>
		</form>
		<p class="help">
			You’ll be the station’s admin. You can add your family or share it with friends later in Settings → People &amp; sharing.
		</p>
	</AuthShell>
{/if}

<style>
	/* What Wrennie does: four lines, a hairline between them. */
	.does {
		display: grid;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.does li {
		display: flex;
		align-items: center;
		gap: 16px;
		padding: 12px 0;
		border-top: 1px solid var(--line);
	}
	.does li:first-child {
		border-top: 0;
		padding-top: 0;
	}
	.does .icon-tile {
		width: 44px;
		height: 44px;
		border-radius: 50%;
	}
	.words {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.what {
		font-size: 16px;
		font-weight: 650;
		letter-spacing: -0.01em;
	}
	.how {
		font-size: 14px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.begin {
		margin-top: 6px;
	}

	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	form > .btn {
		margin-top: 4px;
	}
	.pair {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.under {
		font-size: 12.5px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.help {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	.code {
		font-size: 0.92em;
	}
</style>
