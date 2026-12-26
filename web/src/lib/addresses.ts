/**
 * Where the two apps on one computer are opened from: Wrennie, and the old app it can hand the
 * computer's plain address back to.
 *
 * Most people have the computer's own address open (`birdnetpi.local`, or its number on the home
 * network), and then the old app is at that same name: what is open now is known to work on this
 * device. An address that something else answers for (Tailscale's https address, a proxy) is
 * different: it leads to one of the two apps only, and stays that one's whoever has the microphone.
 * So there the computer's own name on the home network is what is said, for both.
 */
export interface Addresses {
	/** This page is open at one of the computer's own addresses, not at one that is passed on to it. */
	direct: boolean;
	/** The name or number both apps are opened at. */
	host: string;
	/** The old app's pages: the computer's plain address. */
	old: string;
	/** Wrennie's own address, as it is said and as a link's start: null when its port isn't known. */
	ours: string | null;
}

type Here = Pick<Location, 'protocol' | 'hostname' | 'port'>;

export function addresses(port: number | null, home: string | null | undefined, here: Here | undefined = globalThis.location): Addresses {
	const name = here?.hostname ?? '';
	const own = here?.port === '' || here?.port === '80' || (port !== null && here?.port === String(port));
	// (A Tailscale name opened over http is turned into its https address by the browser, so it is
	// no way to the old app either.)
	const direct = !home || (here?.protocol === 'http:' && own && !name.toLowerCase().endsWith('.ts.net'));
	const host = direct ? name : (home ?? name);
	return { direct, host, old: `http://${host}/`, ours: port ? `${host}:${port}` : null };
}
