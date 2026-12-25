<script lang="ts">
	import type { ExpectedBirds as Expected, Rules } from '$lib/api';
	import { fixed, number, plural } from '$lib/format';
	import { onMount } from 'svelte';
	import ExpectedBirds from '$components/ExpectedBirds.svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import WhichBirds from '$components/WhichBirds.svelte';
	import { scoreTip } from '$lib/scoretip.svelte';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	let minConf = $state(0.7);
	let minHits = $state(2);
	let singleHit = $state(0.85);
	// The two lines of “Which birds count”, on the location model's scale (0 to 1; the page says 0 to 100).
	let countsFrom = $state(0.5);
	let asideUnder = $state(0.1);
	let leaveOut = $state(true);
	let privacy = $state(true);
	let otherSounds = $state(false);
	let visitGap = $state(5);
	let backAfter = $state(14);
	let rareDays = $state(3);
	let spotChecks = $state(0);
	let language = $state('en');

	// What the two parts of the page that look things up have found, for the lines about what is in force.
	let rules = $state<Rules | null>(null);
	let expected = $state<Expected | null>(null);

	// Where the two lines can be drawn. 1: no bird is likely enough to count by itself. 0: none is set aside.
	const COUNTS_FROM: { value: number; label: string }[] = [
		{ value: 0.3, label: '30' },
		{ value: 0.4, label: '40' },
		{ value: 0.5, label: '50 (recommended)' },
		{ value: 0.7, label: '70' },
		{ value: 1, label: 'Never: always ask me' }
	];
	const ASIDE_UNDER: { value: number; label: string }[] = [
		{ value: 0.05, label: '5' },
		{ value: 0.1, label: '10 (recommended)' },
		{ value: 0.2, label: '20' },
		{ value: 0, label: 'Never set any aside' }
	];
	/** A bird's number as the page writes it: 0 to 100. */
	const of100 = (p: number) => Math.round(p * 100);
	const withCurrent = (choices: number[], current: number) => (choices.includes(current) ? choices : [...choices, current].sort((a, b) => a - b));
	const windows = (n: number) => (n === 1 ? 'one window' : `${n} windows`);

	// BirdNET+ V3.0's labels name birds in these languages. Its own English is the international
	// kind (Grey Catbird, Common Starling); "en" keeps the names BirdNET-Pi's stations have always had.
	const LANGUAGES: [string, string][] = [
		['ar', 'العربية'],
		['bg', 'Български'],
		['ca', 'Català'],
		['cs', 'Čeština'],
		['cy', 'Cymraeg'],
		['da', 'Dansk'],
		['de', 'Deutsch'],
		['en', 'English'],
		['en_UK', 'English (international names)'],
		['es', 'Español'],
		['es_EC', 'Español (Ecuador)'],
		['es_ES', 'Español (España)'],
		['es_MX', 'Español (México)'],
		['et', 'Eesti'],
		['fa', 'فارسی'],
		['fi', 'Suomi'],
		['fr', 'Français'],
		['he', 'עברית'],
		['hr', 'Hrvatski'],
		['hu', 'Magyar'],
		['it', 'Italiano'],
		['ja', '日本語'],
		['ko', '한국어'],
		['lt', 'Lietuvių'],
		['nl', 'Nederlands'],
		['no', 'Norsk'],
		['pl', 'Polski'],
		['pt', 'Português'],
		['pt_PT', 'Português (Portugal)'],
		['ru', 'Русский'],
		['sk', 'Slovenčina'],
		['sr', 'Српски'],
		['sv', 'Svenska'],
		['tr', 'Türkçe'],
		['uk', 'Українська'],
		['zh_CN', '中文（简体）']
	];

	function reset() {
		const d = settingsEditor.current?.detection;
		if (!d) return;
		minConf = d.min_conf;
		minHits = d.min_hits;
		singleHit = d.single_hit_conf;
		countsFrom = d.counts_from;
		asideUnder = d.aside_under;
		leaveOut = d.leave_out_absent ?? true;
		privacy = d.privacy_threshold > 0;
		otherSounds = d.other_sounds;
		language = d.language;
		const c = settingsEditor.current!.counting;
		visitGap = c.visit_gap_minutes;
		backAfter = c.back_after_days;
		rareDays = c.rare_days;
		spotChecks = settingsEditor.current!.review.spot_checks;
	}

	const open = () => settingsEditor.open(reset);
	onMount(() => void open());

	const dirty = $derived.by(() => {
		const d = settingsEditor.current?.detection;
		const c = settingsEditor.current?.counting;
		if (!d || !c) return false;
		return (
			minConf !== d.min_conf ||
			minHits !== d.min_hits ||
			singleHit !== d.single_hit_conf ||
			Number(countsFrom) !== d.counts_from ||
			Number(asideUnder) !== d.aside_under ||
			leaveOut !== (d.leave_out_absent ?? true) ||
			privacy !== d.privacy_threshold > 0 ||
			otherSounds !== d.other_sounds ||
			Number(visitGap) !== c.visit_gap_minutes ||
			Number(backAfter) !== c.back_after_days ||
			Number(rareDays) !== c.rare_days ||
			Number(spotChecks) !== settingsEditor.current!.review.spot_checks ||
			language !== d.language
		);
	});

	// How many birds that is, where the station can say: " (10,912 of the 11,560 birds it knows)".
	const neverExpected = $derived(expected?.known && expected.never_expected ? ` (${number(expected.never_expected)} of the ${number(expected.known)} birds it knows)` : '');

	const sureWords = $derived(
		minConf < 0.5
			? 'Counts a great deal, with many mistakes'
			: minConf <= 0.55
				? 'Catches the most, with more mistakes'
				: minConf <= 0.65
					? 'Catches more'
					: minConf <= 0.75
						? 'Balanced (recommended)'
						: minConf <= 0.85
							? 'Careful'
							: 'Only the surest'
	);
	// The slider runs from 0.50 to 0.95, where a station is usually set, a hundredth at a time. A
	// station whose own number is outside that (one set long ago, or by hand in its settings file)
	// has a slider that reaches as far as its number: so the number shown is where the slider
	// stands, and it can be gone back to. (It used to stop at 0.50 whatever the station had: one that
	// counted from 0.37 said "0.37" over a slider standing at 0.50, and once the slider was touched
	// there was no way back.)
	const savedScore = $derived(settingsEditor.current?.detection.min_conf ?? 0.7);
	const scoreMin = $derived(Math.min(0.5, Math.floor(savedScore * 100 + 1e-6) / 100));
	const scoreMax = $derived(Math.max(0.95, Math.ceil(savedScore * 100 - 1e-6) / 100));
	/** The scores one clear detection can be asked for, with the station's own among them. */
	const singleChoices = $derived([...new Set([0.75, 0.8, 0.85, 0.9, 0.95, 0.99, settingsEditor.current?.detection.single_hit_conf ?? 0.85])].sort((a, b) => a - b));

	// What is in force: the station's saved settings, whatever the controls below are showing.
	const now = $derived(settingsEditor.current);
	// The scale as the lines chosen cut it, for the bar: where each band ends, in hundredths.
	const cut = $derived({ aside: of100(Math.min(Number(asideUnder), Number(countsFrom))), counts: of100(Number(countsFrom)) });
	const ownRules = $derived.by(() => {
		if (!rules) return null;
		const parts = [
			rules.never.length ? `${number(rules.never.length)} never listened for` : '',
			rules.always.length ? `${number(rules.always.length)} always allowed` : '',
			rules.thresholds.length ? `${number(rules.thresholds.length)} with a score of ${rules.thresholds.length === 1 ? 'its' : 'their'} own` : ''
		].filter(Boolean);
		return parts.length ? `${parts.join(', ')}.` : rules.only.length ? '' : 'None: every bird goes by the settings on this page.';
	});

	// What saving each change will do, in words: said where the change is made, before it is made.
	const changes = $derived.by(() => {
		const d = now?.detection;
		const c = now?.counting;
		const out: Partial<Record<'score' | 'hits' | 'single' | 'counts' | 'aside' | 'leaves' | 'voices' | 'sounds' | 'counting', string>> = {};
		if (!d || !c) return out;
		if (minConf < d.min_conf) out.score = `a bird counts from ${fixed(minConf, 2)} instead of ${fixed(d.min_conf, 2)}. The station catches more, and makes more mistakes.`;
		if (minConf > d.min_conf) out.score = `a bird counts from ${fixed(minConf, 2)} instead of ${fixed(d.min_conf, 2)}. Fewer mistakes; quiet birds that score less aren’t recorded.`;
		if (minHits < d.min_hits) out.hits = `for a bird the station doesn’t know yet, ${windows(minHits)} will do instead of ${windows(d.min_hits)}. New birds count sooner, with more mistakes.`;
		if (minHits > d.min_hits) out.hits = `a bird the station doesn’t know yet must be heard in ${windows(minHits)} instead of ${windows(d.min_hits)}. Fewer mistakes; one that calls only briefly needs the single clear score below.`;
		if (singleHit < d.single_hit_conf) out.single = `one detection scoring ${fixed(singleHit, 2)} is enough, instead of ${fixed(d.single_hit_conf, 2)}. More birds count on a single call, with more mistakes.`;
		if (singleHit > d.single_hit_conf) out.single = `one detection must score ${fixed(singleHit, 2)}, instead of ${fixed(d.single_hit_conf, 2)}. Fewer birds count on a single call.`;
		const from = Number(countsFrom);
		const under = Number(asideUnder);
		if (from !== d.counts_from) {
			if (from >= 1) out.counts = 'every new bird waits in Review for your yes, however likely it is here. Birds already on your list stay.';
			else if (from < d.counts_from)
				out.counts = `a new bird counts by itself from ${of100(from)}${d.counts_from >= 1 ? '' : ` instead of ${of100(d.counts_from)}`}. Birds waiting for your yes that were that likely when they were heard count at once.`;
			else out.counts = `a new bird must be at ${of100(from)} or more to count by itself, instead of ${of100(d.counts_from)}: you’ll be asked more often. Birds already on your list stay.`;
		}
		if (under !== d.aside_under) {
			if (under === 0) out.aside = 'no bird is set aside. What was set aside is looked at again: it counts if its bird is on your list, and a new bird waits for your yes.';
			else if (under > d.aside_under) out.aside = `what was heard of a bird in a week it was under ${of100(under)} is set aside as well: it stops counting. Nothing is deleted.`;
			else out.aside = `what was set aside for being between ${of100(under)} and ${of100(d.aside_under)} is looked at again: it counts if its bird is on your list, and a new bird waits for your yes.`;
		}
		if (under > 0 && leaveOut !== (d.leave_out_absent ?? true))
			out.leaves = leaveOut
				? 'from now on the station doesn’t listen for birds from other parts of the world: nothing is detected or recorded of them. What was set aside before stays in Review, under Set aside.'
				: 'birds from other parts of the world are listened for again: detected, recorded and set aside. They don’t count.';
		if (!privacy && d.privacy_threshold > 0) out.voices = 'the station stops checking for voices. Detections made while someone is talking are kept, and so are the recordings of them.';
		if (privacy && !(d.privacy_threshold > 0)) out.voices = 'detections made while someone is talking are dropped, and no recording of them is kept.';
		if (otherSounds && !d.other_sounds) out.sounds = 'dogs, engines and the like show in the Journal, apart from the birds.';
		if (!otherSounds && d.other_sounds) out.sounds = 'the station stops noting them.';
		if (Number(visitGap) !== c.visit_gap_minutes || Number(backAfter) !== c.back_after_days || Number(rareDays) !== c.rare_days)
			out.counting = 'visits, returns and rarities are counted the new way everywhere, and Insights are worked out again.';
		return out;
	});

	async function save() {
		const was = settingsEditor.current?.detection.privacy_threshold ?? 0.1;
		const ok = await settingsEditor.save((d) => {
			d.detection.min_conf = minConf;
			d.detection.min_hits = minHits;
			d.detection.single_hit_conf = singleHit;
			d.detection.counts_from = Number(countsFrom);
			d.detection.aside_under = Number(asideUnder);
			d.detection.leave_out_absent = leaveOut;
			d.detection.privacy_threshold = privacy ? (was > 0 ? was : 0.1) : 0;
			d.detection.other_sounds = otherSounds;
			d.detection.language = language;
			d.counting.visit_gap_minutes = Number(visitGap);
			d.counting.back_after_days = Number(backAfter);
			d.counting.rare_days = Number(rareDays);
			d.review.spot_checks = Number(spotChecks);
		});
		if (ok) {
			reset();
			void station.refreshReviewCount(); // which birds count may have changed, and with it what waits
		}
	}
