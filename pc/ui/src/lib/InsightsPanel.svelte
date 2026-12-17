<script lang="ts">
	import { onMount } from 'svelte';
	import { CalendarDays, Check, ChevronRight, LoaderCircle } from 'lucide-svelte';
	import type { Build, Insights } from './types';
	import { hhmmss } from './format';

	type Field = {
		key: string;
		label: string;
		kind: 'list' | 'text' | 'mood';
		hint?: string;
		max?: number;
		enabled?: boolean;
		place?: 'main' | 'extra';
		checkboxes?: boolean;
	};

	// used only until /api/settings has answered (and if it ever fails)
	const FALLBACK_FIELDS: Field[] = [
		{ key: 'summary', label: 'Сводка', kind: 'text', place: 'main', enabled: true },
		{ key: 'topics', label: 'Темы', kind: 'list', place: 'main', enabled: true },
		{ key: 'mood', label: 'Настроение', kind: 'mood', place: 'main', enabled: true },
		{ key: 'quote', label: 'Цитата дня', kind: 'text', place: 'main', enabled: true },
		{ key: 'tasks', label: 'Задачи', kind: 'list', place: 'main', enabled: true, checkboxes: true },
		{ key: 'promises', label: 'Обещания', kind: 'list', place: 'main', enabled: true },
		{ key: 'decisions', label: 'Решения', kind: 'list', place: 'main', enabled: true },
		{ key: 'ideas', label: 'Идеи', kind: 'list', place: 'main', enabled: true },
		{ key: 'curious', label: 'Необычное', kind: 'list', place: 'main', enabled: true },
		{ key: 'people', label: 'Люди', kind: 'list', place: 'extra', enabled: true },
		{ key: 'places', label: 'Места', kind: 'list', place: 'extra', enabled: true },
		{ key: 'money', label: 'Деньги', kind: 'list', place: 'extra', enabled: true },
		{ key: 'health', label: 'Здоровье', kind: 'list', place: 'extra', enabled: true },
		{ key: 'open', label: 'Открытые вопросы', kind: 'list', place: 'extra', enabled: true }
	];

	let { day }: { day: string } = $props();

	let ins = $state<Insights | null>(null);
	let builds = $state<Build[]>([]);
	let versions = $state<{ id: number; at: number; model: string | null; data: any; kind?: string | null; covered?: number }[]>([]);
	let fieldsCfg = $state<Field[]>([]);
	let viewId = $state<number | null>(null);
	let tasksDone = $state<Record<string, boolean>>({});
	let loaded = $state(false);
	let loadErr = $state(false);
	let gen = 0;
	let reviewDays = $state(0);
	let review = $state<any>(null);
	let reviewLoading = $state(false);
	let reviewErr = $state('');

	async function load() {
		const my = ++gen;
		const date = encodeURIComponent(day);
		try {
			const [i, b, t, v] = await Promise.all([
				fetch('/api/insights?date=' + date).then((r) => r.json()),
				fetch('/api/builds?date=' + date).then((r) => r.json()),
				fetch('/api/tasks?date=' + date).then((r) => r.json()),
				fetch('/api/versions?date=' + date).then((r) => r.json())
			]);
			if (my !== gen) return;
			ins = i;
			builds = b.builds ?? [];
			tasksDone = t.tasks ?? {};
			versions = v.versions ?? [];
			if (viewId != null && !versions.some((x) => x.id === viewId)) viewId = null;
			loadErr = false;
		} catch {
			// keep what is already shown; with nothing shown, say so instead of "итогов нет"
			if (my === gen) loadErr = true;
		} finally {
			if (my === gen) loaded = true;
		}
	}

	async function loadFields() {
		try {
			const r = await fetch('/api/settings');
			if (!r.ok) return;
			const d = await r.json();
			if (Array.isArray(d?.config?.fields)) fieldsCfg = d.config.fields;
		} catch {
			/* keep the fallback structure */
		}
	}

	async function loadReview(days: number) {
		reviewDays = days;
		reviewLoading = true;
		reviewErr = '';
		try {
			const r = await fetch('/api/review?days=' + days + '&end=' + encodeURIComponent(day));
			if (!r.ok) throw new Error(String(r.status));
			review = await r.json();
		} catch {
			reviewErr = 'Не удалось собрать обзор';
			review = null;
		} finally {
			reviewLoading = false;
		}
	}

	function closeReview() {
		reviewDays = 0;
		review = null;
		reviewErr = '';
	}

	function onSettingsChanged(e: Event) {
		const detail = (e as CustomEvent).detail ?? {};
		loadFields();
		if (detail.rebuild) {
			viewId = null;
			// the settings dialog waited for the worker to start; if it did not,
			// load() simply shows the actual state
			setTimeout(load, 300);
		}
	}

	$effect(() => {
		day;
		ins = null;
		builds = [];
		versions = [];
		viewId = null;
		tasksDone = {};
		loaded = false;
		loadErr = false;
		reviewDays = 0;
		review = null;
		reviewErr = '';
		load();
	});

	onMount(() => {
		loadFields();
		window.addEventListener('diary-settings-changed', onSettingsChanged);
		const onTasks = () => load();
		window.addEventListener('diary-tasks-changed', onTasks);
		const id = setInterval(() => {
			if (ins?.status === 'running') load();
		}, 5000);
		return () => {
			clearInterval(id);
			window.removeEventListener('diary-settings-changed', onSettingsChanged);
			window.removeEventListener('diary-tasks-changed', onTasks);
		};
	});

	async function build(force = true, full = false) {
		const date = day;
		viewId = null;
		ins = { status: 'running', date, data: ins?.data };
		try {
			await fetch('/api/insights', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ date, force, full })
			});
			setTimeout(load, 1200);
		} catch {
			load();
		}
	}

	async function toggleTask(text: string) {
		const date = day;
		const done = !tasksDone[text];
		tasksDone = { ...tasksDone, [text]: done };
		try {
			const r = await fetch('/api/tasks', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ date, text, done })
			});
			if (!r.ok) throw new Error();
		} catch {
			if (date === day) tasksDone = { ...tasksDone, [text]: !done };
		}
	}

	function insError(d: Insights) {
		const e = d.errors?.[0];
		if (e?.status === 401) return 'Не собралось: ключ OpenCode Go не принят — вставь свежий в config.local.json';
		if (e?.status === 403) return 'Не собралось: ключ OpenCode Go отклонён';
		if (e?.status === 429) return 'Не собралось: free-модели заняты. Попробовать позже';
		return 'Не получилось собрать итоги';
	}

	function buildDur(b: Build) {
		if (!b.finished) return '—';
		const s = Math.round(b.finished - b.started);
		return s < 60 ? `${s} с` : `${Math.floor(s / 60)} мин ${s % 60} с`;
	}

	const data = $derived.by((): Record<string, any> | null => {
		if (viewId != null) {
			const v = versions.find((x) => x.id === viewId);
			if (v?.data) return v.data;
		}
		return (ins?.data as Record<string, any> | null) ?? null;
	});
	const latestId = $derived(versions[0]?.id ?? null);
	const selectedVersion = $derived(viewId != null ? versions.find((v) => v.id === viewId) ?? null : null);
	const viewingOld = $derived(viewId != null && viewId !== latestId && versions.some((v) => v.id === viewId));
	const meta = $derived(
		selectedVersion
			? { at: selectedVersion.at, model: selectedVersion.model }
			: { at: ins?.at ?? null, model: ins?.model ?? null }
	);
	const running = $derived(ins?.status === 'running');

	const activeFields = $derived(
		(fieldsCfg.length ? fieldsCfg : FALLBACK_FIELDS).filter((f) => f.enabled !== false)
	);
	const mainFields = $derived(activeFields.filter((f) => f.place !== 'extra'));
	const extraFields = $derived(activeFields.filter((f) => f.place === 'extra'));

	function hasValue(f: Field, d: Record<string, any> | null): boolean {
		if (!d) return false;
		const v = d[f.key];
		if (f.kind === 'list') return Array.isArray(v) && v.length > 0;
		if (f.kind === 'mood') return !!(v && (v.label || v.energy));
		return typeof v === 'string' && v.trim().length > 0;
	}

	const extraVisible = $derived(extraFields.filter((f) => hasValue(f, data)));
	const extraSummary = $derived('прочее: ' + extraVisible.map((f) => f.label.toLowerCase()).join(', '));

	function pickVersion(id: number) {
		// selecting the newest version is the same as "latest": no viewId needed
		viewId = id === latestId ? null : id;
	}

	function isPicked(id: number) {
		return viewId === null ? id === latestId : viewId === id;
	}
