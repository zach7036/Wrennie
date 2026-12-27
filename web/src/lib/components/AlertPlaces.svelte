<script lang="ts">
	/**
	 * Where alerts go: with nothing set up yet, four choices (this computer, a phone, email, something
	 * else), each with its own short steps and a test; after that the places there are, each with a
	 * test, a switch and a way to remove it. One thing at a time is on the card, so it always fits.
	 */
	import { tick, untrack, type Snippet } from 'svelte';
	import Icon, { type IconName } from './Icon.svelte';
	import { api, type AlertChoices, type NotifyKind, type NotifyListing, type NotifyTarget, type NotifyTargetIn, type PhoneCode, type PhoneState } from '$lib/api';
	import { deviceWord, placeName, type Popups } from '$lib/device.svelte';
	import { ago, time } from '$lib/format';
	import { appPassword, GMAIL, isAddress, isGmail } from '$lib/mail';
	import { phonePage } from '$lib/phonelink';
	import { qrCode, qrPath } from '$lib/qr';
	import { station } from '$lib/station.svelte';

	let {
		listing,
		loaded,
		act,
		popups,
		onadded
	}: {
		listing: NotifyListing | null;
		loaded: boolean;
		/** Do something and load the page's lists again. False when it didn't work (the page says why). */
		act: (action: () => Promise<unknown>) => Promise<boolean>;
		/** Whether this browser is one of the places. */
		popups: Popups;
		/** A place that hears about birds was added: the page shows its choices. */
		onadded: (id: number) => void;
	} = $props();

	type Form = Exclude<NotifyKind, 'phone' | 'email'>;
	type View = 'choices' | 'phone' | 'email' | 'more' | Form;

	const uid = $props.id();
	const word = deviceWord();

	const targets = $derived((listing?.items ?? []).filter((t) => t.kind !== 'push' || listing!.devices > 0));
	/** What was chosen to be on the card; with nothing chosen, the places, or the choices when there are none. */
	let chosen = $state<View | null>(null);
	const view = $derived<View | 'places'>(chosen ?? (targets.length ? 'places' : 'choices'));
	let heading = $state<HTMLElement | null>(null);

	async function show(next: View | null) {
		chosen = next;
		problem = null;
		await tick();
		heading?.focus({ preventScroll: true });
		heading?.scrollIntoView({ block: 'nearest' });
	}

	// -- the other kinds of place, for whoever knows what they are ---------------------------------
	const KINDS: { kind: Form; title: string; text: string; icon: IconName }[] = [
		{ kind: 'apprise', title: 'Another app or service', text: 'Telegram, Discord, Slack, Pushover and over 100 others, through Apprise.', icon: 'bell' },
		{ kind: 'mqtt', title: 'Home Assistant', text: 'Adds a “last bird” sensor automatically, using MQTT.', icon: 'home' },
		{ kind: 'birdweather', title: 'BirdWeather', text: 'Share your birds and their recordings on BirdWeather’s map.', icon: 'globe' },
		{ kind: 'webhook', title: 'Webhook', text: 'Sends a signed message to a web address you choose, for automations.', icon: 'link' },
		{ kind: 'monitor', title: 'Uptime monitor', text: 'Lets a monitoring service warn you if the station stops listening.', icon: 'now' }
	];
	const kindOf = (kind: string) => KINDS.find((k) => k.kind === kind);
	const iconOf = (kind: string): IconName => (kind === 'push' ? 'screen' : kind === 'phone' ? 'phone' : kind === 'email' ? 'mail' : (kindOf(kind)?.icon ?? 'bell'));
	const available = (kind: NotifyKind) => listing?.available[kind] ?? false;
	const form = $derived(chosen ? kindOf(chosen) : undefined);
	const MONITOR_MINUTES = [1, 2, 5, 10, 15, 30, 60];

	/** A name no place has yet: "My phone", then "My phone 2". */
	function freeName(name: string): string {
		const taken = new Set(targets.map((t) => t.name));
		let n = 1;
		while (taken.has(n === 1 ? name : `${name} ${n}`)) n++;
		return n === 1 ? name : `${name} ${n}`;
	}
	const nameOf = (t: NotifyTarget) => placeName(t, listing?.devices ?? 0, popups);
	/** Which phones or addresses there are already, for the choice that adds another. */
	function have(kind: 'phone' | 'email'): string | null {
		const those = targets.filter((t) => t.kind === kind);
		if (those.length === 1) return those[0].enabled ? those[0].name : `${those[0].name} (turned off)`;
		return those.length ? `${those.length} ${kind === 'phone' ? 'phones' : 'addresses'}` : null;
	}

	const blank = () => ({ name: '', url: '', urls: '', host: '', port: 1883, username: '', password: '', topic: '', tls: false, discovery: true, token: '', every_minutes: 5 });
	let fields = $state(blank());
	let saving = $state(false);
	let problem = $state<string | null>(null);
	let madeKey = $state<string | null>(null);

	/** Add a place; what went wrong is said on the card, where it can be put right. It starts with what is news and nothing more. */
	async function add(place: Pick<NotifyTargetIn, 'kind' | 'name' | 'config' | 'secret' | 'test'>): Promise<number | null> {
		saving = true;
		problem = null;
		let made: number | null = null;
		await act(async () => {
			try {
				const answer = await api.addNotifyTarget({ level: 'unusual', daily_summary: false, weekly_report: false, quiet_from: null, quiet_to: null, ...place });
				madeKey = answer.signing_key ?? null;
				made = answer.target.id;
			} catch (e) {
				problem = e instanceof Error ? e.message : String(e);
			}
		});
		saving = false;
		if (made !== null && place.kind !== 'birdweather' && place.kind !== 'monitor') onadded(made);
		return made;
	}

	async function addOther(e: SubmitEvent) {
		e.preventDefault();
		if (!form) return;
		const kind = form.kind;
		const f = fields;
		const config: Record<string, unknown> =
			kind === 'mqtt'
				? { host: f.host.trim(), port: Number(f.port) || 1883, username: f.username.trim(), topic: f.topic.trim(), tls: f.tls, discovery: f.discovery }
				: kind === 'monitor'
					? { every_minutes: Number(f.every_minutes) }
					: {};
		const secret: Record<string, string> =
			kind === 'apprise' ? { urls: f.urls.trim() } : kind === 'mqtt' ? { password: f.password } : kind === 'birdweather' ? { token: f.token.trim() } : { url: f.url.trim() };
		if ((await add({ kind, name: f.name.trim() || freeName(form.title), config, secret })) !== null) {
			fields = blank();
			await show(null);
		}
	}

	// -- this computer -------------------------------------------------------------------------------
	const POPUP_HINTS: Partial<Record<typeof popups.mode, string>> = {
		busy: window.isSecureContext ? 'Your browser asks if that’s OK.' : 'Answer in the window that opened.',
		insecure: 'Needs a secure (https) address, or your station’s address at home.',
		unsupported: 'This browser can’t show them. Chrome, Edge, Firefox and Safari can.',
		unavailable: 'Not installed on this station yet.',
		denied: 'This browser blocks them. Allow notifications for this page in its settings, then come back.'
	};
	// On a phone or tablet the page of Wrennie's website is the way that always works; the browser itself is offered where it can.
	const direct = $derived(word === 'computer' || ['off', 'on', 'busy'].includes(popups.mode));

	async function popupsOn() {
		if (await popups.turnOn()) {
			await act(async () => {});
			await show(null);
			const mine = targets.find((t) => t.kind === 'push');
			if (mine) {
				tested = { ...tested, [mine.id]: { ok: true, message: `Alerts will come to this ${word}. Send a test to see one.` } };
				onadded(mine.id);
			}
		}
	}

	// -- a phone -------------------------------------------------------------------------------------
	let phone = $state<PhoneCode | null>(null);
	let phoneIs = $state<PhoneState>({ state: 'waiting', message: null, target_id: null });
	let phoneNote = $state<string | null>(null);
	const phoneUrl = $derived(phone ? phonePage(phone) : null);
	const code = $derived(phoneUrl ? qrCode(phoneUrl) : []);

	async function startPhone() {
		phoneNote = null;
		try {
			const begun = await api.startPhone();
			if (!phonePage(begun)) throw new Error('Open Wrennie on your phone instead, at this same address, and turn alerts on there.');
			phoneIs = { state: 'waiting', message: null, target_id: null };
			phone = begun;
			await show('phone');
		} catch (e) {
			phoneNote = e instanceof Error ? e.message : String(e);
		}
	}
	// The phone gives the station its answer by itself (the /phone page): this one looks how that goes,
	// also while something else is on the card.
	$effect(() => {
		if (!phone) return;
		const { code } = phone;
		let timer: ReturnType<typeof setTimeout> | undefined;
		let over = false;
		const look = async () => {
			clearTimeout(timer);
			const now = await api.phoneState(code).catch(() => null);
			if (over) return;
			if (now) phoneIs = now;
			if (now?.state === 'done') return void untrack(() => connected(now.target_id!));
			if (now?.state !== 'gone') timer = setTimeout(look, view === 'phone' ? 2000 : 5000);
		};
		const back = () => document.visibilityState === 'visible' && void look();
		document.addEventListener('visibilitychange', back);
		void look();
		return () => {
			over = true;
			clearTimeout(timer);
			document.removeEventListener('visibilitychange', back);
		};
	});
	async function connected(id: number) {
		await act(async () => {});
		onadded(id);
		if (view === 'phone') return void (await show('phone')); // (it says so in the steps' place, until it is put away)
		tested = { ...tested, [id]: { ok: true, message: 'Connected. A test alert should show on your phone within a few seconds.' } };
	}
	const joined = $derived(phoneIs.state === 'done' ? (targets.find((t) => t.id === phoneIs.target_id) ?? null) : null);

	// -- email -----------------------------------------------------------------------------------------
	const noMail = () => ({ from: '', to: '', elsewhere: false, password: '' });
	let mail = $state(noMail());
	const mailReady = $derived(isGmail(mail.from) && (!mail.elsewhere || isAddress(mail.to)) && !!mail.password.trim());

	async function addMail(e: SubmitEvent) {
		e.preventDefault();
		if (!mailReady) return;
		const address = mail.from.trim();
		const to = mail.elsewhere ? mail.to.trim() : address;
		const config = { address, to, host: GMAIL.host, port: GMAIL.port };
		const id = await add({ kind: 'email', name: freeName(to), config, secret: { password: appPassword(mail.password) }, test: true });
		if (id === null) return;
		mail = noMail();
		tested = { ...tested, [id]: { ok: true, message: 'Sent. If it isn’t in your inbox, look in Spam and mark it “Not spam”.' } };
		await show(null);
	}

	// -- the places there are ----------------------------------------------------------------------
	let testing = $state<number | null>(null);
	let tested = $state<Record<number, { ok: boolean; message: string }>>({});
	let removing = $state<number | null>(null);

	async function test(t: NotifyTarget) {
		testing = t.id;
		await act(async () => {
			const answer = await api.testNotifyTarget(t.id).catch((e) => ({ ok: false, message: e instanceof Error ? e.message : String(e) }));
			tested = { ...tested, [t.id]: answer };
		});
		testing = null;
	}

	/** Taking a browser off takes off only this one, unless it isn't among them. */
	const alone = (t: NotifyTarget) => t.kind === 'push' && popups.mode === 'on';
	async function remove(t: NotifyTarget) {
		if (alone(t)) {
			await popups.turnOff();
			await act(async () => {});
		} else await act(() => api.removeNotifyTarget(t.id));
		removing = null;
	}

	function stateLine(t: NotifyTarget): { tone: 'ok' | 'warn' | 'quiet'; text: string } {
		const now = Date.now();
		if (!t.enabled) return { tone: 'quiet', text: 'Turned off' };
		if (t.set_up === false) return { tone: 'warn', text: 'The station doesn’t have the password or address for this. Remove it, then add it again.' };
		if (tested[t.id]?.ok === false) return { tone: 'warn', text: 'The test didn’t go' }; // (why is said right below)
		if (t.paused_until_utc_ms && t.paused_until_utc_ms > now && t.paused_until_utc_ms - now <= 5 * 60_000)
			return { tone: 'warn', text: `Trying again at ${time(t.paused_until_utc_ms, station.tz)}: ${t.last_error ?? ''}` };
		if (t.paused_until_utc_ms && t.paused_until_utc_ms > now)
			return { tone: 'warn', text: `Paused until ${time(t.paused_until_utc_ms, station.tz)} after failing: ${t.last_error ?? ''}` };
		if (t.failures > 0) return { tone: 'warn', text: `The last try failed: ${t.last_error ?? ''}` };
		if (t.kind === 'push' && t.last_error) return { tone: 'quiet', text: t.last_error };
		if (t.last_sent_utc_ms) return { tone: 'ok', text: `Last sent ${ago(Math.max(0, Math.round((now - t.last_sent_utc_ms) / 1000)))}` };
		return { tone: 'quiet', text: 'Nothing sent yet' };
	}
	const TITLES: Partial<Record<View | 'places', string>> = {
		places: 'Where alerts go',
		phone: 'Alerts on your phone',
		email: 'Alerts by email',
		more: 'Something else'
	};
	const title = $derived(view === 'phone' && joined ? 'Your phone is connected' : TITLES[view] ?? form?.title ?? (targets.length ? 'Add another' : 'Where should alerts go?'));
