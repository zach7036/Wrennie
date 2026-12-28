<script lang="ts">
	import { onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import ShowMore, { capped, overLimit } from '$components/ShowMore.svelte';
	import { api, ApiError, type ApiToken, type AuditEntry, type Person, type Role, type ShareLink } from '$lib/api';
	import { copyText } from '$lib/copy';
	import { ago, dayMonth } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	let people = $state<Person[]>([]);
	let you = $state<number | null>(null);
	let links = $state<ShareLink[]>([]);
	let tokens = $state<ApiToken[]>([]);
	let log = $state<AuditEntry[]>([]);
	// The latest few lines of the log are shown; the rest are a press away.
	const LATEST = 8;
	let allLog = $state(false);
	let error = $state<string | null>(null);

	// Adding someone
	let adding = $state(false);
	let newPerson = $state({ display_name: '', name: '', role: 'member' as Role, password: '' });
	// A new link or token is shown once, then only its label
	let madeLink = $state<string | null>(null);
	/** Whether that link starts with an address only this device can open (the station hasn't been told its own). */
	let madeHere = $state(false);
	let madeToken = $state<string | null>(null);
	let linkLabel = $state('For friends');
	let linkListen = $state(false);
	let linkDays = $state<number | ''>('');
	let tokenLabel = $state('');
	let tokenScope = $state<'read' | 'write'>('read');
	let resetFor = $state<number | null>(null);
	let removing = $state<number | null>(null);
	let resetPassword = $state('');

	const ROLES: { value: Role; label: string; text: string }[] = [
		{ value: 'admin', label: 'Admin', text: 'Can change settings, add people and share the station' },
		{ value: 'member', label: 'Member', text: 'Reviews detections, keeps favorites and notes' },
		{ value: 'viewer', label: 'Viewer', text: 'Looks around and listens' }
	];

	async function load() {
		try {
			const [p, l, t, a] = await Promise.all([api.people(), api.shareLinks(), api.tokens(), api.audit(40)]);
			people = p.items;
			you = p.you;
			links = l.items;
			tokens = t.items;
			log = a.items;
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}
	onMount(() => {
		void load();
		void settingsEditor.load().catch(() => {}); // for the station's web address, which a link should start with
	});

	/** Do something, then show things as they now are (also when it didn't work). */
	async function act(action: () => Promise<unknown>) {
		let problem: string | null = null;
		try {
			await action();
		} catch (e) {
			problem = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		}
		await load();
		error = problem ?? error;
		return problem === null;
	}

	async function addPerson(e: SubmitEvent) {
		e.preventDefault();
		const body = { ...newPerson, name: newPerson.name.trim() || newPerson.display_name.trim().toLowerCase().replace(/\s+/g, '-') };
		if (await act(() => api.addPerson(body))) {
			newPerson = { display_name: '', name: '', role: 'member', password: '' };
			adding = false;
		}
	}

	async function makeLink(e: SubmitEvent) {
		e.preventDefault();
		await act(async () => {
			const made = await api.addShareLink({ label: linkLabel.trim() || 'Shared link', can_listen: linkListen, expires_days: linkDays || undefined });
			// The address people reach the station at, when it has been told; otherwise the one in use now.
			const known = settingsEditor.current?.web_address;
			madeLink = `${known || location.origin}${made.path}`;
			madeHere = !known && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
		});
	}

	async function makeToken(e: SubmitEvent) {
		e.preventDefault();
		await act(async () => {
			madeToken = (await api.addToken({ label: tokenLabel.trim() || 'Program', scope: tokenScope })).token;
			tokenLabel = '';
		});
	}

	/** What was copied last, or couldn't be: said on the button that was pressed, or under it. */
	let copied = $state<{ what: 'link' | 'display' | 'token'; done: boolean } | null>(null);
	async function copy(what: 'link' | 'display' | 'token', text: string) {
		const now = { what, done: await copyText(text) };
		copied = now;
		if (now.done) setTimeout(() => copied?.what === what && copied.done && (copied = null), 2500);
	}
	const isCopied = (what: string) => !!copied?.done && copied.what === what;

	const ACTIONS: Record<string, string> = {
		setup: 'set up the station',
		sign_in: 'signed in',
		password_changed: 'changed a password',
		person_added: 'added someone',
		person_changed: 'changed someone’s account',
		person_removed: 'removed someone',
		share_link_added: 'made a share link',
		share_link_removed: 'turned off a share link',
		token_added: 'made a token',
		token_removed: 'turned off a token',
		settings_changed: 'changed settings'
	};
	const ABOUT: Record<string, string> = { person_added: 'added', person_changed: 'changed the account of', person_removed: 'removed' };

	/** One line of the log, in words: who did what (to whom). */
	function describe(a: AuditEntry): string {
		const name = typeof a.detail.name === 'string' ? a.detail.name : null;
		if (a.action === 'sign_in_failed') return `A wrong password${name ? ` for ${name}` : ''}`;
		const who = a.who ?? (a.detail.via === 'command line' ? 'Someone at the station' : 'The station');
		const what = name && ABOUT[a.action] ? `${ABOUT[a.action]} ${name}` : (ACTIONS[a.action] ?? a.action.replace(/_/g, ' '));
		return `${who} ${what}`;
	}
	const when = (ms: number) => ago(Math.max(0, Math.round((Date.now() - ms) / 1000)));
</script>

<svelte:head><title>People & sharing · Settings · Wrennie</title></svelte:head>

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

<SettingGroup title="People" titleId="people-title" lead="Everyone who can sign in, and what they can do.">
	<ul class="list">
		{#each people as p (p.id)}
			<li class="person" class:off={p.disabled}>
				<span class="avatar" aria-hidden="true">{p.display_name.slice(0, 1).toUpperCase()}</span>
				<span class="who">
					<span class="name">{p.display_name}{p.id === you ? ' (you)' : ''}</span>
					<span class="sub">{p.name}{p.disabled ? ' · turned off' : ''}</span>
				</span>
				{#if p.id === you}
					<span class="role">{ROLES.find((r) => r.value === p.role)?.label}</span>
				{:else}
					<select
						value={p.role}
						aria-label="What {p.display_name} can do"
						onchange={(e) => act(() => api.changePerson(p.id, { role: (e.target as HTMLSelectElement).value as Role }))}
					>
						{#each ROLES as r (r.value)}<option value={r.value}>{r.label}</option>{/each}
					</select>
				{/if}
				<span class="actions">
					{#if p.id !== you && removing === p.id}
						<span class="ask">Remove {p.display_name}?</span>
						<button class="btn btn-quiet sm" type="button" onclick={() => (removing = null)}>Keep</button>
						<button class="btn btn-danger sm" type="button" onclick={() => act(() => api.removePerson(p.id)).then(() => (removing = null))}>
							Remove
						</button>
					{:else if p.id !== you}
						<button class="btn btn-quiet sm" type="button" onclick={() => ((resetFor = resetFor === p.id ? null : p.id), (resetPassword = ''))}>New password</button>
						<button class="btn btn-quiet sm" type="button" onclick={() => act(() => api.changePerson(p.id, { disabled: !p.disabled }))}>
							{p.disabled ? 'Turn on' : 'Turn off'}
						</button>
						<button class="btn btn-danger sm" type="button" onclick={() => (removing = p.id)}>Remove</button>
					{/if}
				</span>
				{#if resetFor === p.id}
					<form class="inline" onsubmit={(e) => (e.preventDefault(), act(() => api.changePerson(p.id, { password: resetPassword })).then((ok) => ok && (resetFor = null)))}>
						<label class="field grow">
							<span class="label">New password for {p.display_name}</span>
							<input type="password" bind:value={resetPassword} autocomplete="new-password" minlength="8" required />
						</label>
						<button class="btn btn-ink" type="submit">Set it</button>
					</form>
				{/if}
			</li>
		{/each}
	</ul>
	{#if adding}
		<form class="block add-form" onsubmit={addPerson}>
			<div class="field-row">
				<label class="field"><span class="label">Their name</span><input bind:value={newPerson.display_name} required maxlength="60" /></label>
				<label class="field">
					<span class="label">Name to sign in with</span>
					<input bind:value={newPerson.name} placeholder={newPerson.display_name.trim().toLowerCase().replace(/\s+/g, '-')} maxlength="60" autocapitalize="none" />
				</label>
			</div>
			<div class="field-row">
				<label class="field">
					<span class="label">What they can do</span>
					<select bind:value={newPerson.role}>{#each ROLES as r (r.value)}<option value={r.value}>{r.label}: {r.text}</option>{/each}</select>
				</label>
				<label class="field">
					<span class="label">A first password</span>
					<input type="password" bind:value={newPerson.password} autocomplete="new-password" minlength="8" required />
					<span class="hint">Tell them this password in person. They can change it later in Your account.</span>
				</label>
			</div>
			<div class="row-actions">
				<button class="btn btn-line" type="button" onclick={() => (adding = false)}>Cancel</button>
				<button class="btn btn-ink" type="submit">Add them</button>
			</div>
		</form>
	{:else}
		<div class="block">
			<button class="btn btn-line" type="button" onclick={() => (adding = true)}><Icon name="plus" size={16} />Add someone</button>
		</div>
	{/if}
</SettingGroup>

<SettingGroup title="Share links" titleId="links-title" lead="Anyone with a link can open your station without an account. They can see your birds, charts, photo and front page note, and play your recordings. They could also work out roughly where your station is. They can’t see your settings or your notes about birds. You can turn a link off at any time.">
	{#if madeLink}
		<div class="block"><div class="made">
			<span class="label">Here’s the link. Copy it now, because it won’t be shown again.</span>
			<code>{madeLink}</code>
			{#if madeHere}
				<span class="hint">
					This link only works on this device. For links that work anywhere, set the station’s web address in
					<a href="/station/settings/station#address-title">Settings → Station</a> first.
				</span>
			{/if}
			<div class="row-actions">
				<button class="btn btn-ink" type="button" onclick={() => copy('link', madeLink!)}>{isCopied('link') ? 'Copied' : 'Copy link'}</button>
				<button class="btn btn-line" type="button" id="display-link" onclick={() => copy('display', `${madeLink}?to=display`)} title="The same link, but it opens as a full-screen display for a TV or a tablet on the wall">
					{isCopied('display') ? 'Copied' : 'Copy it for a wall display'}
				</button>
				<button class="btn btn-line" type="button" onclick={() => ((madeLink = null), (copied = null))}>Done</button>
			</div>
			<span class="hint" role="status">
				{#if copied?.done === false && copied.what === 'link'}It couldn’t be copied. Select the link above and copy it.{:else if copied?.done === false && copied.what === 'display'}It
					couldn’t be copied. Select the link above, copy it, and add ?to=display to the end.{/if}
			</span>
		</div></div>
	{/if}
	<ul class="list">
		{#each links as l (l.id)}
			<li class="item">
				<span class="who">
					<span class="name">{l.label}</span>
					<span class="sub">
						{l.can_listen ? 'Can listen' : 'Can look'} · made {dayMonth(l.created_utc_ms, station.tz)}{l.expires_utc_ms
							? ` · until ${dayMonth(l.expires_utc_ms, station.tz)}`
							: ''}{l.last_used_utc_ms ? ` · last opened ${when(l.last_used_utc_ms)}` : ' · not opened yet'}
					</span>
				</span>
				<button class="btn btn-danger sm" type="button" onclick={() => act(() => api.removeShareLink(l.id))}>Turn off</button>
			</li>
		{:else}
			<li class="none">No share links yet.</li>
		{/each}
	</ul>
	<form class="block add-form" onsubmit={makeLink}>
		<div class="field-row">
			<label class="field"><span class="label">What it’s for</span><input bind:value={linkLabel} maxlength="60" /></label>
			<label class="field">
				<span class="label">How long it works</span>
				<select bind:value={linkDays}>
					<option value="">Until I turn it off</option>
					<option value={1}>A day</option>
					<option value={7}>A week</option>
					<option value={30}>A month</option>
					<option value={365}>A year</option>
				</select>
			</label>
		</div>
		<label class="switch-row">
			<span class="text"><span class="title">Can hear the microphone</span><span class="hint">Lets visitors listen live too.</span></span>
			<input class="switch" type="checkbox" bind:checked={linkListen} />
		</label>
		<div class="row-actions"><button class="btn btn-ink" type="submit"><Icon name="link" size={16} />Make a link</button></div>
	</form>
</SettingGroup>

<SettingGroup title="Tokens for other programs" titleId="tokens-title" lead="For Home Assistant, a script or anything else that reads the station’s API. A token acts as you.">
	{#if madeToken}
		<div class="block"><div class="made">
			<span class="label">Copy the token now: it won’t be shown again.</span>
			<code>{madeToken}</code>
			<div class="row-actions">
				<button class="btn btn-ink" type="button" onclick={() => copy('token', madeToken!)}>{isCopied('token') ? 'Copied' : 'Copy token'}</button>
				<button class="btn btn-line" type="button" onclick={() => ((madeToken = null), (copied = null))}>Done</button>
			</div>
			<span class="hint" role="status">{copied?.done === false && copied.what === 'token' ? 'It couldn’t be copied. Select the token above and copy it.' : ''}</span>
		</div></div>
	{/if}
	<ul class="list">
		{#each tokens as t (t.id)}
			<li class="item">
				<span class="who">
					<span class="name">{t.label}</span>
					<span class="sub">{t.scope === 'write' ? 'Reads and changes' : 'Reads'} · {t.user}{t.last_used_utc_ms ? ` · used ${when(t.last_used_utc_ms)}` : ' · not used yet'}</span>
				</span>
				<button class="btn btn-danger sm" type="button" onclick={() => act(() => api.removeToken(t.id))}>Turn off</button>
			</li>
		{:else}
			<li class="none">No tokens yet.</li>
		{/each}
	</ul>
	<form class="block add-form inline" onsubmit={makeToken}>
		<label class="field grow"><span class="label">What it’s for</span><input bind:value={tokenLabel} placeholder="Home Assistant" maxlength="60" required /></label>
		<label class="field">
			<span class="label">Access</span>
			<select bind:value={tokenScope}><option value="read">Read</option><option value="write">Read and change</option></select>
		</label>
		<button class="btn btn-ink" type="submit"><Icon name="key" size={16} />Make a token</button>
	</form>
</SettingGroup>

<SettingGroup title="Recent activity" titleId="log-title">
	<ul class="log">
		{#each capped(log, LATEST, allLog) as a (a.id)}
			<li>
				<span class="when">{when(a.at_utc_ms)}</span>
				<span>{describe(a)}{a.address ? ` · ${a.address}` : ''}</span>
			</li>
		{:else}
			<li class="none">Nothing yet.</li>
		{/each}
	</ul>
	{#if overLimit(log.length, LATEST)}
		<div class="block"><ShowMore total={log.length} limit={LATEST} bind:open={allLog} what="lines" /></div>
	{/if}
</SettingGroup>

<style>
	.list,
	.log {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* One person: who they are, what they can do, and what can be done about them. */
	.person,
	.item {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 10px 14px;
		padding: 14px 22px;
		border-top: 1px solid var(--line);
	}
	.item {
		grid-template-columns: minmax(0, 1fr) auto;
	}
	.list > :first-child {
		border-top: 0;
	}
	/* Someone turned off is drawn quieter (and says "turned off" under the name). */
	.person.off .avatar {
		background: var(--sunken);
		color: var(--ink-3);
	}
	.person.off .name {
		color: var(--ink-2);
	}
	.avatar {
		display: grid;
		place-items: center;
		width: 40px;
		height: 40px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-weight: 700;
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
	.role {
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-2);
	}
	.person select {
		height: 40px;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font: inherit;
		font-size: 14px;
		font-weight: 600;
	}
	.actions {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
		justify-content: flex-end;
	}
	.ask {
		align-self: center;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--danger);
	}
	.person form {
		grid-column: 1 / -1;
	}
	.add-form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.inline {
		flex-direction: row;
		align-items: flex-end;
		gap: 10px;
		flex-wrap: wrap;
	}
	.grow {
		flex: 1 1 220px;
	}
	.row-actions {
		display: flex;
		justify-content: flex-end;
		gap: 10px;
		flex-wrap: wrap;
	}
	/* A link or a token just made: shown once, so it stands out until it is copied. */
	.made {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 16px;
		border-radius: var(--radius);
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.made code {
		padding: 10px 12px;
		border-radius: 10px;
		background: var(--surface);
		color: var(--ink);
		font-family: var(--code);
		font-size: 12.5px;
		word-break: break-all;
	}
	.made .row-actions {
		justify-content: flex-start;
	}
	.label {
		font-size: 13.5px;
		font-weight: 600;
	}
	.hint {
		font-size: 12.5px;
		color: var(--ink-2);
	}
	.hint a {
		text-decoration: underline;
	}
	.none {
		padding: 14px 22px;
		font-size: 14px;
		color: var(--ink-3);
	}
	.log {
		font-size: 14px;
		color: var(--ink-2);
	}
	.log li {
		display: grid;
		grid-template-columns: 120px minmax(0, 1fr);
		align-items: baseline;
		gap: 12px;
		padding: 10px 22px;
		border-top: 1px solid var(--line);
	}
	.log li:first-child {
		border-top: 0;
	}
	.log li.none {
		display: block;
	}
	.when {
		font-size: 13px;
		color: var(--ink-3);
	}
	@media (max-width: 640px) {
		.person,
		.item,
		.none,
		.log li {
			padding-left: 16px;
			padding-right: 16px;
		}
		.person {
			grid-template-columns: 40px minmax(0, 1fr);
		}
		.person select,
		.role,
		.actions {
			grid-column: 2;
			justify-content: flex-start;
		}
		.person select {
			height: 44px;
		}
		.item {
			grid-template-columns: minmax(0, 1fr);
		}
		.item .btn {
			justify-self: start;
		}
		/* A thumb's worth of button on a phone. */
		.list .btn.sm {
			height: 44px;
		}
		.log li {
			grid-template-columns: minmax(0, 1fr);
			gap: 0;
		}
	}
</style>
