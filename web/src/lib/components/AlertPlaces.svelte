<script lang="ts">
	/**
	 * Where alerts go: with nothing set up yet, four choices (this computer, a phone, email, something
	 * else), each with its own short steps and a test; after that the places there are, each with a
	 * test, a switch and a way to remove it. One thing at a time is on the card, so it always fits.
	 */
	import { tick, type Snippet } from 'svelte';
	import Icon, { type IconName } from './Icon.svelte';
	import { api, type AlertChoices, type NotifyKind, type NotifyListing, type NotifyTarget, type NotifyTargetIn } from '$lib/api';
	import { deviceWord, placeName, SITE, type Popups } from '$lib/device.svelte';
	import { ago, time } from '$lib/format';
	import { appPassword, isAddress, mailService, onlyReceives } from '$lib/mail';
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
		if (next !== 'phone') phone = null;
		await tick();
		heading?.focus({ preventScroll: true });
		heading?.scrollIntoView({ block: 'nearest' });
	}

	// -- the other kinds of place, for whoever knows what they are ---------------------------------
	const KINDS: { kind: Form; title: string; text: string; icon: IconName }[] = [
		{ kind: 'apprise', title: 'Another app or service', text: 'Telegram, Discord, Slack, Pushover and over 100 others, with an Apprise address.', icon: 'bell' },
		{ kind: 'mqtt', title: 'Home Assistant', text: 'A “last bird” sensor that sets itself up, over MQTT.', icon: 'home' },
		{ kind: 'birdweather', title: 'BirdWeather', text: 'Share your birds and their recordings on BirdWeather’s map.', icon: 'globe' },
		{ kind: 'webhook', title: 'Webhook', text: 'A signed message to a web address of your own, for automations.', icon: 'link' },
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
		busy: 'Answer in the window that opened.',
		insecure: 'Needs a secure (https) address, or your station’s address at home.',
		unsupported: 'This browser can’t show them. Chrome, Edge, Firefox and Safari can.',
		unavailable: 'Not installed on this station yet.',
		denied: 'This browser blocks them. Allow notifications for this page in its settings, then come back.'
	};
	// On a phone or tablet the ntfy app is the way that always works; pop-ups are offered where the browser can do them.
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

	// -- a phone, through ntfy -------------------------------------------------------------------------
	// The channel's name is all anyone needs to read it, so it is long and random (16 letters of 32: 80 bits).
	const LETTERS = 'abcdefghijkmnpqrstuvwxyz23456789';
	let phone = $state<{ topic: string; id: number | null; sent: boolean } | null>(null);
	const phonePage = $derived(phone ? `${SITE}phone.html#${phone.topic}` : '');
	const code = $derived(phonePage ? qrCode(phonePage) : []);

	function startPhone() {
		const topic = `wrennie-${Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => LETTERS[b & 31]).join('')}`;
		phone = { topic, id: null, sent: false };
		void show('phone');
	}
	async function testPhone() {
		if (!phone) return;
		if (phone.id === null) {
			const id = await add({ kind: 'phone', name: freeName('My phone'), config: {}, secret: { topic: phone.topic }, test: true });
			if (id !== null && phone) phone = { ...phone, id, sent: true };
			return;
		}
		saving = true;
		const answer = await api.testNotifyTarget(phone.id).catch((e) => ({ ok: false, message: e instanceof Error ? e.message : String(e) }));
		saving = false;
		problem = answer.ok ? null : answer.message;
	}

	// -- email -----------------------------------------------------------------------------------------
	const noMail = () => ({ to: '', from: '', elsewhere: false, password: '', host: '', port: 465, username: '', settled: '' });
	let mail = $state(noMail());
	const receivesOnly = $derived(onlyReceives(mail.to));
	const fromElsewhere = $derived(receivesOnly || mail.elsewhere);
	const sender = $derived((fromElsewhere ? mail.from : mail.to).trim());
	const service = $derived(mailService(sender));
	// A service Wrennie doesn't know is asked about only once the address is finished: "ann@gmail.co" is on its way to being Gmail.
	const unknown = $derived(!service && !onlyReceives(sender) && isAddress(sender) && mail.settled === sender);
	const mailReady = $derived(isAddress(mail.to) && isAddress(sender) && !!mail.password && (!!service || (unknown && !!mail.host.trim())));

	async function addMail(e: SubmitEvent) {
		e.preventDefault();
		if (!mailReady) return;
		const to = mail.to.trim();
		const config: Record<string, unknown> = { address: sender, to, host: service?.host ?? mail.host.trim(), port: service?.port ?? (Number(mail.port) || 465) };
		if (!service && mail.username.trim()) config.username = mail.username.trim();
		const id = await add({ kind: 'email', name: freeName(to), config, secret: { password: appPassword(mail.password, service) }, test: true });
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
	const title = $derived(TITLES[view] ?? form?.title ?? (targets.length ? 'Add another' : 'Where should alerts go?'));
</script>

{#snippet tile(icon: IconName, name: string, hint: string, button: string, press: () => void, how: { quiet?: boolean; off?: boolean; done?: boolean; note?: string | null } = {})}
	<div class="tile">
		<span class="icon-tile"><Icon name={icon} size={23} /></span>
		<div class="tile-text">
			<h3>{name}</h3>
			<p class="hint">{hint}</p>
			{#if how.done}
				<span class="is-on"><Icon name="check" size={16} weight={2.2} />On</span>
			{:else}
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
				<span class="made-title">The webhook’s signing key: copy it now, it won’t be shown again.</span>
				<code>{madeKey}</code>
				<span class="hint">Each message carries X-Wrennie-Signature: sha256 of “timestamp.body” with this key, so your end can check it came from here.</span>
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
					POPUP_HINTS[popups.mode] ?? (word === 'computer' ? 'A pop-up on this screen while your browser is running.' : 'A notification from Wrennie itself.'),
					popups.mode === 'busy' ? 'Waiting…' : 'Turn on',
					popupsOn,
					{ off: popups.mode !== 'off', done: popups.mode === 'on', note: popups.note }
				)}
			{/if}
			{@render tile('phone', word === 'computer' ? 'My phone' : direct ? 'Another phone' : `This ${word}`, 'With ntfy, a free app. No account needed.', 'Set up', startPhone)}
			{@render tile('mail', 'Email', 'Sent to you from your own email account.', 'Set up', () => show('email'))}
			{@render tile('more', 'Something else', 'Telegram, Discord, Home Assistant and over 100 others.', 'See the list', () => show('more'), { quiet: true })}
		</div>
	{:else if view === 'phone' && phone}
		<ol class="steps">
			{#snippet scan()}
				{#if word === 'computer'}
					<div class="scan">
						<svg viewBox="-3 -3 {code.length + 6} {code.length + 6}" role="img" aria-label="The code to point your phone’s camera at" shape-rendering="crispEdges"><path d={qrPath(code)} /></svg>
						<div>
							<p>It opens a short page that gets you the free <b>ntfy</b> app and adds your station to it.</p>
							<p class="hint">No camera? In ntfy, press + and type <span class="topic">{phone!.topic}</span></p>
						</div>
					</div>
				{:else}
					<p>Wrennie’s website shows you how to get the free <b>ntfy</b> app and add your station to it. Then come back here.</p>
					<a class="btn btn-ink" href={phonePage} target="_blank" rel="noopener">Open the steps <Icon name="external" size={16} /></a>
				{/if}
			{/snippet}
			{@render step(1, word === 'computer' ? 'Point your phone’s camera at this code' : 'Add your station to ntfy', scan)}
			{#snippet check()}
				<div class="beside">
					<p role="status">
						{#if problem}<span class="wrong">{problem}</span>{:else if phone!.sent}Sent. If nothing came, finish step 1 and see that your phone lets ntfy send notifications.{:else}Once your phone is set up, send yourself a test.{/if}
					</p>
					<span class="pair">
						<button class="btn {phone!.sent ? 'btn-line' : 'btn-ink'}" type="button" onclick={testPhone} disabled={saving}>{saving ? 'Sending…' : phone!.sent ? 'Send again' : 'Send a test'}</button>
						{#if phone!.sent}<button class="btn btn-ink" type="button" onclick={() => show(null)}>It came</button>{/if}
					</span>
				</div>
			{/snippet}
			{@render step(2, 'Check that it works', check)}
		</ol>
		<p class="foot hint">Alerts travel through ntfy.sh, a free service, on a private channel Wrennie made for you. Don’t share the code: anyone who has it can see your alerts.</p>
	{:else if view === 'email'}
		<form onsubmit={addMail}>
			<ol class="steps">
				{#snippet address()}
					<input
						type="email"
						aria-label="Your email address"
						autocomplete="email"
						spellcheck="false"
						placeholder="yourname@gmail.com"
						bind:value={mail.to}
						onchange={() => (mail.settled = sender)}
						required
					/>
					{#if receivesOnly}
						<p>Microsoft doesn’t let apps send from Outlook or Hotmail any more. Your alerts can still come here, sent from another account:</p>
					{/if}
					{#if fromElsewhere}
						<input
							type="email"
							aria-label="Send them from"
							autocomplete="off"
							spellcheck="false"
							placeholder="Send from a Gmail, Yahoo, AOL or iCloud address"
							bind:value={mail.from}
							onchange={() => (mail.settled = sender)}
							required
						/>
						{#if onlyReceives(mail.from)}<p class="wrong">Microsoft doesn’t let apps send from this one either.</p>{/if}
					{:else if !isAddress(mail.to)}
						<p class="hint">Gmail, Yahoo, AOL, iCloud or your own provider.</p>
					{/if}
				{/snippet}
				{#snippet other()}
					{#if isAddress(mail.to) && !fromElsewhere}
						<button class="text" type="button" onclick={() => (mail.elsewhere = true)}>Send from a different account</button>
					{/if}
				{/snippet}
				{@render step(1, 'Your email address', address, other)}
				{#if service}
					{#snippet get()}
						<div class="beside">
							<p>{service!.steps}</p>
							<a class="btn btn-line" href={service!.link} target="_blank" rel="noopener noreferrer">Open {service!.name} <Icon name="external" size={16} /></a>
						</div>
					{/snippet}
					{@render step(2, `Get an app password from ${service.name}`, get)}
				{:else if unknown}
					{#snippet server()}
						<div class="servers">
							<label class="field"><span class="label">Outgoing (SMTP) server</span><input bind:value={mail.host} spellcheck="false" autocapitalize="off" placeholder="smtp.{sender.split('@')[1]}" required /></label>
							<label class="field"><span class="label">Port</span><input bind:value={mail.port} type="number" min="1" max="65535" /></label>
							<label class="field"><span class="label">User name</span><input bind:value={mail.username} autocomplete="off" spellcheck="false" autocapitalize="off" placeholder={sender} /></label>
							<label class="field"><span class="label">Password</span><input bind:value={mail.password} class="password" autocomplete="off" spellcheck="false" autocapitalize="off" required /></label>
						</div>
						<p class="hint">Your provider’s help pages have these. Many want an app password, not your normal one. It’s kept on your station and never shown again.</p>
					{/snippet}
					{@render step(2, 'How your provider sends mail', server)}
				{/if}
				{#if service}
					{#snippet paste()}
						<input
							type="text"
							class="password"
							aria-label="The app password"
							autocomplete="off"
							autocapitalize="off"
							spellcheck="false"
							placeholder={service!.example}
							bind:value={mail.password}
							required
						/>
						<p class="hint">It’s kept on your station and never shown again.</p>
					{/snippet}
					{@render step(3, service.name === 'Google' ? 'Paste the 16 letters here' : 'Paste the password here', paste)}
				{/if}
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
								{#if !available(k.kind)}Not installed on this station yet{:else if !ready}Set the station’s place first (Settings → Station){:else}{k.text}{/if}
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
					<span class="hint">Kept on the station and never shown again (a webhook’s address is often its password).</span>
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
						The “push” or “heartbeat” address your monitor (Uptime Kuma, healthchecks.io or the like) gives you. Kept on the station and never shown
						again. The station calls it while it is listening, and stops when it isn’t.
					</span>
				</label>
				<label class="field">
					<span class="label">Tell it every</span>
					<select bind:value={fields.every_minutes}>
						{#each MONITOR_MINUTES as m (m)}<option value={m}>{m === 1 ? 'minute' : `${m} minutes`}{m === 5 ? ' (usual)' : ''}</option>{/each}
					</select>
				</label>
			{:else}
				<label class="field">
					<span class="label">Station token</span>
					<input bind:value={fields.token} spellcheck="false" autocomplete="off" required />
					<span class="hint">From your station’s page on app.birdweather.com. Counted birds with a recording are shared, with the station’s place to about a kilometer.</span>
				</label>
			{/if}
			{#if form.kind !== 'birdweather' && form.kind !== 'monitor'}
				<p class="hint">It starts with only what is news. Once it is added, choose how much it hears further down this page.</p>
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
								<button class="btn btn-line sm" type="button" onclick={() => test(t)} disabled={testing === t.id || !t.enabled}>{testing === t.id ? 'Sending…' : 'Send a test'}</button>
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
							<label for="{uid}-every-{t.id}">Tell it the station is listening every</label>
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
							<span class="hint">Nothing is sent while the station isn’t listening, or hears no sound from its microphone or stream: set the monitor to expect a call a little less often than this.</span>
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
		width: 172px;
		height: 172px;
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
	.topic {
		font-family: var(--code);
		color: var(--ink-2);
		overflow-wrap: anywhere;
	}
	.servers {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 10px;
		align-items: end;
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
		.servers {
			grid-template-columns: minmax(0, 1fr) 84px;
		}
		.servers .field:nth-child(n + 3) {
			grid-column: 1 / -1;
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
