<script lang="ts">
	/**
	 * What to do about a forgotten password, for someone who can't sign in. A station keeps its
	 * accounts to itself and sends no mail, so there is no link to be sent: a new password is set on
	 * the station, by the person it belongs to. That is most often the one reading this, so it is
	 * said first, step by step; being let back in by whoever runs it comes second.
	 */
	import AuthShell from '$components/AuthShell.svelte';
	import Icon from '$components/Icon.svelte';
	import { auth } from '$lib/auth.svelte';
	import { copyText } from '$lib/copy';

	const COMMAND = 'sudo wrennie user passwd YOUR-NAME';
	const station = $derived(auth.me?.station ?? '');
	let copied = $state<boolean | null>(null);

	async function copy() {
		copied = await copyText(COMMAND);
	}
</script>

<svelte:head><title>Forgot your password · Wrennie</title></svelte:head>

<AuthShell
	title="Forgot your password?"
	lede="You set a new one on the station itself. Wrennie can’t email you a link: {station || 'your station'} keeps its accounts to itself and sends nothing out."
	promise={false}
>
	<section aria-labelledby="mine">
		<h2 id="mine">If this is your station</h2>
		<p class="who">You installed Wrennie, or you can get to the computer it runs on (the Raspberry Pi, for most).</p>
		<ol>
			<li>
				<b>Connect to that computer</b>, the way you did to install Wrennie: over SSH from another computer, or with a keyboard and a
				screen plugged into it.
			</li>
			<li>
				<b>Type this</b>, with the name you sign in with in place of <span class="code">YOUR-NAME</span>:
				<span class="command">
					<code>{COMMAND}</code>
					<button class="btn btn-quiet sm" type="button" onclick={copy}><Icon name={copied ? 'check' : 'share'} size={14} />{copied ? 'Copied' : 'Copy'}</button>
				</span>
				<span class="said" role="status">{copied === false ? 'It couldn’t be copied here. Type it as it is shown.' : ''}</span>
				It asks for the new password twice: eight characters or more. Nothing shows while you type it, which is as it should be.
			</li>
			<li><b>Come back here and sign in</b> with the new password. Anywhere you were still signed in, you are signed out.</li>
		</ol>
		<p class="more">
			Not sure of the name you sign in with? <span class="code">sudo wrennie user list</span> shows everyone who can sign in to this
			station.
		</p>
	</section>

	<section aria-labelledby="theirs">
		<h2 id="theirs">If someone else runs it</h2>
		<p>
			Ask them to sign in, open <b>Settings → People &amp; sharing</b> and press <b>New password</b> beside your name. They tell you what
			they set, and once you are in you can change it to one of your own under <b>Settings → Your account</b>.
		</p>
	</section>

	<p class="back"><a class="more-link" href="/login"><Icon name="chevLeft" size={15} />Back to signing in</a></p>
</AuthShell>

<style>
	section {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	section + section {
		padding-top: 18px;
		border-top: 1px solid var(--line);
	}
	h2 {
		font-size: 17px;
		font-weight: 700;
		letter-spacing: -0.01em;
	}
	p,
	li {
		font-size: 14.5px;
		line-height: 1.55;
		color: var(--ink-2);
	}
	.who {
		color: var(--ink-3);
	}
	b {
		color: var(--ink);
		font-weight: 650;
	}
	ol {
		display: flex;
		flex-direction: column;
		gap: 12px;
		margin: 2px 0 0;
		padding-left: 22px;
	}
	.command {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 6px 10px;
		margin: 8px 0 6px;
		padding: 8px 8px 8px 14px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
	}
	.command code {
		min-width: 0;
		font-family: var(--code);
		font-size: 13.5px;
		color: var(--ink);
		/* (Whole, on one line: it is typed as it stands. Where that leaves no room, Copy goes under it.) */
		white-space: nowrap;
	}
	.command .btn {
		flex: none;
	}
	.said {
		display: block;
		font-size: 13px;
		color: var(--ember);
	}
	.said:empty {
		display: none;
	}
	.code {
		font-size: 0.92em;
		color: var(--ink);
	}
	.more {
		font-size: 13.5px;
		color: var(--ink-3);
	}
	.back {
		padding-top: 4px;
	}
</style>
