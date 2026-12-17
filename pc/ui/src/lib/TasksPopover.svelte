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

<Popover bind:open align="right" panelClass="sm:w-[360px]">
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
			class="icon-btn relative"
		>
			<ListChecks size={18} aria-hidden="true" />
			{#if openCount > 0}
				<span class="absolute right-0 top-0.5 grid min-w-[17px] place-items-center rounded-full bg-ember px-1 text-[10px] font-semibold leading-[17px] tabular-nums text-night ring-2 ring-night max-sm:top-1.5">
					{openCount > 99 ? '99+' : openCount}
				</span>
			{/if}
		</button>
	{/snippet}
	{#snippet children()}
		<div class="flex items-center gap-2">
			<span class="text-[14px] font-medium text-paper">Задачи за все дни</span>
			{#if openCount > 0}<span class="text-[12px] tabular-nums text-faint">{openCount}</span>{/if}
			{#if loading}<LoaderCircle size={14} class="animate-spin text-muted" aria-hidden="true" />{/if}
		</div>
		{#if err}
			<p class="mt-2.5 text-[13px] text-rose">
				{err} <button onclick={loadTasks} class="link">Повторить</button>
			</p>
		{:else if loaded && tasks.length === 0}
			<p class="mt-2.5 text-[13px] leading-relaxed text-muted">Задач пока нет. Они появляются из собранных итогов дня.</p>
		{:else}
			{#if loaded && openTasks.length === 0}
				<p class="mt-2.5 text-[13px] text-muted">Открытых задач нет.</p>
			{:else}
				<ul class="-mx-1.5 mt-2 sm:max-h-[min(56vh,460px)] sm:overflow-y-auto sm:overscroll-contain">
					{#each openTasks as t (t.key)}
						<li>
							<button
								type="button"
								onclick={() => toggle(t)}
								disabled={busyKey === t.key}
								role="checkbox"
								aria-checked="false"
								aria-label="Отметить «{t.text}» выполненной"
								class="group flex w-full items-start gap-3 rounded-lg px-1.5 py-2 text-left transition-colors hover:bg-raised disabled:opacity-60 sm:py-1.5"
							>
								<span class="mt-0.5 inline-flex size-[18px] shrink-0 items-center justify-center rounded-[5px] border border-[#46535f] text-transparent transition-colors group-hover:border-sage group-hover:text-sage/60">
									{#if busyKey === t.key}
										<LoaderCircle size={12} class="animate-spin text-sage" aria-hidden="true" />
									{:else}
										<Check size={13} strokeWidth={3} aria-hidden="true" />
									{/if}
								</span>
								<span class="min-w-0 flex-1 text-[13.5px] leading-snug text-paper">
									{t.text}
									<span class="mt-0.5 block text-[11.5px] text-faint">
										{t.dates.map((d) => fmtDay(d).split(',')[0]).join(', ')}
									</span>
								</span>
							</button>
						</li>
					{/each}
				</ul>
			{/if}

			{#if doneTasks.length > 0}
				<button type="button" onclick={() => (showDone = !showDone)} aria-expanded={showDone} class="btn btn-sm btn-ghost -ml-2 mt-1.5">
					{showDone ? 'Скрыть выполненные' : 'Показать выполненные'} ({doneTasks.length})
				</button>
				{#if showDone}
					<ul class="-mx-1.5 mt-1 sm:max-h-[30vh] sm:overflow-y-auto sm:overscroll-contain">
						{#each doneTasks as t (t.key)}
							<li>
								<button
									type="button"
									onclick={() => toggle(t)}
									disabled={busyKey === t.key}
									role="checkbox"
									aria-checked="true"
									aria-label="Вернуть «{t.text}» в открытые"
									class="flex w-full items-start gap-3 rounded-lg px-1.5 py-2 text-left transition-colors hover:bg-raised disabled:opacity-60 sm:py-1.5"
								>
									<span class="mt-0.5 inline-flex size-[18px] shrink-0 items-center justify-center rounded-[5px] border border-sage bg-sage text-night">
										<Check size={13} strokeWidth={3} aria-hidden="true" />
									</span>
									<span class="min-w-0 flex-1 text-[13.5px] leading-snug text-faint line-through">{t.text}</span>
								</button>
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
		{/if}
	{/snippet}
</Popover>
