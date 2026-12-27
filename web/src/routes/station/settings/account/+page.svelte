<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import ChoiceRow from '$components/ChoiceRow.svelte';
	import Icon from '$components/Icon.svelte';
	import PushToggle from '$components/PushToggle.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import ShowMore, { capped, overLimit } from '$components/ShowMore.svelte';
	import { api, ApiError, type SignedInSession } from '$lib/api';
	import { CLOCKS, NUMBERS, TEMPERATURES, WINDS, word } from '$lib/appearance';
	import { auth } from '$lib/auth.svelte';
	import { ago, number, time } from '$lib/format';
	import { BOOSTS, HIGH_CUTS, LOW_CUTS, PITCHES, player } from '$lib/player.svelte';
	import { prefs } from '$lib/prefs.svelte';
	import { station } from '$lib/station.svelte';
	import { degrees, tempUnit, windSpeed } from '$lib/weather';

	let sessions = $state<SignedInSession[]>([]);
	// The latest few places are shown (this one first); the rest are a press away.
	const PLACES = 6;
	let allPlaces = $state(false);
	let current = $state('');
	let next = $state('');
	let again = $state('');
	let busy = $state(false);
	let message = $state<{ ok: boolean; text: string } | null>(null);

	async function loadSessions() {
		try {
			// This one first, then the others by when they were last used.
			sessions = (await api.mySessions()).items.sort((a, b) => Number(b.current) - Number(a.current) || b.last_used_utc_ms - a.last_used_utc_ms);
		} catch {
			sessions = [];
		}
	}
	onMount(loadSessions);

	const problem = $derived(next && next.length < 8 ? 'Use at least 8 characters.' : again && again !== next ? 'The two new passwords are different.' : null);

	async function change(e: SubmitEvent) {
		e.preventDefault();
		if (problem) return;
		busy = true;
		message = null;
		try {
			await api.changePassword(current, next);
			message = { ok: true, text: 'Your password has been changed. You’ve been signed out everywhere else.' };
			current = next = again = '';
			await loadSessions();
		} catch (err) {
			message = { ok: false, text: err instanceof ApiError ? err.message : String(err) };
		} finally {
			busy = false;
		}
	}

	async function end(id: number) {
		await api.endSession(id);
		await loadSessions();
	}

	async function signOut() {
		await auth.logout();
		await goto('/login', { replaceState: true });
	}

	// Your own choices: "The station’s" first (follow whatever its admins chose), then each choice.
	const withStation = <T extends string>(options: readonly { value: T; label: string }[]) =>
		[{ value: null, label: 'The station’s' }, ...options] as { value: T | null; label: string }[];
	const THEMES = [
		{ value: 'auto', label: 'Automatic' },
		{ value: 'light', label: 'Light' },
		{ value: 'dark', label: 'Dark' }
	] as const;
	/** Under a choice that follows the station: what that comes to for you right now, and why. */
	const following = (key: 'theme' | 'clock' | 'numbers' | 'temperature' | 'wind', now: string) =>
		prefs.own[key] !== undefined ? '' : prefs.station[key] === null ? `Now ${word(now)}, following this device.` : `Now ${word(now)}, as the station has it.`;
	const sampleNow = $derived(
		`${time(Date.now(), station.tz)} · ${number(1234.5)} · ${degrees(21)}${tempUnit()} · ${windSpeed(5.4)}`
	);

	const roleText = $derived(
		auth.me?.role === 'admin'
			? 'You can change the station’s settings, add people and share it.'
			: auth.me?.role === 'member'
				? 'You can review detections, choose favorites and write notes.'
				: 'You can look around and listen.'
	);
</script>

<svelte:head><title>Your account · Settings · Wrennie</title></svelte:head>

<section class="card you" aria-labelledby="you-title">
	<span class="icon-tile" aria-hidden="true"><Icon name="user" size={20} /></span>
	<div class="you-text">
		<h2 id="you-title">{auth.me?.user?.display_name ?? 'You'}</h2>
		<p>Signed in as <strong>{auth.me?.user?.name}</strong>. {roleText}</p>
	</div>
	<button class="btn btn-line" type="button" onclick={signOut}><Icon name="signOut" size={16} />Sign out</button>
</section>

<SettingGroup
	id="look"
	titleId="look-title"
	title="How Wrennie looks for you"
	lead="These choices are only for you and apply wherever you sign in. “The station’s” uses what the station’s admins chose for everyone, or your device’s own setting if they left it on automatic."
