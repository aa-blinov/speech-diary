<script lang="ts">
	import { onDestroy, tick, untrack } from 'svelte';
	import { Switch } from 'bits-ui';
	import {
		ArrowUp,
		Check,
		Eye,
		EyeOff,
		Info,
		LoaderCircle,
		MoreHorizontal,
		Pause,
		Pencil,
		Play,
		UserRoundCheck,
		UserRoundX,
		X
	} from 'lucide-svelte';
	import Popover from './Popover.svelte';
	import type { Item, Jump, State } from './types';
	import { inview } from './inview';
	import { secs, splitHits, tzMin } from './format';
	import { fmtDay } from './route';

	const PAGE = 200;
	const FETCH_MS = 10000;

	let {
		day,
		today = '',
		q = '',
		jump = null,
		onlyMe = $bindable(false),
		thr = $bindable(0.45),
		liveSig = null,
		st = null,
		dates = [],
		busy = null,
		onenroll,
		ongoday
	}: {
		day: string;
		today?: string;
		q?: string;
		jump?: Jump | null;
		onlyMe?: boolean;
		thr?: number;
		liveSig?: string | null;
		st?: State | null;
		dates?: string[];
		busy?: string | null;
		onenroll: (x: Item, negative?: boolean) => void;
		ongoday: (d: string) => void;
	} = $props();

	let rootEl: HTMLDivElement | undefined = $state();
	let items = $state<Item[]>([]);
	let start = $state(0);
	let total = $state(0);
	let status = $state<'loading' | 'ok' | 'error'>('loading');
	let moreErr = $state(false);
	let loadingMore = $state(false);
	let focusKey = $state<number | null>(null);
	let dismissedSig = $state<string | null>(null);
	let handledN = -1;
	let working = $state(false);
	let showHidden = $state(false);
	let editingKey = $state<number | null>(null);
	let editText = $state('');
	let editBusy = $state(false);
	let playingKey = $state<number | null>(null);
	let audioEl: HTMLAudioElement | null = null;
	let feedErr = $state('');

	const end = $derived(start + items.length);
	const shown = $derived(
		items
			.map((x, i) => ({ x, k: start + i }))
			.filter(({ x }) => /[\p{L}\p{N}]/u.test(x.text))
			.filter(({ x }) => !onlyMe || (x.sim !== null && x.sim >= thr))
			.filter(({ x }) => showHidden || !x.hidden)
	);
	const newest = $derived(start === 0 && items.length ? items[0].t + '|' + items[0].text : null);
	// set after the first successful load, so a normal page load never shows the pill
	const pendingNew = $derived(status === 'ok' && !!liveSig && liveSig !== dismissedSig);
	const earlier = $derived([...dates].reverse().find((d) => d < day) ?? null);
	// audio chunks are rotated daily: only today's phrases can be played
	const canPlay = $derived(!!today && day === today);

	async function fetchPage(params: Record<string, string>) {
		const p = new URLSearchParams({ date: day, tz: String(tzMin()), ...params });
		if (showHidden) p.set('hidden', '1');
		const c = new AbortController();
		const timer = setTimeout(() => c.abort(), FETCH_MS);
		try {
			const r = await fetch('/api/day?' + p, { signal: c.signal });
			if (!r.ok) throw new Error(String(r.status));
			return (await r.json()) as { total: number; offset: number; feed: Item[] };
		} finally {
			clearTimeout(timer);
		}
	}

	function stopAudio() {
		audioEl?.pause();
		audioEl = null;
		playingKey = null;
	}

	/** On desktop the feed column scrolls itself; on small screens the page does. */
	function scroller(): Element {
		if (rootEl && getComputedStyle(rootEl).overflowY === 'auto') return rootEl;
		return document.scrollingElement ?? document.documentElement;
	}

	onDestroy(stopAudio);

	/** Play just this phrase inside its chunk; Range requests on /audio make seeking work. */
	function play(x: Item, k: number) {
		if (!canPlay) return;
		if (playingKey === k) {
			stopAudio();
			return;
		}
		stopAudio();
		if (x.a == null) return;
		const a = new Audio('/audio/' + encodeURIComponent(x.file));
		audioEl = a;
		playingKey = k;
		const start = Math.max(0, x.a ?? 0);
		const stop = x.b;
		const begin = () => {
			try {
				a.currentTime = start;
			} catch {
				/* start from the beginning if the browser cannot seek yet */
			}
			a.play().catch(() => {
				if (playingKey === k) stopAudio();
			});
		};
		if (a.readyState >= 1) begin();
		else a.addEventListener('loadedmetadata', begin, { once: true });
		a.addEventListener('timeupdate', () => {
			if (stop != null && a.currentTime >= stop - 0.05) stopAudio();
		});
		a.addEventListener('ended', () => {
			if (playingKey === k) stopAudio();
		});
	}

	async function toggleHidden() {
		showHidden = !showHidden;
		editingKey = null;
		await init();
	}

	function openEdit(x: Item, k: number) {
		editingKey = k;
		editText = x.text;
		feedErr = '';
		tick().then(() => {
			const el = document.getElementById('edit-' + k) as HTMLTextAreaElement | null;
			el?.focus();
		});
	}

	async function saveEdit(x: Item) {
		const text = editText.trim();
		if (!text || editBusy) return;
		editBusy = true;
		feedErr = '';
		try {
			const r = await fetch('/api/segment', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file: x.file, start: x.r0 ?? x.t0, end: x.r1 ?? x.t1, text })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || String(r.status));
			x.text = res.row.text;
			editingKey = null;
			window.dispatchEvent(new Event('diary-data-changed'));
		} catch (e) {
			feedErr = e instanceof Error ? e.message : 'Не удалось сохранить текст';
		} finally {
			editBusy = false;
		}
	}

	async function hideRow(x: Item, hidden: boolean) {
		feedErr = '';
		try {
			const r = await fetch('/api/segment', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file: x.file, start: x.r0 ?? x.t0, end: x.r1 ?? x.t1, hidden })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || String(r.status));
			x.hidden = hidden;
			editingKey = null;
			if (hidden && !showHidden) {
				items = items.filter((it) => !(it.file === x.file && it.t0 === x.t0 && it.text === x.text));
				total = Math.max(0, total - 1);
			}
			window.dispatchEvent(new Event('diary-data-changed'));
		} catch (e) {
			feedErr = e instanceof Error ? e.message : 'Не удалось скрыть фразу';
		}
	}

	/** First page, or the page holding a time. */
	async function init(around?: string) {
		working = true;
		if (!items.length) status = 'loading';
		try {
			const d = await fetchPage(around ? { around, limit: String(PAGE) } : { offset: '0', limit: String(PAGE) });
			items = d.feed;
			start = d.offset;
			total = d.total;
			status = 'ok';
			moreErr = false;
			dismissedSig = liveSig;
		} catch {
			status = 'error';
		} finally {
			working = false;
		}
	}

	/** New phrases while the reader sits at the top: prepend, do not reload. */
	async function prependNew() {
		// browsing older rows or another tab must not silently swallow the pill:
		// keep it until the reader is back at the top of the live feed
		if (working || status !== 'ok' || start > 0 || !rootEl || rootEl.offsetParent === null) return;
		working = true;
		try {
			const d = await fetchPage({ offset: '0', limit: String(PAGE) });
			const have = new Set(items.map((x) => x.t0 + '|' + x.text));
			const fresh = d.feed.filter((x) => !have.has(x.t0 + '|' + x.text));
			total = d.total;
			if (fresh.length) {
				const el = scroller();
				const before = el.scrollHeight;
				const atTop = el.scrollTop < 8;
				items = [...fresh, ...items];
				start = 0;
				// the highlight is an index: rows pushed down must keep their mark
				if (focusKey != null) focusKey += fresh.length;
				await tick();
				// keep the reader on the same phrase, unless they are at the very top
				if (!atTop) el.scrollTop += el.scrollHeight - before;
			}
			dismissedSig = liveSig;
			moreErr = false;
		} catch {
			/* keep what is shown; retry instead of waiting for another phrase */
			setTimeout(() => {
				if (pendingNew && start === 0) untrack(prependNew);
			}, 5000);
		} finally {
			working = false;
		}
	}

	async function reload() {
		dismissedSig = liveSig;
		focusKey = null;
		await init();
		scroller().scrollTo({ top: 0 });
	}

	/** Refetch what is loaded, in place (e.g. when similarity scores were recomputed). */
	export async function refresh() {
		if (working || status !== 'ok') return;
		working = true;
		try {
			const d = await fetchPage({ offset: String(start), limit: String(Math.min(500, Math.max(items.length, 1))) });
			items = d.feed;
			total = d.total;
		} catch {
			/* keep what is shown */
		} finally {
			working = false;
		}
	}

	async function loadDown() {
		if (working || loadingMore || status !== 'ok' || end >= total || !rootEl || rootEl.offsetParent === null) return;
		loadingMore = true;
		try {
			const d = await fetchPage({ offset: String(end), limit: String(PAGE) });
			items = [...items, ...d.feed];
			total = d.total;
			moreErr = false;
		} catch {
			moreErr = true;
		} finally {
			loadingMore = false;
		}
	}

	async function loadUp() {
		if (working || loadingMore || status !== 'ok' || start <= 0 || !rootEl || rootEl.offsetParent === null) return;
		loadingMore = true;
		const n = Math.min(PAGE, start);
		try {
			const d = await fetchPage({ offset: String(start - n), limit: String(n) });
			const el = scroller();
			const before = el.scrollHeight;
			items = [...d.feed, ...items];
			// k = start + index stays the same for old rows when older pages
			// are prepended: start drops by exactly the number of new rows
			start = start - d.feed.length;
			await tick();
			el.scrollTop += el.scrollHeight - before;
			moreErr = false;
		} catch {
			moreErr = true;
		} finally {
			loadingMore = false;
		}
	}

	function covers(target: number) {
		if (!items.length) return false;
		const newestT = secs(items[0].t);
		const oldestT = secs(items[items.length - 1].t);
		return (target <= newestT && target >= oldestT) || (target > newestT && start === 0) || (target < oldestT && end >= total);
	}

	function pick(target: number, mode: 'exact' | 'hour'): number | null {
		if (!shown.length) return null;
		if (mode === 'hour') {
			// the earliest phrase from that hour on (the list runs newest first)
			for (let i = shown.length - 1; i >= 0; i--) {
				const s = secs(shown[i].x.t);
				if (s >= target && s < target + 3600) return shown[i].k;
			}
		}
		let best = shown[0];
		for (const r of shown) if (Math.abs(secs(r.x.t) - target) < Math.abs(secs(best.x.t) - target)) best = r;
		return best.k;
	}

	async function jumpTo(j: Jump) {
		const target = secs(j.t);
		if (status === 'ok' && !covers(target)) await init(j.t);
		else if (status !== 'ok') return;
		await tick();
		const k = pick(target, j.mode);
		if (k == null) return;
		focusKey = k;
		requestAnimationFrame(() => document.getElementById('r-' + k)?.scrollIntoView({ block: 'center' }));
	}

	// first load happens here, so a mounted feed never shows another day's rows
	{
		const j = untrack(() => jump);
		handledN = j?.n ?? -1;
		init(j?.t).then(() => {
			if (j) jumpTo(j);
		});
	}

	$effect(() => {
		const j = jump;
		untrack(() => {
			if (j && j.n !== handledN) {
				handledN = j.n;
				jumpTo(j);
			}
		});
	});

	// new phrases arrive while the reader sits at the top: prepend them silently
	$effect(() => {
		if (pendingNew && scroller().scrollTop < 120 && rootEl && rootEl.offsetParent !== null) {
			untrack(prependNew);
		}
	});
