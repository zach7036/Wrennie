/**
 * Sending alerts from someone's own Gmail account. Gmail is the one the steps are written for: its app
 * passwords are there for anyone with 2-Step Verification, and it has been tried with a real account.
 * Yahoo offers them only on some accounts, and Microsoft on none. An address anywhere can receive.
 * (Another provider's mail can be sent with an Apprise address, under Something else.)
 */
export const GMAIL = {
	host: 'smtp.gmail.com',
	port: 465,
	/** Where an app password is made. */
	link: 'https://myaccount.google.com/apppasswords'
};

/** A whole email address, as far as a page can tell. */
export const isAddress = (text: string) => /^[^\s@,;<>()"]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/i.test(text.trim());
export const isGmail = (address: string) => isAddress(address) && /@(gmail|googlemail)\.com$/i.test(address.trim());

/** An app password as it is typed in: the spaces it is shown with aren't part of it. */
export const appPassword = (typed: string) => typed.replace(/\s+/g, '');
