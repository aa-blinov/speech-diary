<script lang="ts">
	import { onMount } from 'svelte';
	import { Switch } from 'bits-ui';
	import { RefreshCw } from 'lucide-svelte';

	type Item = {
		t: string; text: string; sim: number | null; file: string; t0: string; t1: string;
		a: number | null; b: number | null;
	};
	type State = {
		date: string; dates: string[]; hours: number[]; totalSec: number; segments: number;
		feed: Item[]; profile: boolean;
		last: { t: string; text: string } | null;
		phone: { chunks: number; lastAge: number | null; synced: boolean | null; beatAge: number | null; beatSrc: string | null; chunkAge: number | null; chunkLen: number };
		pipeline: { done: number; pending: number; lastRun: number | null; tail: string[] };
		diskFreeGB: number | null;
		rating?: { running: boolean; done: number; total: number; at: number } | null;
		profanity?: {
			total: number;
			classes: { key: string; label: string; examples: string; count: number }[];
			legend: { key: string; label: string; examples: string }[];
		} | null;
	};
	type Insights = {
		status: 'none' | 'running' | 'ok' | 'error' | 'empty';
		date: string;
		model?: string | null;
		at?: number;
		data?: {
			summary: string;
			topics: string[];
			tasks: string[];
			promises: string[];
			decisions: string[];
			ideas: string[];
		} | null;
		errors?: { status?: number; body?: string; error?: string }[];
	};

	let st = $state<State | null>(null);
	let insData = $state<Insights | null>(null);
	let date = $state('');
	let onlyMe = $state(false);
	let thr = $state(0.45);
	let busy = $state<string | null>(null);
	let err = $state('');

	const baseFeed = $derived((st?.feed ?? []).filter((x) => /[\p{L}\p{N}]/u.test(x.text)));
	const nowItem = $derived(baseFeed[0] ?? null);
	const nowKey = $derived(nowItem ? nowItem.t0 + nowItem.text : '');
	const feed = $derived(
		baseFeed
			.filter((x) => x.t0 + x.text !== nowKey)
			.filter((x) => !onlyMe || (x.sim !== null && x.sim >= thr))
	);
	const maxHour = $derived(Math.max(...(st?.hours ?? [1]), 1));
	const nowHour = new Date().getHours();

	function plural(n: number, one: string, few: string, many: string) {
		const m10 = n % 10;
		const m100 = n % 100;
		if (m10 === 1 && m100 !== 11) return one;
		if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
		return many;
	}
	function fmtDur(s: number) {
		const h = Math.floor(s / 3600);
		const m = Math.round((s % 3600) / 60);
		return h ? `${h} ч ${m} мин` : `${m} мин`;
	}
	function ago(s: number | null) {
		if (s == null) return '—';
		if (s < 60) return `${Math.round(s)} с`;
		if (s < 3600) return `${Math.round(s / 60)} мин`;
		return `${(s / 3600).toFixed(1)} ч`;
	}
	const beat = $derived(st?.phone.beatAge ?? null);
	const beatLive = $derived(beat != null && beat < (st?.phone.beatSrc === 'file' ? 90 : 32));
	const live = $derived(beatLive || (st?.phone.lastAge != null && st.phone.lastAge < 420));
	const warn = $derived(!live && ((beat != null && beat < 900) || (st?.phone.lastAge != null && st.phone.lastAge < 1800)));
	function clock(s: number) {
		const m = Math.floor(s / 60);
		const sec = Math.floor(s % 60);
		return `${m}:${String(sec).padStart(2, '0')}`;
	}

	async function load() {
		try {
			const q = new URLSearchParams({ tz: String(-new Date().getTimezoneOffset()) });
			if (date) q.set('date', date);
			const r = await fetch('/api/state?' + q);
			if (!r.ok) throw new Error(String(r.status));
			st = await r.json();
			if (!date) date = st!.date;
			err = '';
		} catch {
			err = 'нет связи с сервером';
		}
	}

	async function enroll(x: Item) {
		busy = x.t0;
		try {
			const r = await fetch('/api/enroll', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file: x.file, start: x.t0, end: x.t1, a: x.a, b: x.b })
			});
			if (!r.ok) throw new Error(String(r.status));
			err = '';
			await load();
		} catch {
			err = 'не удалось записать голос: фрагмент короткий или сервер не ответил';
		} finally {
			busy = null;
		}
	}

	async function loadInsights() {
		try {
			const r = await fetch('/api/insights?date=' + encodeURIComponent(date));
			insData = await r.json();
		} catch {
			insData = null;
		}
	}

	async function buildInsights(force = false) {
		insData = { status: 'running', date };
		try {
			await fetch('/api/insights', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ date, force })
			});
		} catch {
			insData = null;
		}
	}

	function insError(d: Insights) {
		const e = d.errors?.[0];
		if (e?.status === 401) return 'ключ OpenCode Go не принят — вставь свежий в config.local.json';
		if (e?.status === 403) return 'ключ OpenCode Go отклонён';
		if (e?.status === 429) return 'free-модели заняты, попробуй позже';
		return 'не получилось собрать итоги';
	}

	function insGroups() {
		const d = insData?.data;
		if (!d) return [];
		return [
			{ label: 'задачи', items: d.tasks ?? [] },
			{ label: 'обещания', items: d.promises ?? [] },
			{ label: 'решения', items: d.decisions ?? [] },
			{ label: 'идеи', items: d.ideas ?? [] }
		];
	}

	async function changeDate() {
		insData = null;
		await load();
		await loadInsights();
	}

	onMount(() => {
		load().then(loadInsights);
		const id = setInterval(load, 2000);
		const ins = setInterval(loadInsights, 30000);
		return () => {
			clearInterval(id);
			clearInterval(ins);
		};
	});
