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
	let searchActive = $state(false);
	let searchEl: HTMLElement | undefined = $state();
	// desktop shows both columns, so the phone tab semantics do not apply there
	let wide = $state(typeof matchMedia !== 'undefined' && matchMedia('(min-width: 1024px)').matches);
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
				tick().then(() => searchScroller().scrollTo(0, 0));
			} else {
				tick().then(() => requestAnimationFrame(() => searchScroller().scrollTo(0, searchScroll)));
			}
		});
	});

	/** On desktop the results scroll inside their own pane; on small screens the page does. */
	function searchScroller(): Element {
		if (searchEl && getComputedStyle(searchEl).overflowY === 'auto') return searchEl;
		return document.scrollingElement ?? document.documentElement;
	}

	function openResult() {
		cameFromSearch = true;
		searchScroll = searchScroller().scrollTop;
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

	/** Skip links: bring the column on screen (phone shows one at a time) and focus it. */
	async function showCol(which: 'phrases' | 'insights') {
		if (route.view !== 'day') return;
		mode = which;
		await tick();
		document.getElementById(which === 'phrases' ? 'feed-col' : 'insights-col')?.focus();
	}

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
		const mq = matchMedia('(min-width: 1024px)');
		const onWide = () => (wide = mq.matches);
		// addListener: the old Android Chrome on the phone has no addEventListener here
		mq.addListener(onWide);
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
			mq.removeListener(onWide);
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

<div class="min-h-dvh bg-night text-paper lg:flex lg:h-dvh lg:flex-col lg:overflow-hidden">
	<nav
		aria-label="Быстрый переход"
		class="sr-only focus-within:not-sr-only focus-within:fixed focus-within:left-2 focus-within:top-2 focus-within:z-50 focus-within:flex focus-within:gap-1 focus-within:rounded-xl focus-within:border focus-within:border-line focus-within:bg-surface focus-within:p-1.5"
	>
		<button onclick={() => showCol('phrases')} class="btn btn-sm btn-ghost">к фразам</button>
		<button onclick={() => showCol('insights')} class="btn btn-sm btn-ghost">к итогам</button>
	</nav>

	<header class="sticky top-0 z-30 border-b border-line bg-night lg:shrink-0">
		<div class="mx-auto flex h-[52px] max-w-[1360px] items-center gap-1 px-3 sm:gap-3 sm:px-6 lg:h-14 lg:gap-4">
			<h1 class="hidden shrink-0 font-serif text-[18px] font-medium tracking-[-0.01em] text-paper md:block">Дневник речи</h1>
			<div class="min-w-0 {searchActive ? 'max-sm:hidden' : ''}">
				<DateNav day={viewDay} {today} onpick={goDay} />
			</div>
			<div class="flex items-center max-sm:ml-auto sm:min-w-0 sm:flex-1 {searchActive ? 'max-sm:min-w-0 max-sm:flex-1' : 'max-sm:shrink-0'}">
				<SearchBox
					bind:this={searchBox}
					bind:value={qInput}
					bind:active={searchActive}
					pinned={route.view === 'search'}
					oninput={onSearchInput}
					onsubmit={onSearchSubmit}
					onescape={() => route.view === 'search' && leaveSearch()}
				/>
			</div>
			<div class="flex shrink-0 items-center gap-0.5 sm:gap-1.5 {searchActive ? 'max-sm:hidden' : ''}">
				<TasksPopover />
				<button onclick={() => (settingsOpen = true)} aria-label="Настройки итогов" title="Настройки структуры и промптов итогов" class="icon-btn">
					<Settings size={18} aria-hidden="true" />
				</button>
				<StatusDot {st} {err} onrefresh={load} />
			</div>
		</div>
	</header>

	{#if (err && !st) || markErr}
		<div class="mx-auto w-full max-w-[1360px] space-y-2 px-3 pt-3 sm:px-6 lg:shrink-0">
			{#if err && !st}
				<div role="status" class="notice notice-error">{err}</div>
			{/if}
			{#if markErr}
				<div role="alert" class="notice notice-error">
					<span class="min-w-0 flex-1">{markErr}</span>
					<button onclick={() => (markErr = '')} aria-label="Скрыть сообщение" class="icon-btn icon-btn-sm -my-1 -mr-1.5 text-rose"><X size={16} aria-hidden="true" /></button>
				</div>
			{/if}
		</div>
	{/if}

	{#if route.view === 'search'}
		<main bind:this={searchEl} class="lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:overscroll-contain">
			<div class="mx-auto max-w-[1360px] px-4 pb-10 pt-4 sm:px-6">
				<div class="max-w-4xl">
					<div class="mb-4 flex flex-wrap items-center gap-2">
						<div class="no-scrollbar flex items-center gap-1.5 overflow-x-auto max-sm:-mx-4 max-sm:w-screen max-sm:px-4" role="group" aria-label="За какой период искать">
							{#each [[0, 'всё время'], [1, 'сегодня'], [7, '7 дней'], [30, '30 дней']] as [d, label] (d)}
								<button type="button" onclick={() => setSearchDays(d as number)} aria-pressed={searchDays === d} class="chip shrink-0">
									{label}
								</button>
							{/each}
						</div>
						<button
							type="button"
							onclick={askArchive}
							disabled={askState === 'loading' || route.q.trim().length < 2}
							class="btn btn-sage max-sm:w-full sm:ml-auto"
						>
							{#if askState === 'loading'}
								<LoaderCircle size={15} class="animate-spin" aria-hidden="true" /> Думаю…
							{:else}
								<Sparkles size={15} aria-hidden="true" /> Спросить архив
							{/if}
						</button>
					</div>

					{#if askState === 'ok' || askState === 'error'}
						<div class="mb-5 rounded-2xl border border-line bg-surface px-4 py-3.5">
							<div class="flex items-center gap-2 text-[13px] font-medium text-sage">
								<Sparkles size={14} aria-hidden="true" /> Ответ по архиву
								{#if askState === 'ok' && !askUsedLlm}
									<span class="font-normal text-faint">· по совпадениям слов</span>
								{/if}
								<button type="button" onclick={() => (askState = 'idle')} aria-label="Скрыть ответ" class="icon-btn icon-btn-sm -my-1 -mr-2 ml-auto">
									<X size={15} aria-hidden="true" />
								</button>
							</div>
							{#if askState === 'error'}
								<p role="alert" class="mt-2 text-[14px] text-rose">{askErr}</p>
							{:else}
								<p class="mt-2 max-w-[70ch] whitespace-pre-line font-serif text-[16px] leading-[1.65] text-paper">{askAnswer}</p>
								{#if askSources.length}
									<div class="mt-4 border-t border-line-soft pt-3 text-[13px] font-semibold text-muted">Источники</div>
									<ul class="-mx-2 mt-1">
										{#each askSources as s (s.date + s.t + s.text)}
											<li>
												<a href={dayHash(s.date, s.t, '')} class="flex flex-wrap items-baseline gap-x-3 rounded-lg px-2 py-1.5 text-[14px] leading-snug text-paper-2 transition-colors hover:bg-raised hover:text-paper max-sm:py-2.5">
													<span class="shrink-0 text-[12px] tabular-nums text-faint">{s.date} {s.t}</span>
													<span class="min-w-0 flex-1 max-sm:basis-full">{s.text}</span>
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
			</div>
		</main>
	{:else}
		<main class="mx-auto w-full max-w-[1360px] px-4 sm:px-6 lg:grid lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(0,1fr)_400px] lg:grid-rows-[minmax(0,1fr)] lg:gap-7 2xl:grid-cols-[minmax(0,1fr)_440px]">
			<div class="min-w-0 lg:flex lg:min-h-0 lg:flex-col">
				<div class="pt-4 lg:shrink-0">
					<DayStrip st={stDay} />
					<div class="mt-3">
						<Ruler hours={stDay?.hours ?? Array(24).fill(0)} nowHour={route.day === today ? nowHour : null} onpick={jumpHour} />
					</div>
					{#if pastDay}
						<div class="notice notice-warn mt-3 flex-wrap gap-y-2">
							<span class="min-w-0 flex-1">Открыт прошлый день: {fmtDay(route.day)}. Сегодня {fmtDay(today)}.</span>
							<button onclick={() => goDay(today)} class="btn btn-sm border-amber/50 text-[#f0d9a8] hover:bg-amber/15">Открыть сегодня</button>
						</div>
					{/if}
				</div>

				<!-- phone and tablet: one column at a time; desktop shows both, so no switch -->
				<div class="sticky top-[52px] z-20 -mx-4 mt-3 border-b border-line bg-night px-4 py-1.5 sm:-mx-6 sm:px-6 lg:hidden">
					<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1" role="tablist" aria-label="Что показать">
						{#each [['phrases', 'Фразы'], ['insights', 'Итоги']] as [key, label] (key)}
							<button
								bind:this={tabBtns[key]}
								role="tab"
								id="tab-{key}"
								aria-selected={mode === key}
								aria-controls="panel-{key}"
								tabindex={mode === key ? 0 : -1}
								onkeydown={onTabKey}
								onclick={() => (mode = key as 'phrases' | 'insights')}
								class="h-9 rounded-lg text-[14px] font-medium transition-colors {mode === key ? 'bg-raised text-paper shadow-[inset_0_0_0_1px_var(--color-line)]' : 'text-muted hover:text-paper'}"
							>
								{label}
								{#if key === 'phrases' && stDay}<span class="ml-1 text-[12px] font-normal tabular-nums text-faint">{stDay.segments}</span>{/if}
							</button>
						{/each}
					</div>
				</div>

				<div id="panel-phrases" role={wide ? undefined : 'tabpanel'} aria-labelledby={wide ? undefined : 'tab-phrases'} class="min-w-0 lg:flex lg:min-h-0 lg:flex-1 lg:flex-col {mode === 'insights' ? 'max-lg:hidden' : ''}">
					{#if route.q}
						<div class="notice sticky top-[113px] z-10 mt-2 bg-night py-1.5 lg:static lg:shrink-0">
							<span class="min-w-0 flex-1 truncate">Из поиска «{route.q}»</span>
							<button onclick={backToResults} class="link shrink-0 max-sm:py-2">назад к результатам</button>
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
			</div>

			<aside
				id="panel-insights"
				role={wide ? undefined : 'tabpanel'}
				aria-labelledby={wide ? undefined : 'tab-insights'}
				class="min-w-0 lg:my-4 lg:min-h-0 lg:overflow-hidden lg:rounded-2xl lg:border lg:border-line-soft lg:bg-surface {mode === 'phrases' ? 'max-lg:hidden' : ''}"
			>
				<InsightsPanel day={route.day} />
			</aside>
		</main>
	{/if}

	{#if settingsOpen}
		<SettingsPanel day={viewDay} onclose={() => (settingsOpen = false)} />
	{/if}
</div>
