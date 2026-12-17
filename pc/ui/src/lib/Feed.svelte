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
		SlidersHorizontal,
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
	// the server's suggested threshold, offered only while it differs from the current one
	const advice = $derived(st?.threshold != null && Math.abs(st.threshold - thr) > 0.001 ? Number(st.threshold) : null);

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
			if (el) fitHeight(el);
			el?.focus();
		});
	}

	/** The edit box grows with its text, so a long phrase is never cut to two lines. */
	function fitHeight(el: HTMLTextAreaElement) {
		el.style.height = 'auto';
		el.style.height = Math.min(el.scrollHeight + 2, 320) + 'px';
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
				// same for the row being edited or played: it must not jump to a neighbour
				if (editingKey != null) editingKey += fresh.length;
				if (playingKey != null) playingKey += fresh.length;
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

<div class="lg:flex lg:min-h-0 lg:flex-1 lg:flex-col">
	<div class="flex flex-wrap items-center gap-x-2 gap-y-2 border-b border-line py-2 sm:gap-x-5 lg:shrink-0">
		<label class="flex cursor-pointer items-center gap-2.5 text-[13px] text-paper-2 max-sm:min-h-11">
			<Switch.Root
				bind:checked={onlyMe}
				class="relative h-[22px] w-10 shrink-0 rounded-full border border-[#33404b] bg-raised transition-colors data-[state=checked]:border-sage/60 data-[state=checked]:bg-sage/30"
			>
				<Switch.Thumb class="block size-4 translate-x-[3px] rounded-full bg-[#6b6558] transition-transform data-[state=checked]:translate-x-[19px] data-[state=checked]:bg-sage-hi" />
			</Switch.Root>
			только мой голос
		</label>
		<label class="hidden items-center gap-2 text-[13px] text-muted xl:flex">
			порог
			<input type="range" min="0.2" max="0.9" step="0.01" bind:value={thr} class="h-6 w-24 cursor-pointer accent-sage" aria-label="Порог похожести голоса" />
			<span class="w-8 tabular-nums text-paper-2">{thr.toFixed(2)}</span>
		</label>
		{#if advice != null}
			<button onclick={() => (thr = advice)} title="Порог между самой тихой твоей фразой и самым громким чужим голосом" class="chip max-xl:hidden">
				совет {advice.toFixed(2)}
			</button>
		{/if}
		<div class="ml-auto flex items-center gap-1.5 sm:gap-2">
			<button
				type="button"
				onclick={toggleHidden}
				aria-pressed={showHidden}
				aria-label={showHidden ? 'Скрыть скрытые фразы' : 'Показать скрытые фразы'}
				title={showHidden ? 'Скрыть скрытые фразы' : 'Показать скрытые фразы'}
				class="chip max-sm:w-10 max-sm:justify-center max-sm:px-0"
			>
				{#if showHidden}<Eye size={14} aria-hidden="true" />{:else}<EyeOff size={14} aria-hidden="true" />{/if}
				<span class="max-sm:sr-only">скрытые</span>
			</button>
			<Popover align="right" panelClass="sm:w-[380px]">
				{#snippet trigger({ toggle })}
					<button
						onclick={toggle}
						aria-label="Как работает определение голоса"
						class="chip max-sm:px-3 {st?.profile ? 'text-sage' : ''}"
					>
						{#if st?.rating?.running}
							<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />
							считаю близость {st.rating.done}/{st.rating.total}
						{:else}
							<SlidersHorizontal size={14} class="xl:hidden" aria-hidden="true" />
							<Info size={14} class="max-xl:hidden" aria-hidden="true" />
							<span class="tabular-nums xl:hidden">порог {thr.toFixed(2)}</span>
							<span class="max-xl:hidden">
								{#if st?.profile}
									профиль голоса есть
								{:else}
									профиль не задан
								{/if}
							</span>
						{/if}
					</button>
				{/snippet}
				{#snippet children()}
					<!-- below the widest layout the threshold lives here instead of the toolbar -->
					<div class="mb-4 border-b border-line-soft pb-4 xl:hidden">
						<div class="flex items-baseline justify-between text-[14px]">
							<span class="font-medium text-paper">Порог похожести голоса</span>
							<span class="tabular-nums text-paper-2">{thr.toFixed(2)}</span>
						</div>
						<input type="range" min="0.2" max="0.9" step="0.01" bind:value={thr} class="mt-2 h-11 w-full cursor-pointer accent-sage sm:h-8" aria-label="Порог похожести голоса" />
						<div class="flex flex-wrap items-center justify-between gap-2">
							<span class="text-[13px] {st?.profile ? 'text-sage' : 'text-muted'}">
								{#if st?.profile}профиль голоса есть{:else}профиль не задан{/if}
							</span>
							{#if advice != null}
								<button onclick={() => (thr = advice)} class="chip">совет {advice.toFixed(2)}</button>
							{/if}
						</div>
					</div>
					<div class="space-y-2.5 text-[13px] leading-relaxed text-paper-2">
						<p>
							Каждая фраза превращается в вектор голоса (модель CAM++, 192 числа). Профиль —
							среднее векторов, которые ты отметил <b class="font-semibold text-paper">«это я»</b>. Оценка строки — косинус между
							фразой и профилем: 0 — совсем другой голос, 1 — тот же.
						</p>
						<p>
							<b class="font-semibold text-paper">«не я»</b> не попадает в профиль. Оно только показывает, где заканчивается чужой
							голос, и из этого считается кнопка <b class="font-semibold text-paper">«совет»</b> — порог между самой тихой твоей
							фразой и самым громким чужим голосом.
						</p>
						<p class="text-muted">
							Как настроить: отметь 2–3 своих фразы длиннее двух секунд и 1–2 чужих (телевизор,
							собеседник), затем нажми «совет» и включи «только мой голос». Отметка остаётся
							на строке; повторное нажатие на ту же кнопку снимает её, нажатие на другую —
							меняет на противоположную.
						</p>
						<ul class="dots space-y-1 text-muted">
							<li>фразы короче 0,5 с не оцениваются — «да», «угу» останутся без цифры;</li>
							<li>музыка и несколько голосов сразу дают мусорный вектор;</li>
							<li>профиль один: двух человек в комнате он не разделит;</li>
							<li>вектор хранится локально в <code class="rounded bg-raised px-1 py-0.5 font-mono text-[12px] text-paper-2">voice_profile.npy</code>, речь из него не восстановить.</li>
						</ul>
					</div>
				{/snippet}
			</Popover>
		</div>
	</div>

	{#if feedErr}
		<div role="alert" class="notice notice-error mt-2 lg:shrink-0">
			<span class="min-w-0 flex-1">{feedErr}</span>
			<button onclick={() => (feedErr = '')} aria-label="Скрыть сообщение" class="icon-btn icon-btn-sm -my-1 -mr-1.5 text-rose"><X size={15} aria-hidden="true" /></button>
		</div>
	{/if}

	<div bind:this={rootEl} id="feed-col" tabindex="-1" class="outline-none lg:-ml-2 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:overscroll-contain lg:pl-2 lg:pr-2">
		{#if pendingNew}
			<!-- zero-height sticky slot: the pill floats over the list and never shifts it -->
			<div class="pointer-events-none sticky z-10 flex h-0 justify-center lg:top-0 {q ? 'top-[158px]' : 'top-[109px]'}">
				<button
					onclick={reload}
					class="anim-drop pointer-events-auto mt-2 inline-flex h-9 items-center gap-1.5 rounded-full bg-ember px-4 text-[13px] font-medium text-night shadow-[0_10px_26px_-6px_rgba(0,0,0,0.85)] transition-colors hover:bg-[#ee7a60] max-sm:h-11 max-sm:px-5 max-sm:text-[14px]"
				>
					новые фразы <ArrowUp size={14} strokeWidth={2.4} aria-hidden="true" />
				</button>
			</div>
		{/if}

		{#if status === 'loading'}
			<ul class="pt-3" aria-busy="true" aria-label="Загружаю фразы">
				{#each [62, 38, 80, 50, 70, 30, 58, 44] as w}
					<li class="flex items-center gap-4 py-3">
						<span class="skeleton h-3 w-14 shrink-0"></span>
						<span class="skeleton h-3" style="width: {w}%"></span>
					</li>
				{/each}
			</ul>
		{:else if status === 'error'}
			<div class="py-14 text-center">
				<p class="text-[15px] text-paper-2">Не удалось загрузить день.</p>
				<button onclick={() => init()} class="btn btn-outline mt-3">Повторить</button>
			</div>
		{:else}
			{#if start > 0}
				<div use:inview={{ fn: loadUp, key: start }} class="py-3 text-center text-[12px] text-muted">
					{#if moreErr}Не загрузилось. <button onclick={loadUp} class="link">Повторить</button>{:else}загружаю…{/if}
				</div>
			{/if}

			{#if shown.length === 0 && end >= total && start === 0}
				<div class="px-4 py-14 text-center text-[15px] leading-relaxed text-paper-2">
					{#if items.length === 0}
						<p>В этот день речи нет.</p>
						{#if earlier}<p class="mt-1.5 text-[14px] text-muted">Ближайший день с речью: <button onclick={() => ongoday(earlier)} class="link">{fmtDay(earlier)} ›</button></p>{/if}
					{:else if onlyMe}
						<p>Ни одной фразы с оценкой ≥ {thr.toFixed(2).replace('.', ',')}.</p>
						<p class="mt-1.5 text-[14px]"><button onclick={() => (onlyMe = false)} class="link">Показать все ({total})</button></p>
					{:else}
						<p>В этот день нет разборчивых фраз.</p>
					{/if}
				</div>
			{:else}
				<ul class="pb-1">
					{#each shown as { x, k }, i (k)}
						{@const me = x.sim !== null && x.sim >= thr}
						{#if i === 0 || shown[i - 1].x.t.slice(0, 2) !== x.t.slice(0, 2)}
							<li class="flex items-center gap-3 bg-night pb-1 pt-4 text-[12px] font-medium tabular-nums text-faint lg:sticky lg:top-0 lg:z-[5] lg:pt-3" aria-label="{x.t.slice(0, 2)} часов">
								<span>{x.t.slice(0, 2)}:00</span>
								<span class="h-px flex-1 bg-line-soft"></span>
							</li>
						{/if}
						<li
							id="r-{k}"
							class="group/row -mx-2 flex items-start gap-x-2 rounded-lg px-2 py-1.5 transition-colors max-sm:flex-wrap max-sm:items-center sm:gap-3 {focusKey === k
								? 'bg-ember/10 ring-1 ring-inset ring-ember/45'
								: 'hover:bg-surface'}"
						>
							<div class="flex shrink-0 items-center gap-2.5 max-sm:min-w-0 max-sm:flex-1 sm:w-[78px] sm:pt-[3px]">
								{#if canPlay}
									<button
										type="button"
										onclick={() => play(x, k)}
										disabled={x.a == null}
										aria-label={playingKey === k ? 'Остановить фразу' : 'Прослушать фразу'}
										title="Прослушать фразу"
										class="-ml-1 flex items-center gap-1 rounded-md px-1 text-[12px] tabular-nums transition-colors hover:text-paper disabled:cursor-default disabled:opacity-40 max-sm:min-h-9 max-sm:text-[13px] sm:py-0.5 {playingKey === k ? 'text-ember' : 'text-muted'}"
									>
										{#if playingKey === k}
											<Pause size={11} fill="currentColor" aria-hidden="true" />
										{:else}
											<Play size={11} aria-hidden="true" />
										{/if}
										<span>{x.t}</span>
									</button>
								{:else}
									<span class="flex items-center text-[12px] tabular-nums text-faint max-sm:min-h-9 max-sm:text-[13px] sm:py-0.5" title="Звук доступен только за сегодня">{x.t}</span>
								{/if}
								<!-- phone: the score and the voice mark sit next to the time, above the text -->
								<span class="flex items-center gap-1 text-[13px] tabular-nums sm:hidden {me ? 'text-sage' : 'text-faint'}">
									{x.sim !== null ? x.sim.toFixed(2) : '—'}
									{#if busy === x.t0}
										<LoaderCircle size={12} class="animate-spin" aria-hidden="true" />
									{:else if x.mark === 'me'}
										<UserRoundCheck size={13} strokeWidth={2.4} class="text-sage" aria-label="отмечено: это я" />
									{:else if x.mark === 'neg'}
										<UserRoundX size={13} strokeWidth={2.4} class="text-rose" aria-label="отмечено: не я" />
									{/if}
								</span>
							</div>

							{#if editingKey === k}
								<div class="min-w-0 flex-1 pb-1 max-sm:order-3 max-sm:basis-full">
									<textarea
										id="edit-{k}"
										bind:value={editText}
										oninput={(e) => fitHeight(e.currentTarget)}
										onkeydown={(e) => {
											if (e.key === 'Escape') {
												e.stopPropagation();
												editingKey = null;
											} else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) saveEdit(x);
										}}
										rows="2"
										maxlength="2000"
										aria-label="Текст фразы"
										title="Ctrl+Enter — сохранить, Esc — отмена"
										class="field resize-none text-[15px] max-sm:text-[16px]"
									></textarea>
									<div class="mt-2 flex flex-wrap items-center gap-2">
										<button type="button" onclick={() => saveEdit(x)} disabled={editBusy || !editText.trim()} class="btn btn-sm btn-primary">
											{#if editBusy}<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />{:else}<Check size={14} aria-hidden="true" />{/if}
											Сохранить
										</button>
										<button type="button" onclick={() => (editingKey = null)} class="btn btn-sm btn-ghost">
											<X size={14} aria-hidden="true" /> Отмена
										</button>
										<button type="button" onclick={() => hideRow(x, !x.hidden)} class="btn btn-sm ml-auto {x.hidden ? 'btn-sage' : 'btn-danger'}">
											{#if x.hidden}<Eye size={14} aria-hidden="true" /> Вернуть{:else}<EyeOff size={14} aria-hidden="true" /> Скрыть{/if}
										</button>
									</div>
								</div>
							{:else}
								<p
									class="min-w-0 max-w-[70ch] flex-1 text-[15px] leading-[1.55] max-sm:order-3 max-sm:basis-full max-sm:pb-1 max-sm:text-[16px] max-sm:leading-[1.5] {x.hidden
										? 'text-faint line-through decoration-[#46535f]'
										: me || x.sim === null
											? 'text-paper'
											: 'text-paper-2'}"
								>
									{#each splitHits(x.text || '…', q) as part}{#if part.hit}<mark class="rounded-[3px] bg-ember/30 text-[#fff8ea] [box-decoration-break:clone]">{part.s}</mark>{:else}{part.s}{/if}{/each}
								</p>
								<div class="hidden shrink-0 items-center gap-0.5 sm:flex">
									<span class="mr-1.5 w-8 text-right text-[12px] tabular-nums {me ? 'text-sage' : 'text-faint'}" title="Похожесть на твой голос">{x.sim !== null ? x.sim.toFixed(2) : '—'}</span>
									<button
										onclick={() => onenroll(x)}
										disabled={busy === x.t0}
										aria-pressed={x.mark === 'me'}
										aria-label={x.mark === 'me' ? 'Мой голос отмечен, нажми чтобы снять' : 'Отметить как мой голос'}
										title={x.mark === 'me' ? 'Отмечено «это я» — нажми, чтобы снять' : 'Запомнить этот голос как свой'}
										class="inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[12px] transition-colors disabled:opacity-50 {x.mark === 'me'
											? 'bg-sage/15 text-sage-hi ring-1 ring-inset ring-sage/50'
											: 'text-faint hover:bg-raised hover:text-sage-hi group-hover/row:text-muted'}"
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
										class="inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[12px] transition-colors disabled:opacity-50 {x.mark === 'neg'
											? 'bg-rose/15 text-rose ring-1 ring-inset ring-rose/50'
											: 'text-faint hover:bg-raised hover:text-rose group-hover/row:text-muted'}"
									>
										{#if busy === x.t0}
											<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />
										{:else}
											<UserRoundX size={14} strokeWidth={x.mark === 'neg' ? 2.4 : 1.8} aria-hidden="true" />
										{/if}
										<span>не я</span>
									</button>
								</div>
								<Popover align="right" panelClass="sm:w-52 sm:p-1.5" rootClass="shrink-0 max-sm:order-2">
									{#snippet trigger({ toggle })}
										<button
											type="button"
											onclick={toggle}
											aria-label="Изменить или скрыть фразу"
											title="Изменить или скрыть"
											class="icon-btn icon-btn-sm text-faint group-hover/row:text-muted max-sm:-mr-2 max-sm:h-9"
										>
											<MoreHorizontal size={16} aria-hidden="true" />
										</button>
									{/snippet}
									{#snippet children({ close })}
										<!-- phone: the voice marks move from the row into this sheet -->
										<div class="mb-3 sm:hidden">
											<p class="text-[12px] tabular-nums text-faint">{x.t} · похожесть {x.sim !== null ? x.sim.toFixed(2) : '—'}</p>
											<p class="mt-1 line-clamp-3 text-[14px] leading-snug text-paper-2">{x.text}</p>
											<div class="mt-3 grid grid-cols-2 gap-2">
												<button
													onclick={() => {
														onenroll(x);
														close();
													}}
													disabled={busy === x.t0}
													aria-pressed={x.mark === 'me'}
													aria-label={x.mark === 'me' ? 'Мой голос отмечен, нажми чтобы снять' : 'Отметить как мой голос'}
													class="btn {x.mark === 'me' ? 'border-sage/60 bg-sage/15 text-sage-hi' : 'btn-outline'}"
												>
													<UserRoundCheck size={16} strokeWidth={x.mark === 'me' ? 2.4 : 1.8} aria-hidden="true" /> это я
												</button>
												<button
													onclick={() => {
														onenroll(x, true);
														close();
													}}
													disabled={busy === x.t0}
													aria-pressed={x.mark === 'neg'}
													aria-label={x.mark === 'neg' ? 'Чужой голос отмечен, нажми чтобы снять' : 'Отметить как чужой голос'}
													class="btn {x.mark === 'neg' ? 'border-rose/60 bg-rose/15 text-rose' : 'btn-outline'}"
												>
													<UserRoundX size={16} strokeWidth={x.mark === 'neg' ? 2.4 : 1.8} aria-hidden="true" /> не я
												</button>
											</div>
										</div>
										<div class="flex flex-col text-[13px] max-sm:-mx-2 max-sm:text-[15px]">
											<button
												type="button"
												onclick={() => {
													openEdit(x, k);
													close();
												}}
												class="inline-flex min-h-9 items-center gap-2.5 rounded-lg px-2 text-left text-paper transition-colors hover:bg-raised max-sm:min-h-12"
											>
												<Pencil size={15} class="text-muted" aria-hidden="true" /> Исправить текст
											</button>
											<button
												type="button"
												onclick={() => {
													hideRow(x, !x.hidden);
													close();
												}}
												class="inline-flex min-h-9 items-center gap-2.5 rounded-lg px-2 text-left transition-colors hover:bg-raised max-sm:min-h-12 {x.hidden ? 'text-sage' : 'text-rose'}"
											>
												{#if x.hidden}
													<Eye size={15} aria-hidden="true" /> Вернуть фразу
												{:else}
													<EyeOff size={15} aria-hidden="true" /> Скрыть фразу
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
				<div use:inview={{ fn: loadDown, key: end }} class="py-4 text-center text-[12px] text-muted">
					{#if moreErr}Не загрузилось. <button onclick={loadDown} class="link">Повторить</button>{:else}загружаю…{/if}
				</div>
			{:else if items.length}
				<p class="py-5 text-center text-[12px] text-faint">это весь день</p>
			{/if}
		{/if}
	</div>
</div>