>
	<ChoiceRow label="Theme" hint={following('theme', prefs.theme)} options={withStation(THEMES)} value={prefs.own.theme ?? null} onchange={(v) => prefs.choose('theme', v)} />
	<ChoiceRow label="Clock" hint={following('clock', prefs.clock)} options={withStation(CLOCKS)} value={prefs.own.clock ?? null} onchange={(v) => prefs.choose('clock', v)} />
	<ChoiceRow label="Numbers" hint={following('numbers', prefs.numbers)} options={withStation(NUMBERS)} value={prefs.own.numbers ?? null} onchange={(v) => prefs.choose('numbers', v)} />
	<ChoiceRow
		label="Temperature"
		hint={following('temperature', prefs.temperature)}
		options={withStation(TEMPERATURES)}
		value={prefs.own.temperature ?? null}
		onchange={(v) => prefs.choose('temperature', v)}
	/>
	<ChoiceRow label="Wind" hint={following('wind', prefs.wind)} options={withStation(WINDS)} value={prefs.own.wind ?? null} onchange={(v) => prefs.choose('wind', v)} />
	<div class="block stack">
		<p class="sample"><span class="overline">For you, right now</span><span class="mono">{sampleNow}</span></p>
		{#if prefs.error}<p class="form-error" role="alert">Your choice works on this device, but it couldn’t be saved to your account: {prefs.error}</p>{/if}
	</div>
</SettingGroup>

<SettingGroup
	id="listening"
	titleId="listening-title"
	title="Listening aids"
	lead="These change how recordings sound to you, wherever you sign in. They don’t affect what the station detects or records. You’ll also find them in the ⋯ menu on every recording."
>
	<SettingRow
		label
		title="Lower the pitch"
		hint="Many birds sing at high pitches (4 to 8 kHz) that become harder to hear with age. This plays recordings an octave lower at the same speed, so songs like a warbler’s are easier to hear."
	>
		<select value={player.aids.pitch} onchange={(e) => player.set('pitch', Number(e.currentTarget.value))}>
			{#each PITCHES as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
		</select>
	</SettingRow>
	<SettingRow label title="Volume boost">
		<select value={player.aids.boost_db} onchange={(e) => player.set('boost_db', Number(e.currentTarget.value))}>
			{#each BOOSTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
		</select>
	</SettingRow>
	<SettingRow label title="Leave out rumble">
		<select value={player.aids.low_cut_hz} onchange={(e) => player.set('low_cut_hz', Number(e.currentTarget.value))}>
			{#each LOW_CUTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
		</select>
	</SettingRow>
	<SettingRow label title="Leave out hiss">
		<select value={player.aids.high_cut_hz} onchange={(e) => player.set('high_cut_hz', Number(e.currentTarget.value))}>
			{#each HIGH_CUTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
		</select>
	</SettingRow>
</SettingGroup>

{#if auth.can('member')}
	<SettingGroup title="This device" titleId="device-title">
		<div class="block"><PushToggle /></div>
	</SettingGroup>
{/if}

<SettingGroup title="Password" titleId="password-title">
	<form class="block" onsubmit={change}>
		<label class="field">
			<span class="label">Current password</span>
			<input type="password" bind:value={current} autocomplete="current-password" required />
		</label>
		<div class="field-row">
			<label class="field">
				<span class="label">New password</span>
				<input type="password" bind:value={next} autocomplete="new-password" required />
			</label>
			<label class="field">
				<span class="label">New password again</span>
				<input type="password" bind:value={again} autocomplete="new-password" required />
			</label>
		</div>
		{#if problem}<p class="form-error">{problem}</p>{/if}
		{#if message}<p class={message.ok ? 'done' : 'form-error'} role="status">{message.text}</p>{/if}
		<div class="actions">
			<button class="btn btn-ink" type="submit" disabled={busy || !!problem || !current || !next || next !== again}>
				{busy ? 'Changing…' : 'Change password'}
			</button>
		</div>
	</form>
</SettingGroup>

<SettingGroup title="Where you’re signed in" titleId="where-title">
	<ul class="sessions">
		{#each capped(sessions, PLACES, allPlaces) as s (s.id)}
			<li>
				<span class="who">
					<span class="name">{s.label || 'A browser'}{s.current ? ' · this one' : ''}</span>
					<span class="sub">Last used {ago(Math.max(0, Math.round((Date.now() - s.last_used_utc_ms) / 1000)))}</span>
				</span>
				{#if !s.current}<button class="btn btn-quiet sm" type="button" onclick={() => end(s.id)}>Sign it out</button>{/if}
			</li>
		{/each}
	</ul>
	{#if overLimit(sessions.length, PLACES)}
		<div class="block"><ShowMore total={sessions.length} limit={PLACES} bind:open={allPlaces} what="places" /></div>
	{/if}
</SettingGroup>

<style>
	/* Who is signed in, in one row: the name, what they can do here, and the way out. */
	.you {
		display: flex;
		align-items: center;
		gap: 14px 16px;
		flex-wrap: wrap;
		padding: 18px 22px;
	}
	.you-text {
		flex: 1 1 240px;
		min-width: 0;
	}
	.you h2 {
		font-size: 19px;
		line-height: 1.2;
		letter-spacing: -0.015em;
	}
	.you p {
		margin-top: 3px;
		font-size: 14.5px;
		color: var(--ink-2);
	}
	.you strong {
		color: var(--ink);
	}
	.stack,
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.actions {
		display: flex;
		justify-content: flex-end;
	}
	.done {
		padding: 10px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
	}
	.sessions {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.sessions li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		min-height: 64px;
		padding: 12px 22px;
		border-top: 1px solid var(--line);
	}
	.sessions li:first-child {
		border-top: 0;
	}
	.who {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		font-size: 15px;
		font-weight: 650;
		overflow-wrap: anywhere;
	}
	.sub {
		font-size: 13px;
		color: var(--ink-3);
	}
	.sample {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 14px 16px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
	}
	.sample .mono {
		font-size: 15px;
		color: var(--ink);
	}
	@media (max-width: 600px) {
		.you {
			padding: 16px;
		}
		.sessions li {
			padding: 12px 16px;
		}
		/* A thumb's worth of button on a phone. */
		.sessions .btn {
			height: 44px;
		}
	}
</style>