</script>

{#snippet heading(label: string)}
	<h3 class="text-[13px] font-semibold text-muted first-letter:uppercase">{label}</h3>
{/snippet}

<section aria-label="Итоги дня" class="min-w-0 lg:flex lg:h-full lg:min-h-0 lg:flex-col">
	<div class="flex min-h-12 items-center gap-1.5 border-b border-line py-1.5 lg:shrink-0 lg:px-5">
		<h2 class="font-serif text-[17px] font-medium text-paper max-lg:sr-only">Итоги дня</h2>
		{#if reviewDays}
			<button onclick={closeReview} class="btn btn-sm btn-ghost max-lg:-ml-2 lg:ml-auto">← к дню</button>
		{:else}
			<button onclick={() => loadReview(7)} title="Сводка за 7 дней по собранным итогам" class="btn btn-sm btn-ghost max-lg:-ml-2 lg:ml-auto">
				<CalendarDays size={14} aria-hidden="true" /> обзор
			</button>
		{/if}
		{#if !reviewDays && (data || running)}
			<div class="flex items-center gap-1.5 max-lg:ml-auto">
				<button onclick={() => build(true, true)} disabled={running} class="btn btn-sm btn-ghost" title="Пересобрать день с начала, без опоры на прошлую версию">
					с нуля
				</button>
				<button onclick={() => build(true, false)} disabled={running} class="btn btn-sm btn-outline" title="Дополнить прошлую сводку новыми фразами, не перечитывая день заново">
					пересобрать
				</button>
			</div>
		{/if}
	</div>

	<div id="insights-col" tabindex="-1" class="pb-10 pt-3 outline-none lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:overscroll-contain lg:px-5 lg:pb-6 lg:pt-4">
	{#if reviewDays}
		<div class="flex flex-wrap items-center gap-1.5 text-[13px] text-muted">
			<span class="mr-1">за</span>
			<button onclick={() => loadReview(7)} aria-pressed={reviewDays === 7} class="chip">7 дней</button>
			<button onclick={() => loadReview(30)} aria-pressed={reviewDays === 30} class="chip">30 дней</button>
		</div>
		{#if reviewLoading}
			<p class="mt-4 inline-flex items-center gap-2 text-[13px] text-sage">
				<LoaderCircle size={15} class="animate-spin" aria-hidden="true" /> Собираю обзор…
			</p>
		{:else if reviewErr}
			<p role="alert" class="notice notice-error mt-4">{reviewErr}</p>
		{:else if review}
			{#if !review.dates?.length}
				<p class="mt-4 text-[14px] text-muted">За этот период ещё нет собранных итогов.</p>
			{:else}
				<p class="mt-3 text-[12px] tabular-nums text-faint">
					{review.from.slice(8)}.{review.from.slice(5, 7)} — {review.to.slice(8)}.{review.to.slice(5, 7)} · дней с итогами: {review.dates.length}
				</p>
				{#if review.mood?.top?.length || review.mood?.energyAvg != null}
					<div class="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[13px] text-muted">
						{#if review.mood?.top?.[0]}
							<span>настроение: <span class="text-paper">{review.mood.top[0].text}</span></span>
						{/if}
						{#if review.mood?.energyAvg != null}
							<span>энергия: <span class="tabular-nums text-paper">{review.mood.energyAvg}/5</span></span>
						{/if}
					</div>
				{/if}
				{#if review.tasks?.total}
					<div class="mt-6">
						<div class="flex items-baseline justify-between gap-3">
							{@render heading('задачи')}
							<span class="text-[12px] tabular-nums text-faint">сделано {review.tasks.done} из {review.tasks.total}</span>
						</div>
						{#if review.tasks.open?.length}
							<ul class="dots mt-2 space-y-1.5">
								{#each review.tasks.open as t (t.text + t.date)}
									<li class="flex items-baseline gap-2 text-[14px] leading-snug text-paper-2">
										<span class="min-w-0 flex-1">{t.text}</span>
										<span class="shrink-0 text-[12px] tabular-nums text-faint">{t.date.slice(8)}.{t.date.slice(5, 7)}</span>
									</li>
								{/each}
							</ul>
						{/if}
					</div>
				{/if}
				{#each [['темы', review.topics], ['люди', review.people], ['места', review.places], ['деньги', review.money], ['здоровье', review.health], ['обещания', review.promises], ['открытые вопросы', review.open], ['необычное', review.curious]] as g (g[0])}
					{#if g[1]?.length}
						<div class="mt-6">
							{@render heading(g[0])}
							<ul class="dots mt-2 space-y-1.5">
								{#each g[1] as it (it.text)}
									<li class="flex items-baseline gap-2 text-[14px] leading-snug text-paper-2">
										<span class="min-w-0 flex-1">{it.text}</span>
										{#if it.count > 1}
											<span class="shrink-0 rounded-full bg-raised px-2 py-0.5 text-[11px] tabular-nums text-muted">{it.count} дн.</span>
										{/if}
									</li>
								{/each}
							</ul>
						</div>
					{/if}
				{/each}
			{/if}
		{/if}
	{:else}
	{#if versions.length > 0}
		<div class="no-scrollbar flex items-center gap-1.5 overflow-x-auto text-[12px] text-faint max-lg:-mx-4 max-lg:px-4 sm:flex-wrap">
			<span class="mr-0.5 shrink-0">версии</span>
			{#each versions as v (v.id)}
				<button
					onclick={() => pickVersion(v.id)}
					title={v.kind === 'full' ? 'полная сборка' : 'дополнение'}
					aria-pressed={isPicked(v.id)}
					class="chip shrink-0 tabular-nums max-sm:min-h-9 sm:min-h-7 sm:px-2.5"
				>
					{hhmmss(v.at)}{v.kind === 'full' ? '*' : ''}
				</button>
			{/each}
			{#if viewingOld}
				<button onclick={() => (viewId = null)} class="btn btn-sm btn-ghost shrink-0">к последней</button>
			{:else if versions.some((v) => v.kind === 'full')}
				<span class="shrink-0 pl-1">* — с нуля</span>
			{/if}
		</div>
	{/if}

	{#if running}
		<p class="mt-4 inline-flex items-center gap-2.5 text-[13px] text-sage" role="status">
			<span class="relative flex size-2"><span class="absolute inline-flex size-full animate-ping rounded-full bg-sage opacity-60 motion-reduce:hidden"></span><span class="relative size-2 rounded-full bg-sage"></span></span>
			Собираем…
		</p>
	{:else if ins?.status === 'error'}
		<div role="alert" class="notice notice-error mt-4 flex-wrap">
			<p class="min-w-0 flex-1">{insError(ins)}</p>
			<button onclick={() => build(true, false)} class="btn btn-sm btn-outline">повторить</button>
		</div>
	{:else if ins?.status === 'empty'}
		<p class="mt-4 text-[14px] text-muted">За день мало речи для итогов.</p>
	{:else if loaded && loadErr && !ins}
		<div class="py-10 text-center">
			<p class="text-[15px] text-paper-2">Не удалось загрузить итоги.</p>
			<button onclick={load} class="btn btn-outline mt-3">Повторить</button>
		</div>
	{:else if loaded && (!ins || ins.status === 'none')}
		<div class="py-10 text-center">
			<p class="text-[15px] text-paper-2">Итогов за этот день ещё нет.</p>
			<button onclick={() => build(false)} class="btn btn-primary mt-4">Собрать итоги</button>
		</div>
	{:else if !loaded}
		<div class="mt-4 space-y-2.5" aria-busy="true" aria-label="Загружаю итоги">
			{#each [100, 94, 98, 86, 60] as w}<div class="skeleton h-3.5" style="width: {w}%"></div>{/each}
		</div>
	{/if}

	{#if data}
		<div class="transition-opacity {running ? 'opacity-50' : ''}">
			{#each mainFields as f (f.key)}
				{#if hasValue(f, data)}
					{#if f.key === 'summary'}
						<p class="mt-4 font-serif text-[16px] leading-[1.65] text-paper lg:text-[15px]">{data[f.key]}</p>
					{:else if f.kind === 'mood'}
						<div class="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1 text-[13px] text-muted">
							{#if data[f.key]?.label}
								<span>состояние: <span class="text-paper">{data[f.key].label}</span></span>
							{/if}
							{#if data[f.key]?.energy}
								<span class="inline-flex items-center gap-2">
									энергия: <span class="tabular-nums text-paper">{data[f.key].energy}/5</span>
									<span class="flex gap-[3px]" aria-hidden="true">
										{#each Array(5) as _, i}<span class="size-1.5 rounded-full {i < Number(data[f.key].energy) ? 'bg-amber' : 'bg-line'}"></span>{/each}
									</span>
								</span>
							{/if}
						</div>
					{:else if f.key === 'quote'}
						<blockquote class="mt-4 rounded-xl bg-raised/60 px-4 py-3 font-serif text-[15px] italic leading-relaxed text-paper">
							<span class="text-ember" aria-hidden="true">«</span>{data[f.key]}<span class="text-ember" aria-hidden="true">»</span>
						</blockquote>
					{:else if f.key === 'tasks' && f.kind === 'list'}
						<div class="mt-6">
							{@render heading(f.label)}
							<ul class="-mx-1.5 mt-1.5">
								{#each data[f.key] as it (it)}
									<li>
										<label class="flex cursor-pointer items-start gap-3 rounded-lg px-1.5 py-2.5 text-[14px] leading-snug transition-colors hover:bg-raised/70 sm:py-1.5">
											<span class="relative mt-px inline-flex size-[18px] shrink-0">
												<input
													type="checkbox"
													checked={!!tasksDone[it]}
													onchange={() => toggleTask(it)}
													class="peer size-[18px] cursor-pointer appearance-none rounded-[5px] border border-[#46535f] bg-transparent transition-colors checked:border-sage checked:bg-sage hover:border-sage"
												/>
												<Check size={13} strokeWidth={3} class="pointer-events-none absolute inset-0 m-auto text-night opacity-0 transition-opacity peer-checked:opacity-100" aria-hidden="true" />
											</span>
											<span class={tasksDone[it] ? 'text-faint line-through' : 'text-paper'}>{it}</span>
										</label>
									</li>
								{/each}
							</ul>
						</div>
					{:else if f.key === 'topics' && f.kind === 'list'}
						<div class="mt-5">
							<h3 class="sr-only">{f.label}</h3>
							<ul class="flex flex-wrap gap-1.5">
								{#each data[f.key] as it (it)}<li class="rounded-full border border-line px-2.5 py-1 text-[13px] leading-snug text-paper-2">{it}</li>{/each}
							</ul>
						</div>
					{:else if f.kind === 'list'}
						<div class="mt-6">
							{@render heading(f.label)}
							<ul class="dots mt-2 space-y-1.5">
								{#each data[f.key] as it (it)}<li class="text-[14px] leading-snug text-paper-2">{it}</li>{/each}
							</ul>
						</div>
					{:else}
						<div class="mt-6">
							{@render heading(f.label)}
							<p class="mt-2 whitespace-pre-line text-[14px] leading-snug text-paper-2">{data[f.key]}</p>
						</div>
					{/if}
				{/if}
			{/each}

			{#if extraVisible.length}
				<details class="group mt-6 border-t border-line-soft pt-2">
					<summary class="flex cursor-pointer select-none list-none items-center gap-1.5 rounded-md py-2 text-[13px] text-muted transition-colors hover:text-paper [&::-webkit-details-marker]:hidden">
						<ChevronRight size={14} class="shrink-0 transition-transform group-open:rotate-90" aria-hidden="true" />
						<span class="min-w-0">{extraSummary}</span>
					</summary>
					<div class="space-y-5 pb-2 pt-2">
						{#each extraVisible as f (f.key)}
							<div>
								{@render heading(f.label)}
								{#if f.kind === 'list'}
									<ul class="dots mt-2 space-y-1.5">
										{#each data[f.key] as it (it)}<li class="text-[14px] leading-snug text-paper-2">{it}</li>{/each}
									</ul>
								{:else if f.kind === 'mood'}
									<p class="mt-2 text-[14px] leading-snug text-paper-2">
										{data[f.key]?.label}{data[f.key]?.energy ? ` · энергия ${data[f.key].energy}/5` : ''}
									</p>
								{:else}
									<p class="mt-2 whitespace-pre-line text-[14px] leading-snug text-paper-2">{data[f.key]}</p>
								{/if}
							</div>
						{/each}
					</div>
				</details>
			{/if}

			<div class="mt-5 flex items-baseline gap-3 border-t border-line-soft pt-3 text-[12px] text-faint">
				<span class="shrink-0 tabular-nums">собрано {meta.at ? hhmmss(meta.at) : ''}</span>
				<span class="truncate">{meta.model ?? ''}</span>
			</div>
		</div>
	{/if}

	{#if loaded && !(loadErr && !ins)}
		<details class="group mt-1 text-[12px] text-muted">
			<summary class="flex cursor-pointer select-none list-none items-center gap-1.5 rounded-md py-2 text-[13px] transition-colors hover:text-paper [&::-webkit-details-marker]:hidden">
				<ChevronRight size={14} class="shrink-0 transition-transform group-open:rotate-90" aria-hidden="true" />
				что собрано
			</summary>
			{#if builds.length === 0}
				<p class="pb-2 pl-5">Сборок ещё не было.</p>
			{:else}
				<ul class="space-y-1.5 pb-2 pl-5 tabular-nums">
					{#each builds as b (b.id)}
						<li class="flex items-baseline gap-2">
							<span class="w-[58px] shrink-0">{hhmmss(b.started)}</span>
							<span class="w-[50px] shrink-0 {b.status === 'ok' ? 'text-sage' : b.status === 'running' ? 'text-paper-2' : 'text-rose'}">{b.status === 'ok' ? 'успех' : b.status === 'running' ? 'идёт' : 'ошибка'}</span>
							<span class="w-[70px] shrink-0">{buildDur(b)}</span>
							<span class="min-w-0 flex-1 truncate text-faint" title={b.error ?? b.model ?? ''}>{b.error ?? b.model ?? ''}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</details>
	{/if}
	{/if}
	</div>
</section>
