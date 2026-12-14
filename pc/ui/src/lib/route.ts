export type Route = { view: 'day' | 'search'; day: string; t: string | null; q: string };

const DAY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const pad = (n: number) => String(n).padStart(2, '0');
const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
const WEEKDAYS = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];

export function localToday() {
	const d = new Date();
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
export function isDay(s: string) {
	const m = DAY_RE.exec(s);
	if (!m) return false;
	const mo = +m[2];
	const d = +m[3];
	return mo >= 1 && mo <= 12 && d >= 1 && d <= new Date(Date.UTC(+m[1], mo, 0)).getUTCDate();
}
export function addDays(day: string, n: number) {
	const [y, m, d] = day.split('-').map(Number);
	const x = new Date(Date.UTC(y, m - 1, d + n));
	return `${x.getUTCFullYear()}-${pad(x.getUTCMonth() + 1)}-${pad(x.getUTCDate())}`;
}
export function fmtDay(day: string) {
	const [y, m, d] = day.split('-').map(Number);
	const wd = WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
	const year = y === new Date().getFullYear() ? '' : ` ${y}`;
	return `${d} ${MONTHS[m - 1]}${year}, ${wd}`;
}

/** hash → route; `redirect` is true when the address was an old or unknown one. */
export function parseHash(hash: string): { route: Route; redirect: boolean } {
	const raw = hash.replace(/^#\/?/, '');
	const [pathRaw, qs = ''] = raw.split('?');
	let path = pathRaw;
	try {
		path = decodeURIComponent(pathRaw);
	} catch {
		/* keep raw */
	}
	const params = new URLSearchParams(qs);
	const q = params.get('q') ?? '';
	if (isDay(path)) {
		const tm = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(params.get('t') ?? '');
		const t = tm ? `${pad(+tm[1])}:${tm[2]}:${tm[3] ?? '00'}` : null;
		return { route: { view: 'day', day: path, t, q }, redirect: false };
	}
	if (path === 'поиск') {
		return { route: { view: 'search', day: localToday(), t: null, q }, redirect: false };
	}
	// #now, #history, #insights, #сейчас, #история, #итоги, empty, anything else
	return { route: { view: 'day', day: localToday(), t: null, q: '' }, redirect: true };
}

export function dayHash(day: string, t?: string | null, q?: string) {
	const p = new URLSearchParams();
	if (t) p.set('t', t);
	if (q) p.set('q', q);
	const s = p.toString();
	return `#/${day}${s ? '?' + s : ''}`;
}
export function searchHash(q: string) {
	return `#/${encodeURIComponent('поиск')}?${new URLSearchParams({ q })}`;
}
