<script lang="ts">
	import { onMount } from 'svelte';
	import { Check } from 'lucide-svelte';
	import type { Build, Insights } from './types';
	import { hhmmss } from './format';

	let { day }: { day: string } = $props();

	let ins = $state<Insights | null>(null);
	let builds = $state<Build[]>([]);
	let versions = $state<{ id: number; at: number; model: string | null; data: any; kind?: string | null; covered?: number }[]>([]);
	let viewId = $state<number | null>(null);
	let tasksDone = $state<Record<string, boolean>>({});
	let loaded = $state(false);
	let gen = 0;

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

	$effect(() => {
		day;
		ins = null;
		builds = [];
		versions = [];
		viewId = null;
		tasksDone = {};
		loaded = false;
		load();
	});

	onMount(() => {
		const id = setInterval(() => {
			if (ins?.status === 'running') load();
		}, 5000);
		return () => clearInterval(id);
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
	const data = $derived.by(() => {
		if (viewId != null) {
			const v = versions.find((x) => x.id === viewId);
			if (v?.data) return v.data;
		}
		return ins?.data ?? null;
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

	function pickVersion(id: number) {
		// selecting the newest version is the same as "latest": no viewId needed
		viewId = id === latestId ? null : id;
	}
	function isPicked(id: number) {
		return viewId === null ? id === latestId : viewId === id;
	}

	function extras(): [string, string[]][] {
		const d = data;
		if (!d) return [];
		const groups: [string, string[]][] = [
			['люди', d.people ?? []],
			['места', d.places ?? []],
			['деньги', d.money ?? []],
			['здоровье', d.health ?? []],
			['открытые вопросы', d.open ?? []]
		];
		return groups.filter((g) => g[1].length > 0);
	}
</script>

<section aria-label="Итоги дня" class="min-w-0">
	<div class="flex items-baseline gap-3 border-b border-[#26313a] pb-2">
		<h2 class="text-[14px] text-[#f2ecdd]">Итоги дня</h2>
		{#if data || running}
			<div class="ml-auto flex items-center gap-2">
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
			<p class="mt-3 text-[14px] leading-relaxed text-[#e7dfcf]">{data.summary}</p>

			{#if data.topics?.length}
				<ul class="mt-3 divide-y divide-[#1e272f] border-y border-[#1e272f] text-[12px] leading-snug text-[#bcb6a6]">
					{#each data.topics as t (t)}
						<li class="py-1.5">{t}</li>
					{/each}
				</ul>
			{/if}

			{#if data.mood?.label || data.mood?.energy}
				<div class="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] text-[#a49e8e]">
					{#if data.mood?.label}
						<span>состояние: <span class="text-[#e7dfcf]">{data.mood.label}</span></span>
					{/if}
					{#if data.mood?.energy}
						<span>энергия: <span class="tabular-nums text-[#e7dfcf]">{data.mood.energy}/5</span></span>
					{/if}
				</div>
			{/if}

			{#if data.quote}
				<blockquote class="mt-3 border-l-2 border-[#e2674c]/60 pl-3 text-[12px] italic leading-snug text-[#f2ecdd]">
					«{data.quote}»
				</blockquote>
			{/if}

			{#if data.tasks?.length}
				<div class="mt-5 border-t border-[#26313a] pt-3">
					<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">задачи</div>
					<ul class="mt-2 space-y-1.5">
						{#each data.tasks as it (it)}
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
			{/if}

			{#each [['обещания', data.promises ?? []], ['решения', data.decisions ?? []], ['идеи', data.ideas ?? []]] as g (g[0])}
				{#if g[1].length}
					<div class="mt-5 border-t border-[#26313a] pt-3">
						<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{g[0]}</div>
						<ul class="mt-1.5 space-y-1">
							{#each g[1] as it (it)}<li class="text-[12px] leading-snug text-[#e7dfcf]">{it}</li>{/each}
						</ul>
					</div>
				{/if}
			{/each}

			{#if data.curious?.length}
				<div class="mt-5 border-t border-[#26313a] pt-3">
					<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">необычное</div>
					<ul class="mt-1.5 space-y-1">
						{#each data.curious as it (it)}<li class="text-[12px] leading-snug text-[#e7dfcf]">{it}</li>{/each}
					</ul>
				</div>
			{/if}

			{#if extras().length}
				<details class="mt-5 border-t border-[#26313a] pt-3 text-[12px]">
					<summary class="cursor-pointer select-none text-[11px] text-[#a49e8e] hover:text-[#bcb6a6] max-sm:py-2.5">
						люди, места, деньги и прочее
					</summary>
					<div class="mt-3 space-y-4">
						{#each extras() as g (g[0])}
							<div>
								<div class="text-[10px] uppercase tracking-[0.12em] text-[#8a8576]">{g[0]}</div>
								<ul class="mt-1 space-y-1">
									{#each g[1] as it (it)}<li class="leading-snug text-[#e7dfcf]">{it}</li>{/each}
								</ul>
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
</section>
