<script lang="ts">
	import { onMount } from 'svelte';
	import { CalendarDays, Check, LoaderCircle } from 'lucide-svelte';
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
		} catch {
			if (my === gen) ins = null;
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

<section aria-label="Итоги дня" class="min-w-0">
	<div class="flex items-center gap-3 border-b border-[#26313a] pb-2">
		<h2 class="text-[14px] text-[#f2ecdd]">Итоги дня</h2>
		{#if reviewDays}
			<button onclick={closeReview} class="ml-auto min-h-9 rounded px-1 text-[11px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10">
				← к дню
			</button>
		{:else}
			<button
				onclick={() => loadReview(7)}
				title="Сводка за 7 дней по собранным итогам"
				class="ml-auto inline-flex min-h-9 items-center gap-1 rounded px-1 text-[11px] text-[#8a8576] transition hover:text-[#f2ecdd] max-sm:min-h-10"
			>
				<CalendarDays size={13} aria-hidden="true" /> обзор
			</button>
		{/if}
		{#if !reviewDays && (data || running)}
			<div class="flex items-center gap-2">
				<button
					onclick={() => build(true, true)}
					disabled={running}
					class="rounded border border-[#26313a] px-2 py-1 text-[11px] text-[#a49e8e] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] disabled:opacity-50 max-sm:min-h-10"
					title="Пересобрать день с начала, без опоры на прошлую версию"
				>
					с нуля
				</button>
				<button
					onclick={() => build(true, false)}
					disabled={running}
					class="rounded border border-[#26313a] px-2.5 py-1 text-[12px] text-[#bcb6a6] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] disabled:opacity-50 max-sm:min-h-10"
					title="Дополнить прошлую сводку новыми фразами, не перечитывая день заново"
				>
					пересобрать
				</button>
			</div>
		{/if}
	</div>

	{#if reviewDays}
		<div class="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-[#a49e8e]">
			<span>за</span>
			<button
				onclick={() => loadReview(7)}
				aria-pressed={reviewDays === 7}
				class="min-h-7 rounded-full border px-2.5 transition max-sm:min-h-10 {reviewDays === 7
					? 'border-[#a9bb95]/60 bg-[#a9bb95]/15 text-[#dcebc8]'
					: 'border-[#26313a] text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				7 дней
			</button>
			<button
				onclick={() => loadReview(30)}
				aria-pressed={reviewDays === 30}
				class="min-h-7 rounded-full border px-2.5 transition max-sm:min-h-10 {reviewDays === 30
					? 'border-[#a9bb95]/60 bg-[#a9bb95]/15 text-[#dcebc8]'
					: 'border-[#26313a] text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				30 дней
			</button>
		</div>
		{#if reviewLoading}
			<p class="mt-3 inline-flex items-center gap-2 text-[12px] text-[#a9bb95]">
				<LoaderCircle size={14} class="animate-spin" aria-hidden="true" /> Собираю обзор…
			</p>
		{:else if reviewErr}
			<p class="mt-3 text-[12px] text-[#e0a08a]">{reviewErr}</p>
		{:else if review}
			{#if !review.dates?.length}
				<p class="mt-3 text-[12px] text-[#a49e8e]">За этот период ещё нет собранных итогов.</p>
			{:else}
				<p class="mt-2 text-[11px] text-[#8a8576]">
					{review.from.slice(8)}.{review.from.slice(5, 7)} — {review.to.slice(8)}.{review.to.slice(5, 7)} · дней с итогами: {review.dates.length}
				</p>
				{#if review.mood?.top?.length || review.mood?.energyAvg != null}
					<div class="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] text-[#a49e8e]">
						{#if review.mood?.top?.[0]}
							<span>настроение: <span class="text-[#e7dfcf]">{review.mood.top[0].text}</span></span>
						{/if}
						{#if review.mood?.energyAvg != null}
							<span>энергия: <span class="tabular-nums text-[#e7dfcf]">{review.mood.energyAvg}/5</span></span>
						{/if}
					</div>
				{/if}
				{#if review.tasks?.total}
					<div class="mt-4 border-t border-[#26313a] pt-3">
						<div class="flex items-baseline justify-between gap-3 text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">
							<span>задачи</span>
							<span class="normal-case tracking-normal tabular-nums">сделано {review.tasks.done} из {review.tasks.total}</span>
						</div>
						{#if review.tasks.open?.length}
							<ul class="mt-1.5 space-y-1">
								{#each review.tasks.open as t (t.text + t.date)}
									<li class="flex items-baseline gap-2 text-[12px] leading-snug text-[#e7dfcf]">
										<span class="min-w-0 flex-1">{t.text}</span>
										<span class="shrink-0 font-mono text-[10px] text-[#8a8576]">{t.date.slice(8)}.{t.date.slice(5, 7)}</span>
									</li>
								{/each}
							</ul>
						{/if}
					</div>
				{/if}
				{#each [['темы', review.topics], ['люди', review.people], ['места', review.places], ['деньги', review.money], ['здоровье', review.health], ['обещания', review.promises], ['открытые вопросы', review.open], ['необычное', review.curious]] as g (g[0])}
					{#if g[1]?.length}
						<div class="mt-4 border-t border-[#26313a] pt-3">
							<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{g[0]}</div>
							<ul class="mt-1.5 space-y-1">
								{#each g[1] as it (it.text)}
									<li class="flex items-baseline gap-2 text-[12px] leading-snug text-[#e7dfcf]">
										<span class="min-w-0 flex-1">{it.text}</span>
										{#if it.count > 1}
											<span class="shrink-0 rounded-full bg-[#131a20] px-1.5 text-[10px] tabular-nums text-[#a49e8e]">{it.count} дн.</span>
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
		<div class="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[11px] text-[#a49e8e]">
			<span>версии</span>
			{#each versions as v (v.id)}
				<button
					onclick={() => pickVersion(v.id)}
					title={v.kind === 'full' ? 'полная сборка' : 'дополнение'}
					aria-pressed={isPicked(v.id)}
					class="tabular-nums transition max-sm:inline-flex max-sm:min-h-10 max-sm:items-center max-sm:px-1 {isPicked(v.id) ? 'text-[#e2674c]' : 'hover:text-[#f2ecdd]'}"
				>
					{hhmmss(v.at)}{v.kind === 'full' ? '*' : ''}
				</button>
			{/each}
			{#if viewingOld}
				<button onclick={() => (viewId = null)} class="ml-auto text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10 max-sm:px-1">
					к последней
				</button>
			{:else if versions.some((v) => v.kind === 'full')}
				<span class="ml-auto text-[#8a8576]">* — с нуля</span>
			{/if}
		</div>
	{/if}

	{#if running}
		<p class="mt-3 inline-flex items-center gap-2 text-[12px] text-[#a9bb95]"><span class="size-1.5 animate-pulse rounded-full bg-[#a9bb95]"></span> Собираем…</p>
	{:else if ins?.status === 'error'}
		<div class="mt-3 flex flex-wrap items-center gap-3">
			<p class="text-[12px] text-[#e0a08a]">{insError(ins)}</p>
			<button
				onclick={() => build(true, false)}
				class="rounded border border-[#26313a] px-2.5 py-1 text-[12px] text-[#bcb6a6] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] max-sm:min-h-10"
			>
				повторить
			</button>
		</div>
	{:else if ins?.status === 'empty'}
		<p class="mt-3 text-[12px] text-[#a49e8e]">За день мало речи для итогов.</p>
	{:else if loaded && (!ins || ins.status === 'none')}
		<div class="mt-4 flex flex-wrap items-center gap-3">
			<p class="text-[12px] text-[#a49e8e]">Итогов за этот день ещё нет.</p>
			<button
				onclick={() => build(false)}
				class="rounded border border-[#26313a] px-3 py-1.5 text-[12px] text-[#f2ecdd] transition hover:border-[#a9bb95]/60 hover:bg-[#a9bb95]/10 max-sm:min-h-10"
			>
				Собрать итоги
			</button>
		</div>
	{/if}

	{#if data}
		<div class={running ? 'opacity-50' : ''}>
			{#each mainFields as f (f.key)}
				{#if hasValue(f, data)}
					{#if f.key === 'summary'}
						<p class="mt-3 text-[14px] leading-relaxed text-[#e7dfcf]">{data[f.key]}</p>
					{:else if f.kind === 'mood'}
						<div class="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] text-[#a49e8e]">
							{#if data[f.key]?.label}
								<span>состояние: <span class="text-[#e7dfcf]">{data[f.key].label}</span></span>
							{/if}
							{#if data[f.key]?.energy}
								<span>энергия: <span class="tabular-nums text-[#e7dfcf]">{data[f.key].energy}/5</span></span>
							{/if}
						</div>
					{:else if f.key === 'quote'}
						<blockquote class="mt-3 border-l-2 border-[#e2674c]/60 pl-3 text-[12px] italic leading-snug text-[#f2ecdd]">
							«{data[f.key]}»
						</blockquote>
					{:else if f.key === 'tasks' && f.kind === 'list'}
						<div class="mt-5 border-t border-[#26313a] pt-3">
							<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{f.label}</div>
							<ul class="mt-2 space-y-1.5">
								{#each data[f.key] as it (it)}
									<li>
										<label class="flex min-h-10 cursor-pointer items-start gap-2.5 py-1.5 text-[13px] leading-snug sm:min-h-0 sm:py-0">
											<span class="relative mt-0.5 inline-flex size-4 shrink-0">
												<input
													type="checkbox"
													checked={!!tasksDone[it]}
													onchange={() => toggleTask(it)}
													class="peer size-4 cursor-pointer appearance-none rounded-[3px] border border-[#3a464f] bg-transparent checked:border-[#a9bb95] checked:bg-[#a9bb95] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#a9bb95]"
												/>
												<Check size={12} strokeWidth={3} class="pointer-events-none absolute inset-0 m-auto text-[#070a0e] opacity-0 transition-opacity peer-checked:opacity-100" aria-hidden="true" />
											</span>
											<span class={tasksDone[it] ? 'text-[#8a8576] line-through' : 'text-[#f2ecdd]'}>{it}</span>
										</label>
									</li>
								{/each}
							</ul>
						</div>
					{:else if f.kind === 'list'}
						<div class="mt-5 border-t border-[#26313a] pt-3">
							<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{f.label}</div>
							<ul class="mt-1.5 space-y-1">
								{#each data[f.key] as it (it)}<li class="text-[12px] leading-snug text-[#e7dfcf]">{it}</li>{/each}
							</ul>
						</div>
					{:else}
						<div class="mt-5 border-t border-[#26313a] pt-3">
							<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{f.label}</div>
							<p class="mt-1.5 whitespace-pre-line text-[12px] leading-snug text-[#e7dfcf]">{data[f.key]}</p>
						</div>
					{/if}
				{/if}
			{/each}

			{#if extraVisible.length}
				<details class="mt-5 border-t border-[#26313a] pt-3 text-[12px]">
					<summary class="cursor-pointer select-none text-[11px] text-[#a49e8e] hover:text-[#bcb6a6] max-sm:py-2.5">
						{extraSummary}
					</summary>
					<div class="mt-3 space-y-4">
						{#each extraVisible as f (f.key)}
							<div>
								<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{f.label}</div>
								{#if f.kind === 'list'}
									<ul class="mt-1 space-y-1">
										{#each data[f.key] as it (it)}<li class="leading-snug text-[#e7dfcf]">{it}</li>{/each}
									</ul>
								{:else if f.kind === 'mood'}
									<p class="mt-1 leading-snug text-[#e7dfcf]">
										{data[f.key]?.label}{data[f.key]?.energy ? ` · энергия ${data[f.key].energy}/5` : ''}
									</p>
								{:else}
									<p class="mt-1 whitespace-pre-line leading-snug text-[#e7dfcf]">{data[f.key]}</p>
								{/if}
							</div>
						{/each}
					</div>
				</details>
			{/if}

			<div class="mt-5 flex items-baseline gap-3 border-t border-[#26313a] pt-3 text-[11px] text-[#8a8576]">
				<span>собрано {meta.at ? hhmmss(meta.at) : ''}</span>
				<span class="truncate">{meta.model ?? ''}</span>
			</div>
		</div>
	{/if}

	{#if loaded}
		<details class="mt-3 text-[11px] text-[#a49e8e]">
			<summary class="cursor-pointer select-none hover:text-[#bcb6a6] max-sm:py-2.5">что собрано</summary>
			{#if builds.length === 0}
				<p class="mt-2">Сборок ещё не было.</p>
			{:else}
				<ul class="mt-2 space-y-1">
					{#each builds as b (b.id)}
						<li class="flex items-baseline gap-2">
							<span class="w-[56px] shrink-0 font-mono tabular-nums">{hhmmss(b.started)}</span>
							<span class="w-[48px] shrink-0">{b.status === 'ok' ? 'успех' : b.status === 'running' ? 'идёт' : 'ошибка'}</span>
							<span class="w-[54px] shrink-0 tabular-nums">{buildDur(b)}</span>
							<span class="min-w-0 flex-1 truncate">{b.error ?? b.model ?? ''}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</details>
	{/if}
	{/if}
</section>
