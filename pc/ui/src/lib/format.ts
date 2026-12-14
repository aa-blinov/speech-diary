export function plural(n: number, one: string, few: string, many: string) {
	const m10 = n % 10;
	const m100 = n % 100;
	if (m10 === 1 && m100 !== 11) return one;
	if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
	return many;
}
export function fmtDur(s: number) {
	const h = Math.floor(s / 3600);
	const m = Math.round((s % 3600) / 60);
	return h ? `${h} ч ${m} мин` : `${m} мин`;
}
export function ago(s: number | null) {
	if (s == null) return '—';
	if (s < 60) return `${Math.round(s)} с`;
	if (s < 3600) return `${Math.round(s / 60)} мин`;
	return `${(s / 3600).toFixed(1)} ч`;
}
export function clock(s: number) {
	const m = Math.floor(s / 60);
	const sec = Math.floor(s % 60);
	return `${m}:${String(sec).padStart(2, '0')}`;
}
export function hhmmss(ts: number | null | undefined) {
	if (!ts) return '';
	const d = new Date(ts * 1000);
	const p = (n: number) => String(n).padStart(2, '0');
	return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
export function secs(t: string) {
	const [h, m, s] = t.split(':').map(Number);
	return (h || 0) * 3600 + (m || 0) * 60 + (s || 0);
}
export const tzMin = () => -new Date().getTimezoneOffset();

/** Split text into plain and matching parts for case-insensitive highlighting. */
export function splitHits(text: string, q: string): { s: string; hit: boolean }[] {
	const term = q.trim().toLowerCase();
	if (term.length < 2) return [{ s: text, hit: false }];
	const low = text.toLowerCase();
	const out: { s: string; hit: boolean }[] = [];
	let i = 0;
	for (;;) {
		const j = low.indexOf(term, i);
		if (j < 0) break;
		if (j > i) out.push({ s: text.slice(i, j), hit: false });
		out.push({ s: text.slice(j, j + term.length), hit: true });
		i = j + term.length;
	}
	if (i < text.length) out.push({ s: text.slice(i), hit: false });
	return out.length ? out : [{ s: text, hit: false }];
}
