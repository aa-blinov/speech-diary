<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { LoaderCircle, Settings, Sparkles, X } from 'lucide-svelte';
	import SettingsPanel from '#lib/SettingsPanel.svelte';
	import TasksPopover from '#lib/TasksPopover.svelte';
	import DateNav from '#lib/DateNav.svelte';
	import SearchBox from '#lib/SearchBox.svelte';
	import StatusDot from '#lib/StatusDot.svelte';
	import DayStrip from '#lib/DayStrip.svelte';
	import Ruler from '#lib/Ruler.svelte';
	import Feed from '#lib/Feed.svelte';
	import InsightsPanel from '#lib/InsightsPanel.svelte';
	import SearchResults from '#lib/SearchResults.svelte';
	import type { Hit, Item, Jump, State } from '../lib/types';
	import { addDays, dayHash, fmtDay, localToday, parseHash, searchHash, type Route } from '../lib/route';
	import { tzMin } from '../lib/format';

	const PREFS = 'sd.prefs';
	const FETCH_MS = 10000;

	/** A stalled request must never kill the live polling loop. */
	async function getJson(url: string, init?: RequestInit) {
		const c = new AbortController();
		const timer = setTimeout(() => c.abort(), FETCH_MS);
		try {
			const r = await fetch(url, { ...init, signal: c.signal });
			if (!r.ok) throw new Error(String(r.status));
			return await r.json();
		} finally {
			clearTimeout(timer);
		}
	}
	function readPrefs(): { onlyMe: boolean; thr: number; mode: 'phrases' | 'insights' } {
		try {
			const p = JSON.parse(localStorage.getItem(PREFS) ?? '{}');
			return {
				onlyMe: !!p.onlyMe,
				thr: typeof p.thr === 'number' ? p.thr : 0.45,
				mode: p.mode === 'insights' ? 'insights' : 'phrases'
			};
		} catch {
			return { onlyMe: false, thr: 0.45, mode: 'phrases' };
		}
	}
	const prefs = readPrefs();

	let today = $state(localToday());
	let nowHour = $state(new Date().getHours());
	let route = $state<Route>({ view: 'day', day: localToday(), t: null, q: '' });
	let lastDay = $state(localToday());
	let jumpReq = $state<Jump | null>(null);
	let seq = 0;
	let firstLoad = true;
	let cameFromSearch = false;
	let searchScroll = 0;

	let st = $state<State | null>(null);
	let err = $state('');
	let markErr = $state('');
	let onlyMe = $state(prefs.onlyMe);
	let thr = $state(prefs.thr);
	let mode = $state<'phrases' | 'insights'>(prefs.mode);
	let busy = $state<string | null>(null);
	let settingsOpen = $state(false);
	let tabBtns: Record<string, HTMLButtonElement> = {};

	let qInput = $state('');
	let searchBox: SearchBox | undefined = $state();
	let feed: Feed | undefined = $state();
	let hits = $state<Hit[]>([]);
	let hitsTotal = $state(0);
	let hitsStatus = $state<'idle' | 'loading' | 'ok' | 'error'>('idle');
	let hitsQ = '';
	let sGen = 0;
	let searchDays = $state(0);
	let askState = $state<'idle' | 'loading' | 'ok' | 'error'>('idle');
	let askAnswer = $state('');
	let askSources = $state<{ date: string; t: string; text: string }[]>([]);
	let askUsedLlm = $state(false);
	let askErr = $state('');

	const viewDay = $derived(route.view === 'day' ? route.day : lastDay);
	const stDay = $derived(st && st.date === viewDay ? st : null);
	// include the visible count: a late-synced chunk can add an older phrase
	// without changing the newest one, which used to make the live feed stick
	const liveSig = $derived(stDay ? `${stDay.segments}|${stDay.last?.t ?? ''}|${stDay.last?.text ?? ''}` : null);
	const pastDay = $derived(route.view === 'day' && route.day < today);

	function syncRoute() {
		const { route: r, redirect } = parseHash(location.hash);
		if (redirect) history.replaceState(null, '', dayHash(r.day));
		route = r;
		jumpReq = r.view === 'day' && r.t ? { t: r.t, mode: 'exact', n: ++seq } : null;
		if (r.view === 'day') lastDay = r.day;
		// a time deep link or a search hit must land on the phrases, even if
		// the phone was left on the "Итоги" tab
		if (r.view === 'day' && r.t) mode = 'phrases';
		if (r.q) qInput = r.q;
		else qInput = '';
		if (r.view === 'search') cameFromSearch = false;
	}
	syncRoute();

	function navigate(hash: string, replace = false) {
		cameFromSearch = false;
		if (replace) {
			history.replaceState(null, '', hash);
			syncRoute();
		} else {
			location.hash = hash;
		}
	}
	const goDay = (d: string) => navigate(dayHash(d));
	function leaveSearch() {
		qInput = '';
		navigate(dayHash(lastDay));
	}

	function backToResults() {
		if (cameFromSearch) {
			cameFromSearch = false;
			history.back();
		} else {
			navigate(searchHash(route.q));
		}
	}

	// ---- state polling: header status and day numbers only; the feed has its own pages
	async function load() {
		try {
			const p = new URLSearchParams({ tz: String(tzMin()), date: viewDay, feed: '0' });
			const next: State = await getJson('/api/state?' + p);
			const prevToday = today;
			// the diary day follows the phone clock: when the phone crosses
			// midnight before the computer, new phrases land in the next date
			const serverToday = next.today || (next.dates?.length ? next.dates[next.dates.length - 1] : '');
			today = serverToday || localToday();
			const was = st?.rating?.running;
			st = next;
			err = '';
			if (was && !next.rating?.running) feed?.refresh();
			const liveView = route.view === 'day' && !route.q && !route.t;
			if (liveView && today !== prevToday && route.day === prevToday) {
				// phone crossed midnight while this tab followed the live day
				navigate(dayHash(today), true);
			} else if (firstLoad && liveView && route.day === addDays(today, -1)) {
				// a bookmark or restored tab from yesterday opens on the live day
				navigate(dayHash(today), true);
			}
			firstLoad = false;
		} catch {
			err = 'нет связи с сервером; показан последний загруженный день';
		}
	}

	async function enroll(x: Item, negative = false) {
		busy = x.t0;
		const kind = negative ? 'neg' : 'me';
		const prev = x.mark ?? null;
		// same button again removes the mark, the other one switches it
		x.mark = prev === kind ? null : kind;
		try {
			const r = await fetch('/api/enroll', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file: x.file, start: x.t0, end: x.t1, a: x.a, b: x.b, negative })
			});
			if (!r.ok) throw new Error(String(r.status));
			const res = (await r.json()) as { mark?: 'me' | 'neg' | null };
			x.mark = res.mark ?? null;
			markErr = '';
			await load();
		} catch {
			x.mark = prev;
			markErr = negative
				? 'не удалось запомнить чужой голос: фрагмент короткий или сервер не ответил'
				: 'не удалось записать голос: фрагмент короткий или сервер не ответил';
		} finally {
			busy = null;
		}
	}

	// ---- search
	async function runSearch(term: string) {
		const my = ++sGen;
		hitsQ = term;
		hits = [];
		hitsTotal = 0;
		if (term.length < 2) {
			hitsStatus = 'idle';
			return;
		}
		hitsStatus = 'loading';
		try {
			const d = await fetchHits(term, 0);
			if (my !== sGen) return;
			hits = d.hits ?? [];
			hitsTotal = d.total ?? hits.length;
			hitsStatus = 'ok';
		} catch {
			if (my === sGen) hitsStatus = 'error';
		}
	}

	async function moreHits() {
		if (hitsStatus === 'loading' || hits.length >= hitsTotal) return;
		const my = ++sGen;
		hitsStatus = 'loading';
		try {
			const d = await fetchHits(hitsQ, hits.length);
			if (my !== sGen) return;
			hits = [...hits, ...(d.hits ?? [])];
			hitsTotal = d.total ?? hitsTotal;
			hitsStatus = 'ok';
		} catch {
			if (my === sGen) hitsStatus = 'error';
		}
	}

	async function fetchHits(term: string, offset: number) {
		const p = new URLSearchParams({ q: term, offset: String(offset), limit: '50', tz: String(tzMin()) });
		if (searchDays) p.set('days', String(searchDays));
		const r = await fetch('/api/search?' + p);
		if (!r.ok) throw new Error(String(r.status));
		return (await r.json()) as { hits: Hit[]; total: number };
	}

	function setSearchDays(days: number) {
		if (searchDays === days) return;
		searchDays = days;
		if (route.view === 'search') {
			hits = [];
			hitsTotal = 0;
			runSearch(route.q.trim());
		}
	}

	async function askArchive() {
		const term = route.q.trim();
		if (term.length < 2 || askState === 'loading') return;
		askState = 'loading';
		askErr = '';
		askAnswer = '';
		askSources = [];
		try {
			const r = await fetch('/api/ask', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ q: term })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось ответить');
			askAnswer = res.answer || '';
			askSources = res.sources || [];
			askUsedLlm = !!res.usedLlm;
			askState = 'ok';
		} catch (e) {
			askErr = e instanceof Error ? e.message : 'Не удалось ответить';
			askState = 'error';
		}
	}

	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	function onSearchInput() {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => {
			const term = qInput.trim();
			if (term.length >= 2) navigate(searchHash(qInput), route.view === 'search');
			else if (route.view === 'search') {
				// cleared or too short for search: no stale results behind an empty box
				sGen++;
				hits = [];
				hitsTotal = 0;
				hitsStatus = 'idle';
				hitsQ = '';
				navigate(dayHash(lastDay), true);
			}
		}, 450);
	}
	function onSearchSubmit() {
		clearTimeout(searchTimer);
		if (qInput.trim().length >= 2) navigate(searchHash(qInput), route.view === 'search');
		else if (route.view === 'search') leaveSearch();
	}

	$effect(() => {
		if (route.view !== 'search') return;
		const term = route.q.trim();
		untrack(() => {
			if (term !== hitsQ) {
				askState = 'idle';
				askAnswer = '';
				askSources = [];
				askErr = '';
				runSearch(term);
				window.scrollTo(0, 0);
			} else {
				tick().then(() => requestAnimationFrame(() => window.scrollTo(0, searchScroll)));
			}
		});
	});

	function openResult() {
		cameFromSearch = true;
		searchScroll = window.scrollY;
		mode = 'phrases';
	}

	// ---- day
	$effect(() => {
		viewDay;
		untrack(load);
	});

	function jumpHour(h: number) {
		mode = 'phrases';
		jumpReq = { t: `${String(h).padStart(2, '0')}:00:00`, mode: 'hour', n: ++seq };
	}

	$effect(() => {
		localStorage.setItem(PREFS, JSON.stringify({ onlyMe, thr, mode }));
	});
	$effect(() => {
		document.title = (route.view === 'search' ? `Поиск · ` : `${fmtDay(route.day)} · `) + 'Дневник речи';
	});

	function onTabKey(e: KeyboardEvent) {
		if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
		const order = ['phrases', 'insights'] as const;
		const idx = order.indexOf(mode);
		const next = order[(idx + (e.key === 'ArrowRight' ? 1 : order.length - 1)) % order.length];
		e.preventDefault();
		e.stopPropagation();
		mode = next;
		tabBtns[next]?.focus();
	}

	function onKey(e: KeyboardEvent) {
		if (e.ctrlKey || e.metaKey || e.altKey) return;
		const el = e.target as HTMLElement | null;
		const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable);
		if (e.key === 'Escape') {
			if (el && el.tagName === 'INPUT') return; // the search box handles its own Escape
			if (route.view === 'search') leaveSearch();
			return;
		}
		if (typing) return;
		if (e.key === '/' || (e.code === 'Slash' && !e.shiftKey)) {
			e.preventDefault();
			searchBox?.focus();
			return;
		}
		// controls own their arrow keys: a focused tab or button must not
		// change the day behind the user's back
		if (el && el.closest('button, a, [role="tab"], summary, [role="dialog"]')) return;
		if (e.code === 'KeyT') {
			goDay(today);
		} else if (route.view === 'day' && e.key === 'ArrowLeft') {
			goDay(addDays(route.day, -1));
		} else if (route.view === 'day' && e.key === 'ArrowRight' && route.day < today) {
			goDay(addDays(route.day, 1));
		}
	}

	onMount(() => {
		let timer: ReturnType<typeof setTimeout>;
		const poll = async () => {
			nowHour = new Date().getHours();
			try {
				await load();
			} finally {
				// even an aborted/hung poll must schedule the next one
				timer = setTimeout(poll, document.hidden ? 30000 : 5000);
			}
		};
		poll();
		// A sleeping/background tab gets throttled by the browser. Refresh as
		// soon as it wakes, comes back from bfcache, regains focus or the
		// network returns; hidden tabs still poll, just more slowly.
		const onWake = () => {
			if (!document.hidden) load();
		};
		const onDataChanged = () => load();
		window.addEventListener('hashchange', syncRoute);
		window.addEventListener('keydown', onKey);
		window.addEventListener('diary-data-changed', onDataChanged);
		window.addEventListener('focus', onWake);
		window.addEventListener('online', onWake);
		window.addEventListener('pageshow', onWake);
		document.addEventListener('visibilitychange', onWake);
		return () => {
			clearTimeout(timer);
			clearTimeout(searchTimer);
			window.removeEventListener('hashchange', syncRoute);
			window.removeEventListener('keydown', onKey);
			window.removeEventListener('diary-data-changed', onDataChanged);
			window.removeEventListener('focus', onWake);
			window.removeEventListener('online', onWake);
			window.removeEventListener('pageshow', onWake);
			document.removeEventListener('visibilitychange', onWake);
		};
	});
