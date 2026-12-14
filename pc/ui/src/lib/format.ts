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

const RU_ENDINGS = [
	'иями', 'ями', 'ами', 'ого', 'его', 'ому', 'ему', 'ыми', 'ими', 'ать', 'ять', 'ить', 'еть', 'уть', 'ыть',
	'ешь', 'ишь', 'ете', 'ите', 'ала', 'яла', 'али', 'яли', 'ало', 'яло', 'ах', 'ях', 'ам', 'ям', 'ов', 'ев',
	'ей', 'ой', 'ом', 'ем', 'им', 'ым', 'ий', 'ый', 'ая', 'яя', 'ое', 'ее', 'ые', 'ие', 'ую', 'юю', 'ия', 'ие',
	'ию', 'ии', 'ья', 'ье', 'ьи', 'ью', 'у', 'ю', 'а', 'я', 'ы', 'и', 'е', 'о', 'ь'
];

/** Same Russian stemmer as pc/textsearch.py: strip a common ending, keep >=3 chars. */
export function stemRu(word: string): string {
	let w = word.toLowerCase().replace(/ё/g, 'е');
	if (w.length > 5 && (w.endsWith('ся') || w.endsWith('сь'))) w = w.slice(0, -2);
	for (const e of RU_ENDINGS) {
		if (w.endsWith(e) && w.length - e.length >= 3) return w.slice(0, -e.length);
	}
	return w;
}

/** Highlight words that match the query by exact start or by Russian stem. */
export function splitHits(text: string, q: string): { s: string; hit: boolean }[] {
	const stems = (q.toLowerCase().replace(/ё/g, 'е').match(/[a-zа-я0-9]+/g) ?? [])
		.map(stemRu)
		.filter((s) => s.length >= 2);
	if (!stems.length) return [{ s: text, hit: false }];
	const out: { s: string; hit: boolean }[] = [];
	let last = 0;
	const re = /[a-zа-я0-9]+/gi;
	let m: RegExpExecArray | null;
	while ((m = re.exec(text))) {
		const word = m[0];
		const low = word.toLowerCase().replace(/ё/g, 'е');
		const ws = stemRu(word);
		const hit = stems.some((s) => low.startsWith(s) || ws.startsWith(s));
		if (!hit) continue;
		if (m.index > last) out.push({ s: text.slice(last, m.index), hit: false });
		out.push({ s: word, hit: true });
		last = m.index + word.length;
	}
	if (last < text.length) out.push({ s: text.slice(last), hit: false });
	return out.length ? out : [{ s: text, hit: false }];
}