</script>

<div bind:this={rootEl} class="lg:h-full lg:overflow-y-auto lg:overscroll-contain lg:pr-1">
	<div class="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-[#26313a] py-2.5">
		<label class="flex cursor-pointer items-center gap-2 text-[12px] text-[#bcb6a6] max-sm:min-h-10">
			<Switch.Root
				bind:checked={onlyMe}
				class="relative h-5 w-9 shrink-0 rounded-full border border-[#2a343d] bg-[#131a20] transition-colors data-[state=checked]:border-[#a9bb95]/60 data-[state=checked]:bg-[#a9bb95]/30"
			>
				<Switch.Thumb class="block size-3.5 translate-x-[3px] rounded-full bg-[#5b5446] transition-transform data-[state=checked]:translate-x-[21px] data-[state=checked]:bg-[#cfe0b8]" />
			</Switch.Root>
			только мой голос
		</label>
		<label class="flex items-center gap-2 text-[12px] text-[#bcb6a6] max-sm:min-h-10">
			порог
			<input type="range" min="0.2" max="0.9" step="0.01" bind:value={thr} class="h-10 w-28 cursor-pointer accent-[#a9bb95] sm:h-6 sm:w-24" aria-label="Порог похожести голоса" />
			<span class="w-8 font-mono tabular-nums">{thr.toFixed(2)}</span>
		</label>
		{#if st?.threshold != null && Math.abs((st.threshold ?? 0) - thr) > 0.001}
			<button
				onclick={() => (thr = Number(st?.threshold ?? thr))}
				title="Порог между самой тихой твоей фразой и самым громким чужим голосом"
				class="rounded border border-[#26313a] px-1.5 py-0.5 text-[11px] text-[#a49e8e] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] max-sm:min-h-10 max-sm:px-2.5"
			>
				совет {(st.threshold ?? 0).toFixed(2)}
			</button>
		{/if}
		<button
			type="button"
			onclick={toggleHidden}
			aria-pressed={showHidden}
			title={showHidden ? 'Скрыть скрытые фразы' : 'Показать скрытые фразы'}
			class="inline-flex items-center gap-1.5 rounded border px-1.5 py-0.5 text-[11px] transition max-sm:min-h-10 max-sm:px-2.5 {showHidden ? 'border-[#a9bb95]/60 bg-[#a9bb95]/15 text-[#dcebc8]' : 'border-[#26313a] text-[#a49e8e] hover:text-[#f2ecdd]'}"
		>
			{#if showHidden}<Eye size={13} aria-hidden="true" />{:else}<EyeOff size={13} aria-hidden="true" />{/if}
			скрытые
		</button>
		<Popover align="right" panelClass="w-[min(360px,calc(100vw-2rem))]">
			{#snippet trigger({ toggle })}
				<button
					onclick={toggle}
					aria-label="Как работает определение голоса"
					class="flex items-center gap-1.5 text-[11px] sm:ml-auto max-sm:min-h-10 {st?.profile ? 'text-[#a9bb95]' : 'text-[#bcb6a6]'} transition hover:text-[#f2ecdd]"
				>
					{#if st?.rating?.running}
						<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />
						считаю близость {st.rating.done}/{st.rating.total}
					{:else}
						<Info size={14} aria-hidden="true" />
						{#if st?.profile}
							профиль голоса есть
						{:else}
							профиль не задан
						{/if}
					{/if}
				</button>
			{/snippet}
			{#snippet children()}
				<div class="space-y-2 text-[12px] leading-relaxed text-[#e7dfcf]">
					<p>
						Каждая фраза превращается в вектор голоса (модель CAM++, 192 числа). Профиль —
						среднее векторов, которые ты отметил <b>«это я»</b>. Оценка строки — косинус между
						фразой и профилем: 0 — совсем другой голос, 1 — тот же.
					</p>
					<p>
						<b>«не я»</b> не попадает в профиль. Оно только показывает, где заканчивается чужой
						голос, и из этого считается кнопка <b>«совет»</b> — порог между самой тихой твоей
						фразой и самым громким чужим голосом.
					</p>
					<p class="text-[#a49e8e]">
						Как настроить: отметь 2–3 своих фразы длиннее двух секунд и 1–2 чужих (телевизор,
						собеседник), затем нажми «совет» и включи «только мой голос». Отметка остаётся
						на строке; повторное нажатие на ту же кнопку снимает её, нажатие на другую —
						меняет на противоположную.
					</p>
					<ul class="list-disc space-y-1 pl-4 text-[#a49e8e]">
						<li>фразы короче 0,5 с не оцениваются — «да», «угу» останутся без цифры;</li>
						<li>музыка и несколько голосов сразу дают мусорный вектор;</li>
						<li>профиль один: двух человек в комнате он не разделит;</li>
						<li>вектор хранится локально в <code>voice_profile.npy</code>, речь из него не восстановить.</li>
					</ul>
				</div>
			{/snippet}
		</Popover>
	</div>

	{#if feedErr}
		<div role="alert" class="flex items-center gap-3 border-b border-[#e2674c]/30 bg-[#e2674c]/10 px-2 py-2 text-[12px] text-[#e08a78]">
			<span class="min-w-0 flex-1">{feedErr}</span>
			<button onclick={() => (feedErr = '')} aria-label="Скрыть сообщение" class="inline-flex size-8 shrink-0 items-center justify-center text-[#f2ecdd] max-sm:size-10"><X size={15} aria-hidden="true" /></button>
		</div>
	{/if}

	{#if pendingNew}
		<div class="sticky top-11 z-10 sm:top-14 flex justify-center py-1.5">
			<button onclick={reload} class="inline-flex items-center gap-1.5 border border-[#e2674c]/60 bg-[#070a0e] px-3 py-1 text-[12px] text-[#e2674c] transition hover:bg-[#e2674c]/10 max-sm:min-h-10 max-sm:px-4">
				новые фразы <ArrowUp size={13} aria-hidden="true" />
			</button>
		</div>
	{/if}

	{#if status === 'loading'}
		<ul class="divide-y divide-[#1e272f]" aria-busy="true">
			{#each Array(6) as _}
				<li class="flex items-center gap-4 py-3"><span class="h-3 w-12 bg-[#131a20]"></span><span class="h-3 flex-1 max-w-[60ch] bg-[#131a20]"></span></li>
			{/each}
		</ul>
	{:else if status === 'error'}
		<p class="py-10 text-center text-[13px] text-[#bcb6a6]">Не удалось загрузить день. <button onclick={() => init()} class="text-[#e2674c] underline underline-offset-4">Повторить</button></p>
	{:else}
		{#if start > 0}
			<div use:inview={{ fn: loadUp, key: start }} class="py-2 text-center text-[11px] text-[#a49e8e]">
				{#if moreErr}Не загрузилось. <button onclick={loadUp} class="text-[#e2674c] underline underline-offset-4">Повторить</button>{:else}загружаю…{/if}
			</div>
		{/if}

		{#if shown.length === 0 && end >= total && start === 0}
			{#if items.length === 0}
				<p class="py-10 text-center text-[13px] text-[#bcb6a6]">
					В этот день речи нет.
					{#if earlier}Ближайший день с речью: <button onclick={() => ongoday(earlier)} class="text-[#e2674c] underline underline-offset-4">{fmtDay(earlier)} ›</button>{/if}
				</p>
			{:else if onlyMe}
				<p class="py-10 text-center text-[13px] text-[#bcb6a6]">
					Ни одной фразы с оценкой ≥ {thr.toFixed(2).replace('.', ',')}. <button onclick={() => (onlyMe = false)} class="text-[#e2674c] underline underline-offset-4">Показать все ({total})</button>
				</p>
			{:else}
				<p class="py-10 text-center text-[13px] text-[#bcb6a6]">В этот день нет разборчивых фраз.</p>
			{/if}
		{:else}
			<ul class="divide-y divide-[#1e272f]">
				{#each shown as { x, k } (k)}
					{@const me = x.sim !== null && x.sim >= thr}
					<li
						id="r-{k}"
						class="flex items-start gap-2 py-2.5 transition-colors hover:bg-[#0d1216] sm:items-baseline sm:gap-4 sm:py-2 {focusKey === k ? 'bg-[#e2674c]/[0.07] shadow-[inset_2px_0_0_#e2674c]' : x.hidden ? '' : me ? 'bg-[#a9bb95]/[0.04]' : ''}"
					>
						{#if canPlay}
							<button
								type="button"
								onclick={() => play(x, k)}
								disabled={x.a == null}
								aria-label={playingKey === k ? 'Остановить фразу' : 'Прослушать фразу'}
								title="Прослушать фразу"
								class="flex shrink-0 items-center gap-1 rounded pl-1 font-mono text-[11px] tabular-nums text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:cursor-default disabled:opacity-40 sm:w-[74px] sm:text-[12px] max-sm:min-h-7 {playingKey === k ? 'text-[#e2674c]' : ''}"
							>
								{#if playingKey === k}
									<Pause size={11} aria-hidden="true" />
								{:else}
									<Play size={11} aria-hidden="true" />
								{/if}
								<span>{x.t}</span>
							</button>
						{:else}
							<span
								class="flex shrink-0 items-center pl-1 font-mono text-[11px] tabular-nums text-[#8a8576] sm:w-[74px] sm:text-[12px] max-sm:min-h-7"
								title="Звук доступен только за сегодня"
							>
								<span>{x.t}</span>
							</span>
						{/if}

						{#if editingKey === k}
							<div class="min-w-0 flex-1">
								<textarea
									id="edit-{k}"
									bind:value={editText}
									rows="2"
									maxlength="2000"
									aria-label="Текст фразы"
									class="block w-full rounded-lg border border-[#a9bb95]/60 bg-[#070a0e] px-2.5 py-1.5 text-[14px] leading-relaxed text-[#f2ecdd] focus:outline-none"
								></textarea>
								<div class="mt-1.5 flex flex-wrap items-center gap-2">
									<button
										type="button"
										onclick={() => saveEdit(x)}
										disabled={editBusy || !editText.trim()}
										class="inline-flex min-h-8 items-center gap-1 rounded-md bg-[#a9bb95] px-2.5 text-[12px] font-medium text-[#0b0f13] transition hover:bg-[#bccfa8] disabled:opacity-50 max-sm:min-h-10"
									>
										{#if editBusy}<LoaderCircle size={13} class="animate-spin" aria-hidden="true" />{:else}<Check size={13} aria-hidden="true" />{/if}
										Сохранить
									</button>
									<button
										type="button"
										onclick={() => (editingKey = null)}
										class="inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10"
									>
										<X size={13} aria-hidden="true" /> Отмена
									</button>
									<button
										type="button"
										onclick={() => hideRow(x, !x.hidden)}
										class="ml-auto inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-[12px] transition max-sm:min-h-10 {x.hidden ? 'text-[#a9bb95] hover:bg-[#a9bb95]/10' : 'text-[#e08a78] hover:bg-[#e08a78]/10'}"
									>
										{#if x.hidden}<Eye size={13} aria-hidden="true" /> Вернуть{:else}<EyeOff size={13} aria-hidden="true" /> Скрыть{/if}
									</button>
								</div>
							</div>
						{:else}
							<p class="min-w-0 max-w-[68ch] flex-1 text-[14px] leading-relaxed sm:text-[15px] {x.hidden ? 'text-[#8a8576] line-through decoration-[#3a464f]' : 'text-[#f2ecdd]'}">
								{#each splitHits(x.text || '…', q) as part}{#if part.hit}<mark class="rounded-[2px] bg-[#e2674c]/30 text-[#f8f2e6]">{part.s}</mark>{:else}{part.s}{/if}{/each}
							</p>
							<span class="w-8 shrink-0 text-right font-mono text-[11px] tabular-nums {me ? 'text-[#a9bb95]' : 'text-[#a49e8e]'}">{x.sim !== null ? x.sim.toFixed(2) : '—'}</span>
							<button
								onclick={() => onenroll(x)}
								disabled={busy === x.t0}
								aria-pressed={x.mark === 'me'}
								aria-label={x.mark === 'me' ? 'Мой голос отмечен, нажми чтобы снять' : 'Отметить как мой голос'}
								title={x.mark === 'me' ? 'Отмечено «это я» — нажми, чтобы снять' : 'Запомнить этот голос как свой'}
								class="inline-flex shrink-0 items-center justify-center gap-1 rounded border px-1.5 py-0.5 text-[11px] transition focus-visible:text-[#dcebc8] disabled:opacity-50 max-sm:min-h-10 max-sm:min-w-10 max-sm:px-2.5 max-sm:text-[12px] {x.mark === 'me' ? 'border-[#a9bb95]/70 bg-[#a9bb95]/20 text-[#dcebc8]' : 'border-transparent text-[#bcb6a6] hover:text-[#dcebc8]'}"
							>
								{#if busy === x.t0}
									<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />
								{:else}
									<UserRoundCheck size={14} strokeWidth={x.mark === 'me' ? 2.4 : 1.8} aria-hidden="true" />
								{/if}
								<span>это я</span>
							</button>
							<button
								onclick={() => onenroll(x, true)}
								disabled={busy === x.t0}
								aria-pressed={x.mark === 'neg'}
								aria-label={x.mark === 'neg' ? 'Чужой голос отмечен, нажми чтобы снять' : 'Отметить как чужой голос'}
								title={x.mark === 'neg' ? 'Отмечено «не я» — нажми, чтобы снять' : 'Запомнить, что это не твой голос'}
								class="inline-flex shrink-0 items-center justify-center gap-1 rounded border px-1 py-0.5 text-[10px] transition focus-visible:text-[#e08a78] disabled:opacity-50 max-sm:min-h-10 max-sm:min-w-10 max-sm:px-1.5 max-sm:text-[11px] {x.mark === 'neg' ? 'border-[#e08a78]/70 bg-[#e08a78]/20 text-[#e08a78]' : 'border-transparent text-[#8a8576] hover:text-[#e08a78]'}"
							>
								{#if busy === x.t0}
									<LoaderCircle size={13} class="animate-spin" aria-hidden="true" />
								{:else}
									<UserRoundX size={13} strokeWidth={x.mark === 'neg' ? 2.4 : 1.8} aria-hidden="true" />
								{/if}
								<span>не я</span>
							</button>
							<Popover align="right" panelClass="w-48">
								{#snippet trigger({ toggle })}
									<button
										type="button"
										onclick={toggle}
										aria-label="Изменить или скрыть фразу"
										title="Изменить или скрыть"
										class="grid size-8 shrink-0 place-items-center rounded text-[#a49e8e] transition hover:bg-[#131a20] hover:text-[#f2ecdd] max-sm:size-10"
									>
										<MoreHorizontal size={15} aria-hidden="true" />
									</button>
								{/snippet}
								{#snippet children({ close })}
									<div class="flex flex-col text-[12px]">
										<button
											type="button"
											onclick={() => {
												openEdit(x, k);
												close();
											}}
											class="inline-flex min-h-9 items-center gap-2 rounded px-2 text-left text-[#f2ecdd] transition hover:bg-[#131a20] max-sm:min-h-10"
										>
											<Pencil size={14} aria-hidden="true" /> Исправить текст
										</button>
										<button
											type="button"
											onclick={() => {
												hideRow(x, !x.hidden);
												close();
											}}
											class="inline-flex min-h-9 items-center gap-2 rounded px-2 text-left transition hover:bg-[#131a20] max-sm:min-h-10 {x.hidden ? 'text-[#a9bb95]' : 'text-[#e08a78]'}"
										>
											{#if x.hidden}
												<Eye size={14} aria-hidden="true" /> Вернуть фразу
											{:else}
												<EyeOff size={14} aria-hidden="true" /> Скрыть фразу
											{/if}
										</button>
									</div>
								{/snippet}
							</Popover>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if end < total}
			<div use:inview={{ fn: loadDown, key: end }} class="py-3 text-center text-[11px] text-[#a49e8e]">
				{#if moreErr}Не загрузилось. <button onclick={loadDown} class="text-[#e2674c] underline underline-offset-4">Повторить</button>{:else}загружаю…{/if}
			</div>
		{:else if items.length}
			<p class="py-3 text-center text-[11px] text-[#8a8576]">это весь день</p>
		{/if}
	{/if}
</div>
