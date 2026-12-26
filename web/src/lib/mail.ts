/**
 * Sending alerts from someone's own email account: which mail server it is with, where its app
 * passwords are made, and what to press there. (Checked against each one's own help pages in
 * December 2026.)
 */
export interface MailService {
	/** Who the account is with. */
	name: string;
	host: string;
	port: number;
	/** Where an app password is made. */
	link: string;
	/** What to do there. */
	steps: string;
	/** What an app password looks like. */
	example: string;
}

const GMAIL: MailService = {
	name: 'Google',
	host: 'smtp.gmail.com',
	port: 465,
	link: 'https://myaccount.google.com/apppasswords',
	steps: 'Gmail won’t let apps use your normal password. Sign in, type the name “Wrennie” and press Create. Google only offers this once 2-Step Verification is on.',
	example: 'abcd efgh ijkl mnop'
};
const YAHOO: MailService = {
	name: 'Yahoo',
	host: 'smtp.mail.yahoo.com',
	port: 465,
	link: 'https://login.yahoo.com/account/security',
	steps: 'Yahoo won’t let apps use your normal password. Sign in, press Create app password under External connections, and name it “Wrennie”. Yahoo doesn’t offer this on every account.',
	example: 'abcdefghijklmnop'
};
const AOL: MailService = {
	...YAHOO,
	name: 'AOL',
	host: 'smtp.aol.com',
	link: 'https://login.aol.com/account/security',
	steps: 'AOL won’t let apps use your normal password. Sign in, press Create app password, and name it “Wrennie”.'
};
const ICLOUD: MailService = {
	name: 'Apple',
	host: 'smtp.mail.me.com',
	port: 587,
	link: 'https://account.apple.com/account/manage',
	steps: 'iCloud won’t let apps use your normal password. Sign in, open App-Specific Passwords under Sign-In and Security, and make one named “Wrennie”.',
	example: 'abcd-efgh-ijkl-mnop'
};

/** A whole email address, as far as a page can tell. */
export const isAddress = (text: string) => /^[^\s@,;<>()"]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/i.test(text.trim());
const domainOf = (address: string) => (isAddress(address) ? address.trim().split('@')[1].toLowerCase() : '');

/** The service an address is with, when it is one Wrennie knows. */
export function mailService(address: string): MailService | null {
	const domain = domainOf(address);
	if (/^(gmail|googlemail)\.com$/.test(domain)) return GMAIL;
	if (/^(yahoo\.[a-z.]+|ymail\.com|rocketmail\.com)$/.test(domain)) return YAHOO;
	if (/^(aol|aim)\.com$/.test(domain)) return AOL;
	if (/^(icloud|me|mac)\.com$/.test(domain)) return ICLOUD;
	return null;
}

/** An address with Microsoft, which no longer lets an app send with a password of any kind. It can still receive. */
export const onlyReceives = (address: string) => /^(outlook|hotmail|live|msn)\.[a-z.]+$|^passport\.com$/.test(domainOf(address));

/** An app password as it is typed in: the spaces it is shown with aren't part of it. */
export const appPassword = (typed: string, service: MailService | null) => (service ? typed.replace(/\s+/g, '') : typed.trim());