</script>

{#snippet tile(icon: IconName, name: string, hint: string, button: string, press: () => void, how: { quiet?: boolean; off?: boolean; done?: boolean; have?: string | null; note?: string | null } = {})}
	<div class="tile">
		<span class="icon-tile"><Icon name={icon} size={23} /></span>
		<div class="tile-text">
			<h3>{name}</h3>
			<p class="hint">{hint}</p>
			{#if how.done}
				<span class="is-on"><Icon name="check" size={16} weight={2.2} />On in this browser</span>
			{:else}
				{#if how.have}<span class="is-on have"><Icon name="check" size={16} weight={2.2} /><span>{how.have}</span></span>{/if}
				<button class="btn {how.quiet ? 'btn-line' : 'btn-ink'}" type="button" onclick={press} disabled={how.off} aria-label="{button}: {name}">{button}</button>
			{/if}
			{#if how.note}<p class="hint note" role="status">{how.note}</p>{/if}
		</div>
	</div>
{/snippet}

{#snippet step(n: number, name: string, body: Snippet, aside?: Snippet)}
	<li class="step">
		<span class="n" aria-hidden="true">{n}</span>
		<div class="step-body">
			<div class="step-top"><h3>{name}</h3>{@render aside?.()}</div>
			{@render body()}
		</div>
	</li>
{/snippet}

<section class="card places" aria-labelledby="where-title">
	<header>
		{#if chosen}
			<button class="back" type="button" onclick={() => show(form ? 'more' : chosen === 'choices' ? null : 'choices')}>
				<Icon name="chevLeft" size={15} weight={2.2} />{form ? 'Something else' : chosen === 'choices' ? 'Where alerts go' : 'All choices'}
			</button>
		{/if}
		<h2 id="where-title" tabindex="-1" bind:this={heading}>{title}</h2>
		{#if view === 'choices' && !targets.length}<p>Pick one or more. You can change this any time.</p>{/if}
	</header>

	{#if madeKey}
		<div class="part">
			<div class="made">
				<span class="made-title">This is the webhook’s signing key. Copy it now, because it won’t be shown again.</span>
				<code>{madeKey}</code>
				<span class="hint">Each message has a header called X-Wrennie-Signature: sha256 of “timestamp.body” made with this key. Use it to check that a message really came from your station.</span>
				<div class="row-actions"><button class="btn btn-line sm" type="button" onclick={() => (madeKey = null)}>Done</button></div>
			</div>
		</div>
	{/if}

	{#if !loaded}
		<div class="part"><div class="skeleton" style="height: 220px" aria-hidden="true"></div></div>
	{:else if view === 'choices'}
		<div class="tiles">
			{#if direct}
				{@render tile(
					word === 'computer' ? 'screen' : 'phone',
					`This ${word}`,
					POPUP_HINTS[popups.mode] ?? (word === 'computer' ? 'A pop-up on this screen while this browser is running. To use another browser, open Wrennie in it.' : 'A notification from Wrennie itself.'),
					popups.mode === 'busy' ? 'Waiting…' : 'Turn on',
					popupsOn,
					{ off: popups.mode !== 'off', done: popups.mode === 'on', note: popups.note }
				)}
			{/if}
			{@render tile('phone', word === 'computer' ? 'My phone' : direct ? 'Another phone' : have('phone') ? 'Phones' : `This ${word}`, available('phone') ? 'iPhone or Android. No app to install.' : 'Not installed on this station yet.', have('phone') ? 'Add another' : 'Set up', startPhone, { off: !available('phone'), have: have('phone'), note: phoneNote })}
			{@render tile('mail', 'Email', 'You need a Gmail account for this.', have('email') ? 'Add another' : 'Set up', () => show('email'), { have: have('email') })}
			{@render tile('more', 'Something else', 'Telegram, Discord, Home Assistant and over 100 others.', 'See the list', () => show('more'), { quiet: true })}
		</div>
	{:else if view === 'phone' && joined}
		{@const it = joined}
		<div class="part joined">
			<span class="tick"><Icon name="check" size={30} weight={2.4} /></span>
			<div>
				<p class="lead">Alerts now come to <b>{it.name}</b>.</p>
				<p>Your station just sent it a test, which should show on your phone within a few seconds.</p>
			</div>
		</div>
		{#if tested[it.id]}<p class="probe inset" class:ok={tested[it.id].ok} role="status">{tested[it.id].message}</p>{/if}
		<div class="foot end">
			<button class="btn btn-line" type="button" onclick={() => test(it)} disabled={testing === it.id}>{testing === it.id ? 'Sending…' : 'Send another test'}</button>
			<button class="btn btn-ink" type="button" onclick={() => show(null)}>Done</button>
		</div>
	{:else if view === 'phone' && phoneUrl}
		<ol class="steps">
			{#snippet scan()}
				{#if word === 'computer'}
					<div class="scan">
						<svg viewBox="-3 -3 {code.length + 6} {code.length + 6}" role="img" aria-label="The code to point your phone’s camera at" shape-rendering="crispEdges"><path d={qrPath(code)} /></svg>
						<div>
							<p>A page opens on your phone. Follow the steps there. It takes about a minute, and there’s no app to install.</p>
							<p class="hint">Your phone has to be on your home Wi-Fi for this. Afterward, alerts reach you anywhere.</p>
							<p class="hint">On an iPhone, you add an icon to your Home Screen. Then you open that icon to turn alerts on.</p>
						</div>
					</div>
				{:else}
					<div class="beside">
						<p>They open in a new tab, and take about a minute. There’s no app to install.</p>
						<a class="btn btn-ink" href={phoneUrl} target="_blank" rel="noopener">Open the steps <Icon name="external" size={16} /></a>
					</div>
				{/if}
			{/snippet}
			{@render step(1, word === 'computer' ? 'Point your phone’s camera at this code' : 'Follow the steps on Wrennie’s website', scan)}
			{#snippet wait()}
				<div class="beside">
					<p role="status">
						{#if phoneIs.state === 'gone'}<span class="wrong">This code can’t be used any more.</span>
						{:else if phoneIs.state === 'failed'}<span class="wrong">{phoneIs.message}</span> You can try again on your phone.
						{:else if phoneIs.state === 'done'}Your phone is connected.
						{:else if phoneIs.state !== 'waiting'}Your phone answered. Sending it a test…
						{:else if word === 'computer'}It shows when your phone is connected.
						{:else}This page shows when your {word} is connected.{/if}
					</p>
					{#if phoneIs.state === 'gone'}<button class="btn btn-ink" type="button" onclick={startPhone}>Get a new one</button>{/if}
				</div>
			{/snippet}
			{@render step(2, word === 'computer' ? 'Keep this page open' : 'Then come back here', wait)}
		</ol>
		<p class="foot hint">Alerts travel from your station to your phone through Apple’s or Google’s own notification service. They’re encrypted, so only your phone can read them.</p>
	{:else if view === 'email'}
		<form onsubmit={addMail}>
			<ol class="steps">
				{#snippet address()}
					<input type="email" aria-label="Your Gmail address" autocomplete="email" spellcheck="false" placeholder="yourname@gmail.com" bind:value={mail.from} required />
					{#if mail.elsewhere}
						<input type="email" aria-label="Send the alerts to" autocomplete="off" spellcheck="false" placeholder="Send the alerts to this address" bind:value={mail.to} required />
					{/if}
					{#if isAddress(mail.from) && !isGmail(mail.from)}
						<p class="wrong" role="status">Alerts can only be sent from a Gmail address.{mail.elsewhere ? '' : ' They can go to any address: press “Send to a different address”.'}</p>
					{:else}
						<p class="hint">You need a Gmail account for this. The alerts are sent from it.</p>
					{/if}
				{/snippet}
				{#snippet other()}
					{#if !mail.elsewhere}
						<button class="text" type="button" onclick={() => (mail.elsewhere = true)}>Send to a different address</button>
					{/if}
				{/snippet}
				{@render step(1, 'Your Gmail address', address, other)}
				{#snippet get()}
					<div class="beside">
						<p>Gmail won’t let apps use your normal password. Sign in, type the name “Wrennie” and press Create. Google only offers this once 2-Step Verification is on.</p>
						<a class="btn btn-line" href={GMAIL.link} target="_blank" rel="noopener noreferrer">Open Google <Icon name="external" size={16} /></a>
					</div>
				{/snippet}
				{@render step(2, 'Get an app password from Google', get)}
				{#snippet paste()}
					<input
						type="text"
						class="password"
						aria-label="The app password"
						autocomplete="off"
						autocapitalize="off"
						spellcheck="false"
						placeholder="abcd efgh ijkl mnop"
						bind:value={mail.password}
						required
					/>
					<p class="hint">It’s kept on your station and never shown again.</p>
				{/snippet}
				{@render step(3, 'Paste the 16 letters here', paste)}
			</ol>
			<div class="foot end">
				{#if problem}<p class="wrong" role="alert">{problem}</p>{/if}
				<button class="btn btn-line" type="button" onclick={() => ((mail = noMail()), show(null))}>Cancel</button>
				<button class="btn btn-ink" type="submit" disabled={saving || !mailReady}>{saving ? 'Sending…' : 'Save and send a test'}</button>
			</div>
		</form>
	{:else if view === 'more'}
		<ul class="rows">
			{#each KINDS as k (k.kind)}
				{@const ready = available(k.kind) && (k.kind !== 'birdweather' || !!listing?.location_set)}
				<li>
					<button class="kind" type="button" onclick={() => show(k.kind)} disabled={!ready}>
						<span class="icon-tile"><Icon name={k.icon} size={20} /></span>
						<span class="kind-text">
							<span class="name">{k.title}</span>
							<span class="hint">
								{#if !available(k.kind)}Not installed on this station yet{:else if !ready}Set the station’s location first (Settings → Station){:else}{k.text}{/if}
							</span>
						</span>
						<span class="set-up">Set up</span>
					</button>
				</li>
			{/each}
		</ul>
	{:else if form}
		<form class="part add-form" onsubmit={addOther}>
			<div class:field-row={form.kind === 'mqtt'}>
				<label class="field"><span class="label">Name</span><input bind:value={fields.name} placeholder={form.title} maxlength="60" /></label>
				{#if form.kind === 'mqtt'}
					<label class="field"><span class="label">Topic <span class="optional">optional</span></span><input bind:value={fields.topic} placeholder="wrennie/{(station.info?.name ?? 'station').toLowerCase().replace(/[^a-z0-9]+/g, '_')}" spellcheck="false" /></label>
				{/if}
			</div>
			{#if form.kind === 'apprise'}
				<label class="field">
					<span class="label">Apprise addresses</span>
					<textarea class="code" bind:value={fields.urls} rows="3" spellcheck="false" placeholder="tgram://token/chat&#10;pover://user@token" required></textarea>
					<span class="hint">One or more, in <a href="https://github.com/caronc/apprise/wiki" target="_blank" rel="noopener noreferrer">Apprise’s format</a>. They’re kept on the station and never shown again.</span>
				</label>
			{:else if form.kind === 'webhook'}
				<label class="field">
					<span class="label">Address</span>
					<input bind:value={fields.url} type="url" spellcheck="false" placeholder="https://homeassistant.local:8123/api/webhook/…" required />
					<span class="hint">It’s kept on the station and never shown again, because a webhook’s address often works like a password.</span>
				</label>
			{:else if form.kind === 'mqtt'}
				<div class="field-row">
					<label class="field"><span class="label">Broker</span><input bind:value={fields.host} placeholder="homeassistant.local" spellcheck="false" required /></label>
					<label class="field"><span class="label">Port</span><input bind:value={fields.port} type="number" min="1" max="65535" /></label>
				</div>
				<div class="field-row">
					<label class="field"><span class="label">User name</span><input bind:value={fields.username} autocomplete="off" spellcheck="false" /></label>
					<label class="field"><span class="label">Password</span><input bind:value={fields.password} type="password" autocomplete="new-password" /></label>
				</div>
				<div class="checks">
					<label class="check"><input type="checkbox" bind:checked={fields.discovery} />Show a “last bird” sensor in Home Assistant</label>
					<label class="check"><input type="checkbox" bind:checked={fields.tls} />Use TLS</label>
				</div>
			{:else if form.kind === 'monitor'}
				<label class="field">
					<span class="label">The monitor’s address</span>
					<input bind:value={fields.url} type="url" spellcheck="false" placeholder="https://uptime.example/api/push/…" required />
					<span class="hint">
						The “push” or “heartbeat” address from your monitoring service, such as Uptime Kuma or healthchecks.io. The station contacts
						it while it’s listening and stops when it isn’t. The address is kept on the station and never shown again.
					</span>
				</label>
				<label class="field">
					<span class="label">Contact it every</span>
					<select bind:value={fields.every_minutes}>
						{#each MONITOR_MINUTES as m (m)}<option value={m}>{m === 1 ? 'minute' : `${m} minutes`}{m === 5 ? ' (usual)' : ''}</option>{/each}
					</select>
				</label>
			{:else}
				<label class="field">
					<span class="label">Station token</span>
					<input bind:value={fields.token} spellcheck="false" autocomplete="off" required />
					<span class="hint">You’ll find this on your station’s page at app.birdweather.com. Every counted bird with a recording is shared, along with the station’s location to within about a kilometer.</span>
				</label>
			{/if}
			{#if form.kind !== 'birdweather' && form.kind !== 'monitor'}
				<p class="hint">It starts with news only. Once it’s added, you can choose which alerts it gets further down this page.</p>
			{/if}
			{#if problem}<p class="wrong" role="alert">{problem}</p>{/if}
			<div class="row-actions">
				<button class="btn btn-line" type="button" onclick={() => ((fields = blank()), show('more'))}>Cancel</button>
				<button class="btn btn-ink" type="submit" disabled={saving}>{saving ? 'Adding…' : 'Add'}</button>
			</div>
		</form>
	{:else}
		<ul class="rows">
			{#each targets as t (t.id)}
				{@const s = stateLine(t)}
				{@const name = nameOf(t)}
				<li class="target" class:off={!t.enabled}>
					<div class="target-line">
						<span class="icon-tile"><Icon name={iconOf(t.kind)} size={21} /></span>
						<span class="who">
							<span class="name">{name}</span>
							<span class="sub">{kindOf(t.kind) ? `${kindOf(t.kind)!.title} · ` : ''}<span class="state {s.tone}">{s.text}</span></span>
						</span>
						<span class="actions">
							{#if removing === t.id}
								<span class="ask">Remove {alone(t) ? `this ${word}` : name}?</span>
								<button class="btn btn-line sm" type="button" onclick={() => (removing = null)}>Keep</button>
								<button class="btn btn-danger sm" type="button" onclick={() => remove(t)}>Remove</button>
							{:else}
								<button class="btn btn-line sm" type="button" onclick={() => test(t)} disabled={testing === t.id || !t.enabled || t.set_up === false}>{testing === t.id ? 'Sending…' : 'Send a test'}</button>
								<button class="btn btn-quiet sm" type="button" onclick={() => (removing = t.id)}>Remove</button>
								<label class="press">
									<input
										class="switch"
										type="checkbox"
										aria-label="Send to {name}"
										checked={t.enabled}
										onchange={(e) => {
											const box = e.currentTarget;
											void act(() => api.changeNotifyTarget(t.id, { enabled: box.checked })).then((ok) => !ok && (box.checked = !box.checked));
										}}
									/>
								</label>
							{/if}
						</span>
					</div>
					{#if tested[t.id]}<p class="probe" class:ok={tested[t.id].ok} role="status">{tested[t.id].message}</p>{/if}
					{#if t.kind === 'monitor'}
						{@const every = (t.config as AlertChoices).every_minutes ?? listing?.defaults.every_minutes ?? 5}
						<div class="every">
							<label for="{uid}-every-{t.id}">Contact the monitor every</label>
							<select
								id="{uid}-every-{t.id}"
								value={every}
								onchange={(e) => {
									const list = e.currentTarget;
									void act(() => api.changeNotifyTarget(t.id, { config: { every_minutes: Number(list.value) } })).then((ok) => !ok && (list.value = String(every)));
								}}
							>
								{#each MONITOR_MINUTES as m (m)}<option value={m}>{m === 1 ? 'minute' : `${m} minutes`}</option>{/each}
							</select>
							<span class="hint">The station stops contacting the monitor when it isn’t listening or gets no sound. Set the monitor to expect a signal slightly less often than this, so it doesn’t warn you by mistake.</span>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
		<button class="another" type="button" onclick={() => show('choices')}><Icon name="plus" size={18} weight={2} />Add another</button>
	{/if}
</section>

<style>
	.places {
		min-width: 0;
		overflow: hidden;
	}
	header {
		padding: 18px 24px 8px;
	}
	h2 {
		font-size: 20px;
		font-weight: 650;
		line-height: 1.25;
		letter-spacing: -0.015em;
		outline: none;
	}
	header p {
		margin-top: 5px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.back {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		min-height: 28px;
		margin: -4px 0 4px -4px;
		padding: 0 8px 0 2px;
		border: 0;
		border-radius: 8px;
		background: transparent;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
	}
	.back:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	h3 {
		font-size: 15.5px;
		font-weight: 650;
		line-height: 1.4;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.wrong {
		font-size: 14px;
		line-height: 1.45;
		color: var(--danger);
	}

	/* The four choices. */
	.tiles {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 12px;
		padding: 8px 24px 24px;
	}
	.tile {
		display: grid;
		grid-template-columns: 48px minmax(0, 1fr);
		gap: 14px;
		align-items: start;
		padding: 18px;
		border: 1px solid var(--line-2);
		border-radius: 18px;
	}
	.tile .icon-tile {
		width: 48px;
		height: 48px;
		border-radius: 14px;
	}
	.tile-text {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		height: 100%;
	}
	.tile h3 {
		font-size: 16.5px;
		line-height: 1.3;
	}
	.tile .hint {
		margin: 3px 0 12px;
		font-size: 13.5px;
	}
	.tile .note {
		margin: 10px 0 0;
		color: var(--ink-2);
	}
	.tile .btn,
	.is-on {
		margin-top: auto;
	}
	.is-on {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		height: 44px;
		color: var(--moss-ink);
		font-size: 14.5px;
		font-weight: 650;
	}

	.is-on.have {
		height: auto;
		max-width: 100%;
		margin: auto 0 10px;
	}
	.is-on.have span {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.is-on.have + .btn {
		margin-top: 0;
	}

	/* A phone that has just been connected. */
	.joined {
		display: flex;
		align-items: center;
		gap: 20px;
		padding-top: 24px;
		padding-bottom: 24px;
	}
	.tick {
		display: grid;
		flex: none;
		place-items: center;
		width: 64px;
		height: 64px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.joined p {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.joined .lead {
		font-size: 18px;
		color: var(--ink);
	}
	.probe.inset {
		margin: 0 24px 18px;
	}

	/* Steps, one after another. */
	.steps {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.step {
		display: grid;
		grid-template-columns: 30px minmax(0, 1fr);
		gap: 18px;
		padding: 13px 24px;
		border-top: 1px solid var(--line);
	}
	.n {
		display: grid;
		place-items: center;
		width: 30px;
		height: 30px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
		font-weight: 700;
	}
	.step-body {
		display: flex;
		flex-direction: column;
		gap: 9px;
		min-width: 0;
	}
	.step-top {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 0 16px;
		padding-top: 4px;
	}
	.step p {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.step p.hint {
		font-size: 13px;
		color: var(--ink-3);
	}
	.step p.wrong,
	.step .wrong {
		color: var(--danger);
	}
	.step .btn {
		align-self: flex-start;
	}
	.step input {
		width: 100%;
		height: 46px;
		padding: 0 15px;
		border: 1px solid var(--line-2);
		border-radius: 13px;
		background: var(--surface);
		color: var(--ink);
		font-size: 15px;
	}
	.step input.password {
		font-family: var(--code);
		letter-spacing: 0.02em;
	}
	.beside {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px 22px;
		margin-top: -7px;
	}
	.beside .btn {
		flex: none;
		align-self: center;
	}
	.pair {
		display: inline-flex;
		flex: none;
		gap: 8px;
	}
	.scan {
		display: flex;
		align-items: center;
		gap: 22px;
	}
	/* (A code is read by a camera: dark on white in both themes.) */
	.scan svg {
		flex: none;
		width: 196px;
		height: 196px;
		border: 1px solid var(--line);
		border-radius: 14px;
		background: #fff;
		fill: #14211a;
	}
	.scan div {
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
	}
	.text {
		min-height: 24px;
		padding: 0;
		border: 0;
		background: transparent;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.foot {
		padding: 12px 24px 16px;
		border-top: 1px solid var(--line);
	}
	.foot.end {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: 10px;
		padding-bottom: 14px;
	}
	.foot .wrong {
		flex: 1;
	}

	/* The places there are, and the other kinds there can be. */
	.rows {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.rows > li {
		border-top: 1px solid var(--line);
	}
	.target {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 14px 24px;
	}
	.target-line {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px 16px;
	}
	.target.off .icon-tile,
	.target.off .who {
		opacity: 0.6;
	}
	.who,
	.kind-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		font-size: 15.5px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
		color: var(--ink);
		overflow-wrap: anywhere;
	}
	.sub {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
		overflow-wrap: anywhere;
	}
	.state.ok {
		color: var(--moss-ink);
	}
	.state.warn {
		color: var(--ember);
	}
	.actions {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 8px;
	}
	.ask {
		font-size: 13.5px;
		font-weight: 600;
		color: var(--danger);
	}
	.press {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		cursor: pointer;
	}
	.probe {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.probe.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.every {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
		padding-left: 56px;
	}
	.every label {
		font-size: 14px;
		font-weight: 600;
	}
	.every select {
		height: 40px;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font-size: 14px;
		font-weight: 600;
	}
	.another {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		min-height: 54px;
		padding: 0 24px;
		border: 0;
		border-top: 1px solid var(--line);
		background: transparent;
		color: var(--moss-ink);
		font-size: 14.5px;
		font-weight: 650;
	}
	.another:hover,
	.kind:hover:not(:disabled) {
		background: var(--sunken);
	}
	.another:focus-visible,
	.kind:focus-visible {
		outline-offset: -2px;
	}
	.kind {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto;
		align-items: center;
		gap: 16px;
		width: 100%;
		padding: 13px 24px;
		border: 0;
		background: transparent;
		color: var(--ink);
		text-align: left;
	}
	.set-up {
		display: inline-flex;
		align-items: center;
		height: 36px;
		padding: 0 15px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		font-size: 13.5px;
		font-weight: 650;
		white-space: nowrap;
	}

	.part {
		padding: 14px 24px 18px;
		border-top: 1px solid var(--line);
	}
	.add-form {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.add-form textarea {
		font-size: 13px;
		resize: vertical;
	}
	.optional {
		font-weight: 400;
		color: var(--ink-3);
	}
	.check {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 28px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.checks {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 28px;
	}
	.check input {
		width: 18px;
		height: 18px;
		margin: 0;
		accent-color: var(--moss);
	}
	.row-actions {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
	}
	.made {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px;
		border-radius: 14px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.made-title {
		font-size: 14px;
		font-weight: 600;
	}
	.made .hint {
		color: var(--ink-2);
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

	@media (max-width: 600px) {
		header {
			padding: 16px 16px 8px;
		}
		.back,
		.text {
			min-height: 44px;
		}
		.back {
			margin: -10px 0 0 -4px;
		}
		.tiles {
			grid-template-columns: minmax(0, 1fr);
			padding: 6px 16px 18px;
		}
		.tile {
			padding: 15px;
		}
		.step {
			grid-template-columns: 30px minmax(0, 1fr);
			gap: 12px;
			padding: 13px 16px;
		}
		.beside,
		.scan {
			flex-direction: column;
			align-items: flex-start;
		}
		.beside .btn {
			align-self: flex-start;
		}
		.foot,
		.part {
			padding-left: 16px;
			padding-right: 16px;
		}
		.foot.end {
			flex-wrap: wrap;
		}
		.foot .wrong {
			flex: 1 1 100%;
		}
		.target {
			padding: 14px 16px;
		}
		.target-line {
			grid-template-columns: 40px minmax(0, 1fr);
		}
		.actions {
			grid-column: 1 / -1;
			justify-content: flex-start;
		}
		.actions .btn.sm,
		.every select {
			height: 44px;
		}
		.every {
			padding-left: 0;
		}
		.another {
			padding: 0 16px;
		}
		.kind {
			grid-template-columns: 40px minmax(0, 1fr);
			padding: 12px 16px;
		}
		.set-up {
			grid-column: 2;
			justify-self: start;
		}
	}
</style>