</script>

<div class="min-h-dvh bg-[#070a0e] text-[#f2ecdd] antialiased lg:flex lg:h-dvh lg:flex-col lg:overflow-hidden">
	<nav
		aria-label="Быстрый переход"
		class="sr-only focus-within:not-sr-only focus-within:fixed focus-within:left-2 focus-within:top-2 focus-within:z-50 focus-within:flex focus-within:gap-2 focus-within:rounded focus-within:border focus-within:border-[#26313a] focus-within:bg-[#0b0f13] focus-within:p-1.5"
	>
		<button onclick={() => document.getElementById('feed-col')?.focus()} class="rounded px-3 py-2 text-[12px] text-[#f2ecdd] hover:bg-[#131a20]">к фразам</button>
		<button onclick={() => document.getElementById('insights-col')?.focus()} class="rounded px-3 py-2 text-[12px] text-[#f2ecdd] hover:bg-[#131a20]">к итогам</button>
	</nav>
	<header class="sticky top-0 z-30 border-b border-[#26313a] bg-[#070a0e]/95 backdrop-blur-sm">
		<div class="mx-auto max-w-6xl px-4 sm:px-6">
			<div class="flex h-11 items-center gap-1 sm:h-14 sm:gap-4">
				<h1 class="hidden shrink-0 text-[15px] font-medium tracking-tight sm:block">Дневник речи</h1>
				<DateNav day={viewDay} {today} onpick={goDay} />
				<SearchBox bind:this={searchBox} bind:value={qInput} oninput={onSearchInput} onsubmit={onSearchSubmit} onescape={() => route.view === 'search' && leaveSearch()} />
				<div class="ml-auto flex shrink-0 items-center gap-0.5 sm:ml-0 sm:gap-1">
					<TasksPopover />
					<button
						onclick={() => (settingsOpen = true)}
						aria-label="Настройки итогов"
						title="Настройки структуры и промптов итогов"
						class="grid size-9 place-items-center rounded text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:size-10"
					>
						<Settings size={17} aria-hidden="true" />
					</button>
					<StatusDot {st} {err} onrefresh={load} />
				</div>
			</div>
		</div>
	</header>

	{#if err && !st}
		<div class="border-b border-[#e2674c]/30 bg-[#e2674c]/5 px-4 py-2 text-[12px] text-[#e08a78] sm:px-6">{err}</div>
	{/if}
	{#if markErr}
		<div role="alert" class="flex items-center gap-3 border-b border-[#e2674c]/30 bg-[#e2674c]/10 px-4 py-2 text-[12px] text-[#e08a78] sm:px-6">
			<span class="min-w-0 flex-1">{markErr}</span>
			<button onclick={() => (markErr = '')} aria-label="Скрыть сообщение" class="inline-flex shrink-0 items-center justify-center text-[#f2ecdd] max-sm:min-h-10 max-sm:min-w-10"><X size={16} aria-hidden="true" /></button>
		</div>
	{/if}

	<div class="mx-auto max-w-6xl px-4 sm:px-6 lg:flex lg:min-h-0 lg:flex-1 lg:flex-col">
		{#if route.view === 'search'}
			<div class="py-4 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:overscroll-contain">
				<div class="mb-3 flex flex-wrap items-center gap-2">
					<div class="flex flex-wrap items-center gap-1 text-[11px] text-[#a49e8e]" role="group" aria-label="За какой период искать">
						{#each [[0, 'всё время'], [1, 'сегодня'], [7, '7 дней'], [30, '30 дней']] as [d, label] (d)}
							<button
								type="button"
								onclick={() => setSearchDays(d as number)}
								aria-pressed={searchDays === d}
								class="min-h-8 rounded-full border px-2.5 transition max-sm:min-h-10 {searchDays === d
									? 'border-[#a9bb95]/60 bg-[#a9bb95]/15 text-[#dcebc8]'
									: 'border-[#26313a] text-[#a49e8e] hover:text-[#f2ecdd]'}"
							>
								{label}
							</button>
						{/each}
					</div>
					<button
						type="button"
						onclick={askArchive}
						disabled={askState === 'loading' || route.q.trim().length < 2}
						class="ml-auto inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#a9bb95]/50 px-3 py-1.5 text-[12px] text-[#dcebc8] transition hover:bg-[#a9bb95]/10 disabled:opacity-50 max-sm:min-h-10"
					>
						{#if askState === 'loading'}
							<LoaderCircle size={14} class="animate-spin" aria-hidden="true" /> Думаю…
						{:else}
							<Sparkles size={14} aria-hidden="true" /> Спросить архив
						{/if}
					</button>
				</div>

				{#if askState === 'ok' || askState === 'error'}
					<div class="mb-4 rounded-lg border border-[#26313a] bg-[#0b0f13] px-3 py-3 text-[13px]">
						<div class="flex items-center gap-2 text-[11px] uppercase tracking-[0.12em] text-[#8a8576]">
							<Sparkles size={13} aria-hidden="true" /> Ответ по архиву
							{#if askState === 'ok' && !askUsedLlm}
								<span class="normal-case tracking-normal">· по совпадениям слов</span>
							{/if}
							<button
								type="button"
								onclick={() => (askState = 'idle')}
								aria-label="Скрыть ответ"
								class="ml-auto grid size-7 place-items-center rounded text-[#a49e8e] transition hover:text-[#f2ecdd] max-sm:size-10"
							>
								<X size={14} aria-hidden="true" />
							</button>
						</div>
						{#if askState === 'error'}
							<p role="alert" class="mt-2 text-[12px] text-[#e08a78]">{askErr}</p>
						{:else}
							<p class="mt-2 whitespace-pre-line leading-relaxed text-[#e7dfcf]">{askAnswer}</p>
							{#if askSources.length}
								<div class="mt-3 border-t border-[#26313a] pt-2 text-[11px] text-[#a49e8e]">Источники</div>
								<ul class="mt-1 space-y-1">
									{#each askSources as s (s.date + s.t + s.text)}
										<li class="text-[12px] leading-snug">
											<a href={dayHash(s.date, s.t, '')} class="text-[#bcb6a6] transition hover:text-[#f2ecdd]">
												<span class="font-mono tabular-nums text-[#8a8576]">{s.date} {s.t}</span> — {s.text}
											</a>
										</li>
									{/each}
								</ul>
							{/if}
						{/if}
					</div>
				{/if}

				<SearchResults
					q={route.q}
					{hits}
					total={hitsTotal}
					status={hitsStatus}
					onretry={() => runSearch(route.q.trim())}
					onmore={moreHits}
					onopen={openResult}
				/>
			</div>
		{:else}
			<div class="pt-4">
				<DayStrip st={stDay} />
				<div class="mt-3">
					<Ruler hours={stDay?.hours ?? Array(24).fill(0)} nowHour={route.day === today ? nowHour : null} onpick={jumpHour} />
				</div>
			</div>

			{#if pastDay}
				<div class="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border border-[#d9a441]/35 bg-[#d9a441]/[0.07] px-3 py-2 text-[12px] text-[#e7dfcf]">
					<span>Открыт прошлый день: {fmtDay(route.day)}. Сегодня {fmtDay(today)}.</span>
					<button
						onclick={() => goDay(today)}
						class="ml-auto inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[#d9a441]/50 px-2.5 text-[12px] text-[#f0d9a8] transition hover:bg-[#d9a441]/15 max-sm:min-h-10"
					>
						Открыть сегодня
					</button>
				</div>
			{/if}

			<div class="mt-3 flex gap-5 border-b border-[#26313a] text-[13px] lg:hidden" role="tablist" aria-label="Что показать" onkeydown={onTabKey}>
				{#each [['phrases', 'Фразы'], ['insights', 'Итоги']] as [key, label] (key)}
					<button
						bind:this={tabBtns[key]}
						role="tab"
						aria-selected={mode === key}
						tabindex={mode === key ? 0 : -1}
						onclick={() => (mode = key as 'phrases' | 'insights')}
						class="-mb-px min-h-10 min-w-10 border-b-2 px-1 text-center transition {mode === key ? 'border-[#e2674c] text-[#f2ecdd]' : 'border-transparent text-[#a49e8e] hover:text-[#f2ecdd]'}"
					>
						{label}
					</button>
				{/each}
			</div>

			<main class="grid gap-8 pb-10 pt-1 lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(0,1fr)_340px] lg:grid-rows-[minmax(0,1fr)] lg:gap-10 lg:overflow-hidden lg:pt-3 lg:pb-3">
				<div id="feed-col" tabindex="-1" class="min-w-0 outline-none lg:h-full lg:min-h-0 {mode === 'insights' ? 'max-lg:hidden' : ''}">
					{#if route.q}
						<div class="sticky top-11 z-20 -mx-4 flex items-center gap-3 border-b border-[#26313a] bg-[#070a0e]/95 px-4 py-1.5 text-[12px] text-[#bcb6a6] backdrop-blur-sm sm:top-14 sm:-mx-0 sm:px-0 sm:py-2">
							<span class="min-w-0 truncate">Из поиска «{route.q}»</span>
							<button onclick={backToResults} class="ml-auto shrink-0 text-[#e2674c] underline underline-offset-4 max-sm:min-h-10 max-sm:px-1">назад к результатам</button>
						</div>
					{/if}
					{#key route.day}
						<Feed
							bind:this={feed}
							day={route.day}
							{today}
							q={route.q}
							jump={jumpReq}
							bind:onlyMe
							bind:thr
							{liveSig}
							st={stDay}
							dates={st?.dates ?? []}
							{busy}
							onenroll={enroll}
							ongoday={goDay}
						/>
					{/key}
				</div>
				<aside id="insights-col" tabindex="-1" class="min-w-0 outline-none {mode === 'phrases' ? 'max-lg:hidden' : ''} lg:min-h-0 lg:h-full lg:overflow-y-auto lg:overscroll-contain lg:pr-1">
					<InsightsPanel day={route.day} />
				</aside>
			</main>
		{/if}
	</div>

	{#if settingsOpen}
		<SettingsPanel day={viewDay} onclose={() => (settingsOpen = false)} />
	{/if}
</div>
