<script lang="ts">
	/**
	 * How a BirdNET-Pi was set up, looked through before anything of it is taken. Its settings files
	 * come from wherever they are: chosen here (read in the browser as text), handed over by whoever
	 * read its backup, or read by the station from the BirdNET-Pi on the same computer. The station
	 * says what each thing would become; nothing changes until the list has been looked through and
	 * "Bring these over" is pressed (what BirdNET-Pi only had by default starts unticked, and the
	 * station says why); and what is left behind (passwords, above all) is said, with where to see
	 * to it here.
	 */
	import Icon from './Icon.svelte';
	import { api, ApiError, type MovingFailure, type MovingProposal } from '$lib/api';
	import { plural } from '$lib/format';
	import { oldApp, oldTools } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let {
		ondone,
		tucked = false,
		level = 3
	}: {
		ondone?: () => void;
		/** The heading level of the groups in the list (one below whatever heads this part of the page). */
		level?: 3 | 4;
		/** Keep the “choose its settings files” way folded away (the page offers a fuller way above). */
		tucked?: boolean;
	} = $props();

	// The files of BirdNET-Pi's that are read, and what each holds.
	const KNOWN: { name: string; holds: string }[] = [
		{ name: 'birdnet.conf', holds: 'most of its settings' },
		{ name: 'apprise.txt', holds: 'where its alerts go' },
		{ name: 'body.txt', holds: 'how its alerts are worded' },
		{ name: 'exclude_species_list.txt', holds: 'birds it never listens for' },
		{ name: 'include_species_list.txt', holds: 'the only birds it listens for' },
		{ name: 'whitelist_species_list.txt', holds: 'birds it always allows' },
		{ name: 'confirmed_species_list.txt', holds: 'birds you confirmed are here' },
		{ name: 'disk_check_exclude.txt', holds: 'recordings you protected' },
		{ name: 'custom_info.html', holds: 'the note on its front page' }
	];
	// Each is far smaller than this; the protection file grows with every bird BirdNET-Pi heard.
	const largest = (name: string) => (name === 'disk_check_exclude.txt' ? 8 : 0.5) * 1024 * 1024;
	// What BirdNET-Pi's own backup never holds.
	const NOT_BACKED_UP: { name: string; what: string }[] = [
		{ name: 'whitelist_species_list.txt', what: 'its list of birds always allowed' },
		{ name: 'custom_info.html', what: 'the note on its front page' }
	];

	let files = $state<Record<string, string>>({}); // those chosen here or handed over, as text
	let beside = $state(false); // also those of the BirdNET-Pi on this computer, read by the station
	let backup = $state(false); // some came from its backup, which never holds a few of them
	let read = $state<string[]>([]); // what the station read, of both
	let missing = $state<string[]>([]);
	let passed = $state<string[]>([]); // chosen, but not one of the files read
	let proposals = $state<MovingProposal[] | null>(null);
	let take = $state<Record<string, boolean>>({});
	let busy = $state(false);
	let error = $state<string | null>(null);
	let brought = $state<number | null>(null);
	let failed = $state<MovingFailure[]>([]); // what was ticked but couldn't be brought over
	let input = $state<HTMLInputElement | null>(null);

	async function chosen(list: FileList | null) {
		if (!list?.length) return;
		error = null;
		brought = null;
		failed = [];
		const next = { ...files };
		const others: string[] = [];
		for (const file of Array.from(list)) {
			if (!KNOWN.some((k) => k.name === file.name) || file.size > largest(file.name)) others.push(file.name);
			else next[file.name] = await file.text();
		}
		files = next;
		passed = others;
		if (input) input.value = '';
		await review();
	}

	/** Look through these files of BirdNET-Pi's (by the names it gives them, as text), from its backup when ``fromBackup``. */
	export async function give(given: Record<string, string>, fromBackup = false) {
		error = null;
		brought = null;
		failed = [];
		files = { ...files, ...given };
		backup = backup || fromBackup;
		await review();
	}

	/** Look through the settings of the BirdNET-Pi on this computer (the station reads them where they are). */
	export async function fromBeside() {
		error = null;
		brought = null;
		failed = [];
		beside = true;
		await review();
	}

	/** Look again (something came in meanwhile: its recordings, say, which can be pinned now). */
	export async function again() {
		if (proposals) await review();
	}

	async function review() {
		if (!Object.keys(files).length && !beside) {
			proposals = null;
			read = [];
			return;
		}
		busy = true;
		try {
			const got = await api.reviewBirdNetPiSettings(files, beside);
			proposals = got.proposals;
			read = got.read;
			missing = got.missing;
			// Everything that would change something is taken unless it is unticked, but for what the
			// station starts unticked (BirdNET-Pi's own defaults, say: each says why).
			take = Object.fromEntries(got.proposals.filter((p) => p.kind === 'change').map((p) => [p.key, take[p.key] ?? p.ticked]));
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	async function bring() {
		const accept = Object.keys(take).filter((key) => take[key]);
		if (!accept.length) return;
		busy = true;
		error = null;
		try {
			const done = await api.takeBirdNetPiSettings(files, accept, beside);
			brought = done.applied.length;
			failed = done.failed;
			await review(); // what was taken now reads "already so"
			if (brought) ondone?.();
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
			busy = false;
		}
	}

	function startAgain() {
		files = {};
		beside = false;
		backup = false;
		read = [];
		missing = [];
		passed = [];
		proposals = null;
		take = {};
		brought = null;
		failed = [];
		error = null;
	}

	const groups = $derived.by(() => {
		const out: { name: string; items: MovingProposal[] }[] = [];
		for (const p of proposals ?? []) {
			const last = out[out.length - 1];
			if (last?.name === p.group) last.items.push(p);
			else out.push({ name: p.group, items: [p] });
		}
		return out;
	});
	const changes = $derived((proposals ?? []).filter((p) => p.kind === 'change'));
	const taking = $derived(changes.filter((p) => take[p.key]).length);
	const started = $derived(read.length > 0 || beside || Object.keys(files).length > 0);
	// Missing because BirdNET-Pi's backup never holds them, and missing for any other reason.
	const unbacked = $derived(backup ? NOT_BACKED_UP.filter((f) => missing.includes(f.name)) : []);
	const otherwise = $derived(missing.filter((name) => !unbacked.some((f) => f.name === name)));
</script>

{#snippet chooser(label: string)}
	<label class="btn {started || tucked ? 'btn-line' : 'btn-ink'} choose">
		<Icon name="upload" size={16} />{label}
		<input bind:this={input} type="file" multiple accept=".conf,.txt,.html,text/plain,text/html" onchange={(e) => chosen(e.currentTarget.files)} />
	</label>
{/snippet}

{#snippet steps()}
	<ol class="steps">
		<li>In {old}, open <strong>{oldTools()} → File Manager</strong> and go to your user’s <strong>BirdNET-Pi</strong> folder.</li>
		<li>
			Download <span class="code">birdnet.conf</span>, plus any of these you find there: <span class="code">apprise.txt</span>,
			<span class="code">body.txt</span>, its <span class="code">…_species_list.txt</span> files (an older BirdNET-Pi keeps its whitelist and
			confirmed birds in <span class="code">scripts</span>), <span class="code">custom_info.html</span>, and
			<span class="code">scripts/disk_check_exclude.txt</span>.
		</li>
		<li>Choose all of them here at once. You’ll see what would change before anything does.</li>
	</ol>
{/snippet}

<div class="moving" aria-live="polite">
	{#if !started}
		{#if tucked}
			<p class="hint">Nothing has been checked yet.</p>
			<details class="only">
				<summary>Bring over only its settings</summary>
				<div class="inside">
					{@render steps()}
					{@render chooser('Choose its settings files')}
				</div>
			</details>
		{:else}
			{@render steps()}
		{/if}
	{:else}
		<ul class="read" aria-label="The files read">
			{#each KNOWN as k (k.name)}
				{#if read.includes(k.name)}
					<li>
						<Icon name="check" size={14} weight={2.4} /><span class="code">{k.name}</span><span class="holds">{k.holds}{beside && files[k.name] === undefined ? `, read from the ${old} on this computer` : ''}</span>
					</li>
				{/if}
			{/each}
		</ul>
		{#if proposals && !read.includes('birdnet.conf')}
			<p class="hint">Most of {old}’s settings are in <span class="code">birdnet.conf</span>. Add that file to bring over the rest.</p>
		{:else if proposals && missing.length && Object.keys(files).length}
			{#if unbacked.length}
				<p class="hint">
					{old}’s backup doesn’t include {unbacked.map((f) => f.what).join(' or ')}. If you use {unbacked.length === 1 ? 'it' : 'them'}, download
					{unbacked.map((f) => f.name).join(' and ')} from its BirdNET-Pi folder with {oldTools()} → File Manager, and add {unbacked.length === 1 ? 'it' : 'them'} below.
				</p>
			{/if}
			{#if otherwise.length}
				<p class="hint">These weren’t included: {otherwise.join(', ')}. If your {old} has {otherwise.length === 1 ? 'it' : 'any of them'}, add {otherwise.length === 1 ? 'it' : 'them'} below.</p>
			{/if}
		{/if}
	{/if}
	{#if passed.length}
		<p class="hint">Skipped: {passed.join(', ')}. Wrennie only reads {old}’s own settings files, with their original names.</p>
	{/if}

	{#if started || !tucked}
		<div class="row">
			{@render chooser(started ? 'Add more of its files' : 'Choose its settings files')}
			{#if started}<button class="btn btn-quiet" type="button" onclick={startAgain}>Start again</button>{/if}
		</div>
	{/if}

	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if brought}
		<p class="done" role="status">
			<Icon name="check" size={16} weight={2.4} />{brought === 1 ? 'One thing was' : `${brought} things were`} brought over. Anything you still
			need to do, such as typing a password again, is noted below.
		</p>
	{/if}
	{#if failed.length}
		<div class="failed" role="alert">
			<p>{failed.length === 1 ? 'One thing couldn’t be brought over' : `${failed.length} things couldn’t be brought over`}{brought ? ' (the rest were)' : ''}:</p>
			<ul>
				{#each failed as f (f.key)}
					<li><strong>{f.title}</strong>: {f.why}</li>
				{/each}
			</ul>
		</div>
	{/if}

	{#if proposals && !proposals.length}
		<p class="hint">{read.length === 1 ? 'That file doesn’t' : 'Those files don’t'} have any settings Wrennie can use.</p>
	{:else if proposals}
		<div class="review" role="group" aria-label="What would be brought over">
			{#each groups as g (g.name)}
				<section>
					<svelte:element this={`h${level}`} class="group-name">{g.name}</svelte:element>
					<ul>
						{#each g.items as p (p.key)}
							<li class={p.kind}>
								{#if p.kind === 'change'}
									<input type="checkbox" id="take-{p.key}" bind:checked={take[p.key]} disabled={busy} />
								{:else}
									<span class="mark" aria-hidden="true">{#if p.kind === 'same'}<Icon name="check" size={13} weight={2.4} />{/if}</span>
								{/if}
								<div class="what">
									<label class="title" for={p.kind === 'change' ? `take-${p.key}` : undefined}>
										{p.title}
										{#if p.kind === 'same'}<span class="chip chip-quiet">Already so</span>{/if}
										{#if p.kind === 'left'}<span class="chip chip-quiet">Not brought over</span>{/if}
									</label>
									{#if p.kind === 'left'}
										<span class="was">{old} had: {p.old}</span>
										<span class="why">{p.new}</span>
									{:else}
										<span class="was">{old}: {p.old}</span>
										<span class="becomes"><Icon name="arrowRight" size={13} />{p.new}</span>
										{#if p.here}<span class="was">Here now: {p.here}</span>{/if}
									{/if}
									{#if p.note}<span class="note">{p.note}</span>{/if}
									{#if p.href && p.kind !== 'change'}<a class="where" href={p.href}>Open this setting</a>{/if}
								</div>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		</div>
		{#if changes.length}
			<div class="row end">
				<span class="hint">
					{taking} of {plural(changes.length, 'change')} checked. {changes.some((p) => !p.ticked)
						? 'Some start unchecked, and each one says why. You can check or uncheck any of them.'
						: 'Uncheck anything you’d rather leave as it is here.'}
				</span>
				<button class="btn btn-ink" type="button" onclick={bring} disabled={busy || !taking}>
					{busy ? 'Working…' : taking === 1 ? 'Bring this over' : `Bring these ${taking} over`}
				</button>
			</div>
		{:else}
			<p class="hint">Every setting Wrennie can use from {old} is already here.</p>
		{/if}
	{:else if busy}
		<div class="skeleton" style="height: 120px; border-radius: 12px" aria-hidden="true"></div>
	{/if}
</div>

<style>
	.moving {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.steps {
		margin: 0;
		padding-left: 20px;
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.steps strong {
		color: var(--ink);
	}
	/* A file's name, as it is written on the old station. */
	.code {
		font-size: 0.9em;
	}
	.only summary {
		padding: 11px 0;
		cursor: pointer;
		font-size: 14px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.inside {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
		padding: 6px 0 2px;
	}
	.read {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 13.5px;
	}
	.read li {
		display: flex;
		align-items: baseline;
		gap: 8px;
		color: var(--moss-ink);
	}
	.holds {
		color: var(--ink-3);
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.row {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px 14px;
	}
	.row.end {
		justify-content: space-between;
	}
	.choose {
		position: relative;
		cursor: pointer;
	}
	.choose input {
		position: absolute;
		inset: 0;
		opacity: 0;
		cursor: pointer;
	}
	.choose:focus-within {
		outline: 2px solid var(--moss);
		outline-offset: 2px;
	}
	.done {
		display: flex;
		align-items: flex-start;
		gap: 9px;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
		line-height: 1.45;
	}
	.done :global(svg) {
		flex: none;
		margin-top: 2px;
	}
	.failed {
		display: flex;
		flex-direction: column;
		gap: 4px;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		background: var(--danger-soft);
		color: var(--danger);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.failed ul {
		margin: 0;
		padding-left: 18px;
	}
	/* What would be brought over, to look through before any of it is: set apart from the page. */
	.review {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: 18px 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--paper);
	}
	.group-name {
		margin-bottom: 4px;
		font-size: 12.5px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--ink-3);
	}
	.review ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.review li {
		display: grid;
		grid-template-columns: 22px minmax(0, 1fr);
		gap: 10px;
		padding: 10px 0;
		border-top: 1px solid var(--line);
	}
	.review li:first-child {
		border-top: 0;
	}
	.review input[type='checkbox'] {
		width: 18px;
		height: 18px;
		margin-top: 2px;
		accent-color: var(--moss);
	}
	.mark {
		display: grid;
		place-items: center;
		width: 18px;
		height: 18px;
		margin-top: 2px;
		color: var(--ink-3);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
		font-size: 13.5px;
		line-height: 1.45;
		overflow-wrap: anywhere;
	}
	.title {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
		font-size: 14.5px;
		font-weight: 600;
		color: var(--ink);
	}
	li.same .title,
	li.left .title {
		color: var(--ink-2);
	}
	.was {
		color: var(--ink-3);
	}
	.becomes {
		display: inline-flex;
		align-items: baseline;
		gap: 6px;
		color: var(--ink);
	}
	.becomes :global(svg) {
		flex-shrink: 0;
		transform: translateY(2px);
		color: var(--ink-3);
	}
	.why {
		color: var(--ink-2);
	}
	/* What a change needs of you afterwards (a password to type again, say). */
	.note {
		color: var(--ember);
	}
	.where {
		align-self: flex-start;
		font-size: 13px;
		font-weight: 600;
		color: var(--moss-ink);
		text-decoration: underline;
	}
</style>