</script>

<svelte:head><title>Detection · Settings · Wrennie</title></svelte:head>

{#if !now}
	<SettingsWaiting again={open} />
{:else}
	{@const d = now.detection}
	<SettingGroup title="In force now" lead="What the station goes by at this moment. A change below takes hold when you save it.">
		<dl class="block now">
			<div>
				<dt>A bird counts when</dt>
				<dd>
					{#if d.min_hits === 1}
						it scores {fixed(d.min_conf, 2)} or more, even once.
					{:else}
						it scores {fixed(d.min_conf, 2)} or more{d.aside_under > 0 ? ', and isn’t unlikely here that week' : ''}. One the station doesn’t know yet needs that in {windows(d.min_hits)}, or {fixed(d.single_hit_conf, 2)} once.
					{/if}
				</dd>
			</div>
			<div>
				<dt>A new bird</dt>
				<dd>
					{#if d.counts_from >= 1}
						always waits in Review for your yes.
					{:else}
						counts by itself when it is likely here that week ({of100(d.counts_from)} or more on <a href="#which-birds-count">the scale below</a>). A less likely one
						waits for your yes.
					{/if}
				</dd>
			</div>
			<div>
				<dt>Set aside</dt>
				<dd>
					{#if d.aside_under > 0}
						what is heard of a bird in a week it is unlikely here (under {of100(d.aside_under)} on the scale).
					{:else}
						<span class="warn">Nothing: any bird BirdNET knows can be counted, wherever it lives.</span>
					{/if}
				</dd>
			</div>
			{#if d.aside_under > 0}
				<div>
					<dt>Not listened for</dt>
					<dd>
						{#if d.leave_out_absent ?? true}
							birds never expected within about 1,500 miles (2,400 km) of here{neverExpected}: nothing is detected or recorded of them.
						{:else}
							<span class="warn">No bird: one from another part of the world is detected, recorded and set aside.</span>
						{/if}
					</dd>
				</div>
			{/if}
			<div>
				<dt>Birds with rules of their own</dt>
				<dd>
					{#if !rules}
						<span class="skeleton line" aria-hidden="true"></span>
					{:else}
						{#if rules.only.length}
							<span class="warn">Listening only for {plural(rules.only.length, 'bird')}: every other bird is ignored.</span>
						{/if}
						{ownRules}
						<a href="#which-birds">See them</a>
					{/if}
				</dd>
			</div>
			<div>
				<dt>Voices and other sounds</dt>
				<dd>
					{#if d.privacy_threshold > 0}Recordings with voices are left out.{:else}<span class="warn">Voices are not left out.</span>{/if}
					{d.other_sounds ? 'Other sounds are noted in the Journal.' : 'Other sounds aren’t noted.'}
				</dd>
			</div>
		</dl>
	</SettingGroup>

	<SettingGroup title="Which birds count" id="which-birds-count" titleId="count-title">
		{#snippet intro()}
			For every week of the year, BirdNET’s location model gives each bird a number from 0 to 100: how often people near you report it then. It
			isn’t the chance that the bird is in your yard: quiet birds, such as owls, are reported less often than they are there.
		{/snippet}
		<div class="block">
			<div class="scale" aria-hidden="true">
				<div class="bar">
					{#if cut.aside > 0}<span class="unlikely" style:flex-grow={cut.aside}></span>{/if}
					{#if cut.counts > cut.aside}<span class="possible" style:flex-grow={cut.counts - cut.aside}></span>{/if}
					{#if cut.counts < 100}<span class="likely" style:flex-grow={100 - cut.counts}></span>{/if}
				</div>
				<div class="marks">
					<span>0</span>
					{#if cut.aside > 0}<span class="at" style:left="{cut.aside}%">{cut.aside}</span>{/if}
					{#if cut.counts < 100}<span class="at strong" style:left="{cut.counts}%">{cut.counts}</span>{/if}
					<span class="end">100</span>
				</div>
			</div>
			<div class="bands">
				{#if cut.aside > 0}
					<div>
						<h3><i class="unlikely" aria-hidden="true"></i>Under {cut.aside}: unlikely now</h3>
						<p>Set aside: not counted, not asked about, no alerts, however sure the sound was.</p>
					</div>
				{/if}
				{#if cut.counts > cut.aside}
					<div>
						<h3><i class="possible" aria-hidden="true"></i>{cut.counts >= 100 ? `${cut.aside} and up` : `${cut.aside} to ${cut.counts - 1}`}: possible</h3>
						<p>Counts if the bird is already on your list. A new bird waits in <a href="/review">Review</a> for your yes.</p>
					</div>
				{/if}
				{#if cut.counts < 100}
					<div>
						<h3><i class="likely" aria-hidden="true"></i>{cut.counts} and up: likely here</h3>
						<p>Counts right away, new birds too. Review offers you a new one once, to confirm.</p>
					</div>
				{/if}
			</div>
		</div>
		<SettingRow label title="A new bird counts by itself from" hint="Lower lets quiet birds in sooner, such as screech-owls. Higher asks you more often." change={changes.counts}>
			<select bind:value={countsFrom}>
				{#if !COUNTS_FROM.some((c) => c.value === countsFrom)}<option value={countsFrom}>{of100(countsFrom)}</option>{/if}
				{#each COUNTS_FROM as c (c.value)}<option value={c.value} disabled={c.value < asideUnder}>{c.label}</option>{/each}
			</select>
		</SettingRow>
		<SettingRow label title="Set a bird aside under" hint="What is set aside is kept, and listed in Review under Set aside: say “It was here” and it counts." change={changes.aside}>
			<select bind:value={asideUnder}>
				{#if !ASIDE_UNDER.some((c) => c.value === asideUnder)}<option value={asideUnder}>{of100(asideUnder)}</option>{/if}
				{#each ASIDE_UNDER as c (c.value)}<option value={c.value} disabled={c.value > countsFrom}>{c.label}</option>{/each}
			</select>
			{#snippet below()}
				<ExpectedBirds countsFrom={Number(countsFrom)} asideUnder={Number(asideUnder)} bind:data={expected} />
			{/snippet}
		</SettingRow>
		{#if Number(asideUnder) > 0}
			<SettingRow
				label
				control="switch"
				id="leave-out"
				title="Don’t listen for birds from other parts of the world"
				hint="Nothing is detected or recorded of a bird BirdNET’s location model never expects within about 1,500 miles (2,400 km) of you in any week of the year{neverExpected}. A bird you have confirmed, or put on “Always allow” below, is still listened for."
				change={changes.leaves}
			>
				<input class="switch" type="checkbox" bind:checked={leaveOut} />
			</SettingRow>
		{/if}
	</SettingGroup>

	<SettingGroup title="How sure before counting a bird" titleId="sure-title">
		{#snippet intro()}
			BirdNET scores every three seconds of sound. A bird is counted when it scores at least this much, heard more than once; one faint
			call is kept, but waits. Anything under this score isn’t recorded.
		{/snippet}
		<div class="block score">
			<label class="score-head" for="min-conf">
				<span class="title">Score to count</span>
				<span class="reads">{fixed(minConf, 2)} · {sureWords}</span>
			</label>
			<input id="min-conf" type="range" min={scoreMin} max={scoreMax} step="0.01" bind:value={minConf} />
			<div class="ends" aria-hidden="true"><span>{fixed(scoreMin, 2)} · catches the most</span><span>{fixed(scoreMax, 2)} · only the surest</span></div>
			{#if changes.score}<p class="change"><strong>When you save:</strong> {changes.score}</p>{/if}
			{#if savedScore < 0.8}
				<p class="hint few">Only a few birds often wrong? <button class="link" type="button" onclick={() => scoreTip.readAgain()}>Give just those a higher score</button></p>
			{/if}
		</div>
		<SettingRow label title="Heard in at least" hint="For a bird the station doesn’t know yet: one not confirmed, or heard clearly on fewer than two days. A window is three seconds of sound." change={changes.hits}>
			<select bind:value={minHits}>
				<option value={1}>1 window (fast, more mistakes)</option>
				<option value={2}>2 windows (recommended)</option>
				<option value={3}>3 windows</option>
				<option value={4}>4 windows</option>
			</select>
		</SettingRow>
		<SettingRow label title="…or once, scoring at least" hint="One detection this clear counts by itself." change={changes.single}>
			<select bind:value={singleHit}>
				{#each singleChoices as v (v)}<option value={v}>{fixed(v, 2)}{v === 0.85 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<div class="block">
			<p class="hint">
				A bird already heard clearly here on two days counts on one clear detection; one you’ve said is never here isn’t counted at all.
			</p>
			<p class="hint">
				BirdNET’s scores aren’t chances of being right, and this model (V3.0) doesn’t score on the scale the older one (V2.4) did.
			</p>
		</div>
	</SettingGroup>

	<SettingGroup title="Voices and other sounds" titleId="filters-title">
		<SettingRow
			label
			control="switch"
			title="Leave out recordings with voices"
			hint="When someone is talking, detections around it are dropped and no recording is kept."
			change={changes.voices}
		>
			<input class="switch" type="checkbox" bind:checked={privacy} />
		</SettingRow>
		<SettingRow
			label
			control="switch"
			id="other-sounds"
			title="Note other sounds"
			hint="BirdNET also recognizes dogs, engines, sirens, fireworks, gunshots and power tools. Noted, they show in the Journal apart from the birds: never counted as birds. The three clearest of each kind in each hour are recorded, so you can hear what it took for one, and kept for 30 days. Voices are left out of these too, unless that is turned off above."
			change={changes.sounds}
		>
			<input class="switch" type="checkbox" bind:checked={otherSounds} />
		</SettingRow>
	</SettingGroup>

	<SettingGroup
		title="Visits, returns and rarities"
		id="counting"
		lead="What these three words mean at your station. Each has one meaning everywhere: Today, the Journal, alerts and Insights."
	>
		<SettingRow label title="A visit ends after" hint="Detections of a bird with no longer gap between them are one visit.">
			<select bind:value={visitGap}>
				{#each withCurrent([1, 2, 3, 5, 10, 15, 20, 30, 60], visitGap) as m (m)}<option value={m}>{plural(m, 'quiet minute')}{m === 5 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<SettingRow label title="A bird is “back” after" hint="Its line on Today says “Back”, and an alert can tell you.">
			<select bind:value={backAfter}>
				{#each withCurrent([3, 5, 7, 10, 14, 21, 30, 60, 90], backAfter) as n (n)}<option value={n}>{n} days away{n === 14 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<SettingRow
			label
			title="A bird is “rare here” when heard on"
			hint="Alerts treat it as news once the station has a month behind it."
		>
			<select bind:value={rareDays}>
				{#each withCurrent([1, 2, 3, 4, 5, 7, 10, 14, 21, 30], rareDays) as n (n)}<option value={n}>{n === 1 ? 'one day only' : `${n} days or fewer`}{n === 3 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		{#if changes.counting}<div class="block"><p class="change"><strong>When you save:</strong> {changes.counting}</p></div>{/if}
	</SettingGroup>

	<SettingGroup title="Spot checks" id="spot-checks" lead="A way to learn how often the station is right. Most stations leave this off.">
		<SettingRow label title="Pick, from each day">
			{#snippet note()}
				A few detections Wrennie counted, picked at random each night, to listen to in <a href="/review">Review</a>. One nobody gets to in two
				weeks is let go. From twenty answers on, <a href="/insights/station#reviews">Insights → Station accuracy</a> says how often the station is
				right.
			{/snippet}
			<select bind:value={spotChecks}>
				<option value={0}>None</option>
				{#each [1, 2, 3, 4, 5] as n (n)}<option value={n}>{plural(n, 'detection')}{n === 3 ? ' (a good number)' : ''}</option>{/each}
			</select>
		</SettingRow>
	</SettingGroup>

	<SettingGroup title="Bird names" titleId="names-title">
		<SettingRow label title="Language" hint="Every bird takes its name in this language, those heard long ago too. The names come with BirdNET.">
			<select bind:value={language}>
				{#if !LANGUAGES.some(([code]) => code === language)}<option value={language}>{language} (not among BirdNET’s names: English is used)</option>{/if}
				{#each LANGUAGES as [code, label] (code)}<option value={code}>{label}</option>{/each}
			</select>
		</SettingRow>
	</SettingGroup>

	<!-- Last and quieter: most stations never need these, and they don't wait for Save. -->
	<SettingGroup
		title="Which birds"
		id="which-birds"
		titleId="which-title"
		quiet
		lead="Most stations never need these. They’re for a bird BirdNET keeps getting wrong, one you know is here against the odds, or a station that’s after only a few birds. A change here applies at once, without Save."
	>
		<WhichBirds bind:rules />
	</SettingGroup>

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

<style>
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.few .link {
		padding: 4px 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font: inherit;
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.few .link:hover {
		color: var(--ink);
	}
	.hint + .hint {
		margin-top: 8px;
	}

	/* What is in force: each thing the station goes by, and what it is set to, as a sentence. */
	.now {
		display: grid;
		gap: 0;
		margin: 0;
		padding-top: 6px;
	}
	.now > div {
		display: grid;
		grid-template-columns: 218px minmax(0, 1fr);
		gap: 4px 16px;
		padding: 9px 0;
		border-top: 1px solid var(--line);
	}
	.now > div:first-child {
		border-top: 0;
	}
	.now dt {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	.now dd {
		margin: 0;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink);
	}
	.now a {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.warn {
		font-weight: 600;
		color: var(--ember);
	}
	.skeleton.line {
		display: inline-block;
		width: 180px;
		height: 14px;
		vertical-align: middle;
	}

	/* The score: a slider, with what it stands at said in words beside its name. */
	.score {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.score-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 4px 16px;
	}
	.title {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
	}
	.reads {
		font-size: 14px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	input[type='range'] {
		width: 100%;
		min-height: 28px;
		accent-color: var(--moss);
	}
	.ends {
		display: flex;
		justify-content: space-between;
		gap: 12px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.change {
		padding: 9px 13px;
		border-radius: 12px;
		background: var(--sunken);
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.change strong {
		font-weight: 650;
		color: var(--ink);
	}

	/* The scale from 0 to 100, cut where the two lines are drawn, and what each part means. */
	.scale .bar {
		display: flex;
		gap: 2px;
		height: 14px;
	}
	.scale .bar span {
		border-radius: 4px;
		min-width: 4px;
	}
	.unlikely {
		background: var(--line-2);
	}
	.possible {
		background: var(--heat-2);
	}
	.likely {
		background: var(--moss);
	}
	.marks {
		position: relative;
		display: flex;
		justify-content: space-between;
		height: 20px;
		margin-top: 5px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.marks .at {
		position: absolute;
		transform: translateX(-50%);
	}
	.marks .strong {
		font-weight: 700;
		color: var(--ink);
	}
	.bands {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
		gap: 12px 22px;
		margin-top: 10px;
	}
	.bands h3 {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 14px;
		font-weight: 650;
		line-height: 1.35;
	}
	.bands h3 i {
		width: 11px;
		height: 11px;
		border-radius: 3px;
		flex-shrink: 0;
	}
	.bands p {
		margin-top: 4px;
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.bands a {
		text-decoration: underline;
		text-underline-offset: 3px;
	}

	@media (max-width: 600px) {
		.now > div {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