</script>

<div class="min-h-dvh bg-[#070a0e] text-[#f2ecdd] antialiased">
	<header class="sticky top-0 z-20 border-b border-[#26313a] bg-[#070a0e]/95 backdrop-blur-sm">
		<div class="mx-auto max-w-6xl px-4 sm:px-6">
			<div class="flex h-14 items-center gap-3">
				<h1 class="text-[15px] font-medium tracking-tight">Дневник речи</h1>
				<div class="ml-auto flex items-center gap-2">
					<select
						bind:value={date}
						onchange={changeDate}
						class="h-8 rounded-md border border-[#26313a] bg-transparent px-2 text-[12px] text-[#f2ecdd] outline-none focus:border-[#e2674c]"
					>
						{#each st?.dates ?? [] as d}<option class="bg-[#0d1216]" value={d}>{d}</option>{/each}
					</select>
					<button
						onclick={load}
						class="grid size-8 place-items-center rounded-md border border-transparent text-[#bcb6a6] transition hover:border-[#26313a] hover:text-[#f2ecdd]"
						aria-label="Обновить"
					>
						<RefreshCw size={15} />
					</button>
				</div>
			</div>

<!-- one conditions line instead of a row of badges -->
			<div class="conds flex flex-wrap items-center gap-x-4 gap-y-1 pb-3 text-[12px] text-[#bcb6a6] sm:gap-x-0">
				<span>
					<span
						class="size-1.5 rounded-full {live ? 'bg-[#e2674c]' : warn ? 'bg-[#d9a441]' : 'bg-[#5b5446]'}"
						class:animate-pulse={live}
					></span>
					{#if live}
						<span class="text-[#f2ecdd]">пишет</span>
						{#if st?.phone.chunkAge != null}
							{@const len = st.phone.chunkLen || 60}
							<span class="tabular-nums">
								{st.phone.chunkAge < len ? `${clock(st.phone.chunkAge)} / ${clock(len)}` : 'кусок закрывается'}
							</span>
						{/if}
					{:else}
						<span class="text-[#f2ecdd]">{warn ? 'молчит' : 'не на связи'}</span>
						<span class="tabular-nums">{ago(beat ?? st?.phone.lastAge ?? null)}</span>
					{/if}
				</span>
				<span>{st?.phone.synced ? 'синхронизировано' : 'нет синхронизации'}</span>
				<span>очередь {st?.pipeline.pending ?? 0}</span>
				<span>{st?.segments ?? 0} {plural(st?.segments ?? 0, 'фраза', 'фразы', 'фраз')}</span>
				<span>{fmtDur(st?.totalSec ?? 0)} речи</span>
			</div>
		</div>
	</header>

	{#if err}
		<div class="border-b border-[#e2674c]/30 bg-[#e2674c]/5 px-4 py-2 text-[12px] text-[#e08a78] sm:px-6">
			{err}
		</div>
	{/if}

	<main class="mx-auto grid max-w-6xl gap-8 px-4 py-5 sm:px-6 lg:grid-cols-[minmax(0,1fr)_300px] lg:gap-10">
<!-- feed -->
		<section class="min-w-0">
<!-- latest phrase, full width -->
			{#if nowItem}
				<div class="border-b border-[#26313a] pb-4">
					<div class="flex items-center gap-3">
						<span class="font-mono text-[12px] tabular-nums text-[#e2674c]">{nowItem.t}</span>
						<div class="ml-auto flex items-center gap-3">
							<span
								class="font-mono text-[11px] tabular-nums {nowItem.sim !== null && nowItem.sim >= thr
									? 'text-[#a9bb95]'
									: 'text-[#a49e8e]'}"
							>
								{nowItem.sim !== null ? nowItem.sim.toFixed(2) : ''}
							</span>
							<button
								onclick={() => enroll(nowItem)}
								disabled={busy === nowItem.t0}
								aria-label="Отметить как мой голос"
								class="rounded px-1.5 py-0.5 text-[11px] text-[#bcb6a6] transition hover:text-[#cfe0b8] focus-visible:text-[#cfe0b8] disabled:opacity-50 max-sm:min-h-9 max-sm:px-2.5 max-sm:text-[12px]"
							>
								{busy === nowItem.t0 ? '…' : 'это я'}
							</button>
						</div>
					</div>
					<p class="mt-1.5 max-w-[62ch] text-[19px] leading-snug text-[#f8f2e6] sm:text-[22px]">
						{nowItem.text}
					</p>
				</div>
			{/if}

<!-- day insights -->
			<div class="border-b border-[#26313a] py-3 text-[12px]">
				{#if !insData || insData.status === 'none'}
					<span class="inline-flex items-baseline gap-3">
						<button
							onclick={buildInsights}
							class="text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd]"
						>
							собрать итоги дня
						</button>
						<span class="text-[11px] text-[#6f7768]">обычно раз в 6 часов</span>
					</span>
				{:else if insData.status === 'running'}
					<span class="inline-flex items-center gap-2 text-[#a9bb95]">
						<span class="size-1.5 animate-pulse rounded-full bg-[#a9bb95]"></span>
						собираю итоги…
					</span>
				{:else if insData.status === 'empty'}
					<span class="text-[#a49e8e]">за день мало речи для итогов</span>
				{:else if insData.status === 'error'}
					<span class="text-[#e0a08a]">{insError(insData)}</span>
					<button onclick={() => buildInsights(true)} class="ml-3 text-[#bcb6a6] underline-offset-2 hover:underline">
						повторить
					</button>
				{:else if insData.data}
					<div class="flex items-baseline gap-3">
						<span class="text-[11px] text-[#a49e8e]">итоги</span>
						<span class="text-[11px] text-[#6f7768]">{insData.model ?? ''}</span>
						<button
							onclick={() => buildInsights(true)}
							class="ml-auto text-[11px] text-[#bcb6a6] transition hover:text-[#f2ecdd]"
							aria-label="Пересобрать итоги"
						>
							обновить
						</button>
					</div>
					<p class="mt-1.5 max-w-[70ch] text-[13px] leading-relaxed text-[#e7dfcf]">
						{insData.data.summary}
					</p>
					{#if insData.data.topics?.length}
						<p class="mt-2 text-[11px] text-[#a49e8e]">{insData.data.topics.join(' · ')}</p>
					{/if}
					<details class="mt-2">
						<summary class="cursor-pointer select-none text-[11px] text-[#a49e8e] hover:text-[#bcb6a6]">
							что выписал
						</summary>
						<div class="mt-2 grid gap-3 sm:grid-cols-2">
							{#each insGroups() as g (g.label)}
								{#if g.items.length}
									<div>
										<div class="text-[10px] uppercase tracking-[0.12em] text-[#6f7768]">{g.label}</div>
										<ul class="mt-1 space-y-1">
											{#each g.items as it (it)}
												<li class="text-[12px] leading-snug text-[#e7dfcf]">{it}</li>
											{/each}
										</ul>
									</div>
								{/if}
							{/each}
						</div>
					</details>
				{/if}
			</div>

<!-- filters -->
			<div class="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-[#26313a] py-2.5">
				<label class="flex cursor-pointer items-center gap-2 text-[12px] text-[#bcb6a6]">
					<Switch.Root
						bind:checked={onlyMe}
						class="relative h-5 w-9 shrink-0 rounded-full border border-[#2a343d] bg-[#131a20] transition-colors data-[state=checked]:border-[#a9bb95]/60 data-[state=checked]:bg-[#a9bb95]/30"
					>
						<Switch.Thumb
							class="block size-3.5 translate-x-[3px] rounded-full bg-[#5b5446] transition-transform data-[state=checked]:translate-x-[21px] data-[state=checked]:bg-[#cfe0b8]"
						/>
					</Switch.Root>
					только мой голос
				</label>

				<label class="flex items-center gap-2 text-[12px] text-[#bcb6a6]">
					порог
					<input
						type="range"
						min="0.2"
						max="0.9"
						step="0.05"
						bind:value={thr}
						class="h-1 w-24 cursor-pointer appearance-none rounded-full bg-[#242e36] accent-[#a9bb95]"
					/>
					<span class="w-8 font-mono tabular-nums">{thr.toFixed(2)}</span>
				</label>

				<span class="text-[11px] sm:ml-auto {st?.profile ? 'text-[#a9bb95]' : 'text-[#bcb6a6]'}">
					{#if st?.rating?.running}
						считаю близость {st.rating.done}/{st.rating.total}
					{:else if st?.profile}
						профиль голоса есть
					{:else}
						профиль не задан
					{/if}
				</span>
			</div>

<!-- rows -->
			{#if feed.length === 0}
				<p class="py-10 text-center text-[13px] text-[#bcb6a6]">
					{onlyMe
						? 'Нет размеченных фраз. Выключи фильтр и нажми «это я» на своей фразе.'
						: 'записей за этот день нет'}
				</p>
			{:else}
				<div class="lg:max-h-[calc(100dvh-250px)] lg:overflow-y-auto lg:pr-2"><ul class="divide-y divide-[#1e272f]">
					{#each feed as x, i (x.t0 + x.text)}
						{@const me = x.sim !== null && x.sim >= thr}
						<li
							class="group flex items-baseline gap-3 py-2.5 transition-colors hover:bg-[#0d1216] sm:gap-4 sm:py-2 {me ? 'bg-[#a9bb95]/[0.04]' : ''}"
						>
							<span class="w-[52px] shrink-0 font-mono text-[11px] tabular-nums text-[#bcb6a6] sm:w-[58px] sm:text-[12px]">
								{x.t}
							</span>
							<p class="min-w-0 max-w-[68ch] flex-1 text-[14px] leading-relaxed text-[#f2ecdd] sm:text-[15px]">
								{x.text || '…'}
							</p>
							<span class="w-8 shrink-0 text-right font-mono text-[11px] tabular-nums {me ? 'text-[#a9bb95]' : 'text-[#a49e8e]'}">
								{x.sim !== null ? x.sim.toFixed(2) : '—'}
							</span>
							<button
								onclick={() => enroll(x)}
								disabled={busy === x.t0}
								aria-label="Отметить как мой голос"
								class="shrink-0 rounded px-1.5 py-0.5 text-[11px] text-[#bcb6a6] transition hover:text-[#cfe0b8] focus-visible:text-[#cfe0b8] disabled:opacity-50 max-sm:min-h-9 max-sm:px-2.5 max-sm:text-[12px]"
							>
								{busy === x.t0 ? '…' : 'это я'}
							</button>
						</li>
					{/each}
				</ul></div>
			{/if}
		</section>

<!-- day summary -->
		<aside class="min-w-0 border-t border-[#26313a] pt-5 lg:sticky lg:top-[92px] lg:self-start lg:border-0 lg:pt-0">
			<dl class="grid grid-cols-2 gap-x-4 gap-y-3 text-[12px] lg:grid-cols-1">
				<div>
					<dt class="text-[#bcb6a6]">речь за день</dt>
					<dd class="mt-0.5 text-[17px] text-[#f2ecdd]">{fmtDur(st?.totalSec ?? 0)}</dd>
				</div>
				<div>
					<dt class="text-[#bcb6a6]">кусков в архиве</dt>
					<dd class="mt-0.5 text-[17px] text-[#f2ecdd]">{st?.phone.chunks ?? 0}</dd>
				</div>
			</dl>

			{#if st?.profanity && st.profanity.total > 0}
				<div class="mt-6">
					<div class="flex items-baseline justify-between border-b border-[#26313a] pb-2">
						<span class="text-[12px] text-[#bcb6a6]">мат</span>
						<span class="text-[17px] tabular-nums text-[#f2ecdd]">{st.profanity.total}</span>
					</div>
					<ul class="mt-2 space-y-1 text-[12px]">
						{#each st.profanity.classes as c (c.key)}
							<li class="flex items-baseline justify-between gap-3" title="{c.label}: {c.examples}">
								<span class="text-[#bcb6a6]">{c.label}</span>
								<span class="font-mono tabular-nums text-[#f2ecdd]">{c.count}</span>
							</li>
						{/each}
					</ul>
					<details class="mt-2 text-[11px] text-[#a49e8e]">
						<summary class="cursor-pointer select-none hover:text-[#bcb6a6]">что считается</summary>
						<ul class="mt-2 space-y-1.5">
							{#each st.profanity.legend as c (c.key)}
								<li class="leading-snug">
									<span class="text-[#bcb6a6]">{c.label}</span>
									<span> — {c.examples}</span>
								</li>
							{/each}
						</ul>
					</details>
				</div>
			{/if}

<!-- 24-hour ruler -->
			<div class="mt-6">
				<div class="mb-2 flex items-baseline justify-between text-[11px] text-[#bcb6a6]">
					<span>активность</span>
					<span>00—24</span>
				</div>
				<div class="flex h-16 items-end gap-[2px]">
					{#each st?.hours ?? Array(24).fill(0) as s, h}
						<div
							class="flex-1 rounded-t-[1px] {s > 0 ? 'bg-[#e2674c]/75' : 'bg-[#1e272f]'} {h === nowHour ? 'bg-[#e2674c]' : ''}"
							style="height: {Math.max(2, (s / maxHour) * 100)}%"
							title="{h}:00 — {Math.round(s / 60)} мин"
						></div>
					{/each}
				</div>
				<div class="mt-1 flex justify-between font-mono text-[9px] text-[#a49e8e]">
					<span>00</span><span>06</span><span>12</span><span>18</span><span>24</span>
				</div>
			</div>

<!-- pipeline log -->
			<details class="mt-6 text-[11px] text-[#bcb6a6]">
				<summary class="cursor-pointer select-none hover:text-[#bcb6a6]">журнал обработки</summary>
				<pre class="mt-2 max-h-40 overflow-auto whitespace-pre-wrap font-mono leading-relaxed text-[#8a8576]">{(st?.pipeline.tail ?? []).join('\n')}</pre>
			</details>

			<p class="mt-6 text-[11px] leading-relaxed text-[#a49e8e]">
				звук и текст остаются на твоих устройствах
			</p>
		</aside>
	</main>
</div>

<style>
/* separators stay attached to their label and never trail a line */
	.conds > span {
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
	}
	@media (min-width: 640px) {
		.conds > span + span::before {
			content: '';
			flex: none;
			width: 1px;
			height: 12px;
			margin: 0 1.25rem;
			background: #26313a;
		}
	}
</style>










