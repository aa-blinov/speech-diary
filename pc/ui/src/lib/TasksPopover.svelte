<script lang="ts">
	import { onMount } from 'svelte';
	import { Check, ListChecks, LoaderCircle } from 'lucide-svelte';
	import Popover from './Popover.svelte';
	import { fmtDay } from './route';

	type Task = { key: string; text: string; dates: string[]; done: boolean };

	let open = $state(false);
	let tasks = $state<Task[]>([]);
	let loaded = $state(false);
	let loading = $state(false);
	let busyKey = $state<string | null>(null);
	let err = $state('');
	let showDone = $state(false);

	const openTasks = $derived(tasks.filter((t) => !t.done));
	const doneTasks = $derived(tasks.filter((t) => t.done));
	const openCount = $derived(openTasks.length);

	async function loadTasks() {
		loading = true;
		try {
			const r = await fetch('/api/tasks/all');
			if (!r.ok) throw new Error(String(r.status));
			const d = await r.json();
			tasks = d.tasks ?? [];
			err = '';
		} catch {
			err = 'Не удалось загрузить задачи';
		} finally {
			loaded = true;
			loading = false;
		}
	}

	onMount(loadTasks);

	async function toggle(t: Task) {
		if (busyKey) return;
		const done = !t.done;
		busyKey = t.key;
		const prev = tasks;
		tasks = tasks.map((x) => (x.key === t.key ? { ...x, done } : x));
		try {
			const r = await fetch('/api/tasks', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ text: t.text, done, global: true })
			});
			if (!r.ok) throw new Error();
			window.dispatchEvent(new Event('diary-tasks-changed'));
		} catch {
			tasks = prev;
		} finally {
			busyKey = null;
		}
	}
</script>

<Popover bind:open align="right" panelClass="w-[min(340px,calc(100vw-2rem))]">
	{#snippet trigger({ toggle: toggleOpen })}
		<button
			type="button"
			onclick={() => {
				toggleOpen();
				if (!open) loadTasks();
			}}
			aria-expanded={open}
			aria-label="Задачи за все дни"
			title="Задачи за все дни"
			class="relative grid size-9 place-items-center rounded text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:size-10"
		>
			<ListChecks size={17} aria-hidden="true" />
			{#if openCount > 0}
				<span class="absolute right-0.5 top-0.5 grid min-w-4 place-items-center rounded-full bg-[#e2674c] px-1 text-[9px] font-medium leading-4 tabular-nums text-[#070a0e]">
					{openCount > 99 ? '99+' : openCount}
				</span>
			{/if}
		</button>
	{/snippet}
	{#snippet children()}
		<div class="flex items-center gap-2">
			<span class="text-[12px] text-[#f2ecdd]">Задачи за все дни</span>
			{#if loading}<LoaderCircle size={13} class="animate-spin text-[#a49e8e]" aria-hidden="true" />{/if}
		</div>
		{#if err}
			<p class="mt-2 text-[12px] text-[#e08a78]">
				{err} <button onclick={loadTasks} class="underline underline-offset-2">Повторить</button>
			</p>
		{:else if loaded && tasks.length === 0}
			<p class="mt-2 text-[12px] leading-relaxed text-[#a49e8e]">Задач пока нет. Они появляются из собранных итогов дня.</p>
		{:else}
			{#if loaded && openTasks.length === 0}
				<p class="mt-2 text-[12px] text-[#a49e8e]">Открытых задач нет.</p>
			{:else}
				<ul class="mt-2 space-y-0.5">
					{#each openTasks as t (t.key)}
						<li class="flex items-start gap-2.5 py-1">
							<button
								type="button"
								onclick={() => toggle(t)}
								disabled={busyKey === t.key}
								role="checkbox"
								aria-checked="false"
								aria-label="Отметить «{t.text}» выполненной"
								class="relative mt-0.5 inline-flex size-4 shrink-0 items-center justify-center rounded-[3px] border border-[#3a464f] bg-transparent text-transparent transition hover:border-[#a9bb95] disabled:opacity-50 max-sm:size-5"
							>
								{#if busyKey === t.key}
									<LoaderCircle size={11} class="animate-spin text-[#a9bb95]" aria-hidden="true" />
								{:else}
									<Check size={12} strokeWidth={3} aria-hidden="true" />
								{/if}
							</button>
							<span class="min-w-0 flex-1 text-[12px] leading-snug text-[#f2ecdd]">
								{t.text}
								<span class="mt-0.5 block text-[10px] text-[#8a8576]">
									{t.dates.map((d) => fmtDay(d).split(',')[0]).join(', ')}
								</span>
							</span>
						</li>
					{/each}
				</ul>
			{/if}

			{#if doneTasks.length > 0}
				<button
					type="button"
					onclick={() => (showDone = !showDone)}
					class="mt-2 inline-flex min-h-8 items-center text-[11px] text-[#a49e8e] transition hover:text-[#f2ecdd] max-sm:min-h-10"
				>
					{showDone ? 'Скрыть выполненные' : 'Показать выполненные'} ({doneTasks.length})
				</button>
				{#if showDone}
					<ul class="mt-1 space-y-0.5">
						{#each doneTasks as t (t.key)}
							<li class="flex items-start gap-2.5 py-1">
								<button
									type="button"
									onclick={() => toggle(t)}
									disabled={busyKey === t.key}
									role="checkbox"
									aria-checked="true"
									aria-label="Вернуть «{t.text}» в открытые"
									class="relative mt-0.5 inline-flex size-4 shrink-0 items-center justify-center rounded-[3px] border border-[#a9bb95] bg-[#a9bb95] text-[#070a0e] disabled:opacity-50 max-sm:size-5"
								>
									<Check size={12} strokeWidth={3} aria-hidden="true" />
								</button>
								<span class="min-w-0 flex-1 text-[12px] leading-snug text-[#8a8576] line-through">{t.text}</span>
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
		{/if}
	{/snippet}
</Popover>
