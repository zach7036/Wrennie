/**
 * Whether an answer is a gateway saying there is nothing behind it: something else answering in the
 * station's place while it restarts (Tailscale's https address, a proxy). The station has refusals of
 * its own with these numbers, and says why in JSON.
 */
export const isGateway = (res: Response): boolean => res.status >= 502 && res.status <= 504 && !res.headers.get('Content-Type')?.includes('json');
