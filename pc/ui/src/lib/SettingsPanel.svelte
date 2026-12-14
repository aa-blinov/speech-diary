<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { ArrowDown, ArrowUp, Plus, RotateCcw, Trash2, X } from 'lucide-svelte';

	type Field = {
		key: string;
		label: string;
		kind: 'list' | 'text' | 'mood';
		hint: string;
		max: number;
		enabled: boolean;
		place: 'main' | 'extra';
		checkboxes?: boolean;
	};
	type PromptKey = 'system' | 'incremental' | 'merge';
	type Config = { fields: Field[]; prompts: Record<PromptKey, string> };

	let { day, onclose }: { day: string; onclose: () => void } = $props();

	let cfg = $state<Config | null>(null);
	let defaults = $state<Config | null>(null);
	let coreKeys = $state<Set<string>>(new Set());
	let tab = $state<'fields' | 'prompts'>('fields');
	let loading = $state(true);
	let saving = $state(false);
	let error = $state('');
	let notice = $state('');
	let preview = $state<Record<PromptKey, string> | null>(null);
	let dialogEl: HTMLDivElement | undefined = $state();
	let loadGen = 0;

	const PROMPT_BLOCKS: { key: PromptKey; title: string; hint: string; rows: number }[] = [
		{ key: 'system', title: 'Основной промпт', hint: 'полная сборка дня по частям', rows: 12 },
		{ key: 'incremental', title: 'Дополнение', hint: 'новые фразы: на вход current и new', rows: 9 },
		{ key: 'merge', title: 'Сведение частей', hint: 'когда день разбит на несколько частей', rows: 8 }
	];

	async function fetchSettings() {
		const my = ++loadGen;
		const r = await fetch('/api/settings');
		if (!r.ok) throw new Error(String(r.status));
		const d = await r.json();
		if (my !== loadGen) return;
		cfg = JSON.parse(JSON.stringify(d.config));
		defaults = JSON.parse(JSON.stringify(d.defaults));
		coreKeys = new Set((d.defaults.fields as Field[]).map((f) => f.key));
		preview = d.preview ?? null;
	}

	onMount(async () => {
		try {
			await fetchSettings();
		} catch {
			error = 'Не удалось загрузить настройки';
		} finally {
			loading = false;
		}
		await tick();
		dialogEl?.focus();
	});

	function isCore(f: Field) {
		return coreKeys.has(f.key);
	}

	function kindLabel(kind: string) {
		if (kind === 'text') return 'текст';
		if (kind === 'mood') return 'настроение';
		return 'список';
	}

	function move(i: number, d: number) {
		if (!cfg) return;
		const j = i + d;
		if (j < 0 || j >= cfg.fields.length) return;
		const copy = [...cfg.fields];
		[copy[i], copy[j]] = [copy[j], copy[i]];
		cfg.fields = copy;
	}

	function addField() {
		if (!cfg) return;
		const keys = new Set(cfg.fields.map((f) => f.key));
		let n = 1;
		while (keys.has('section_' + n)) n++;
		cfg.fields = [
			...cfg.fields,
			{
				key: 'section_' + n,
				label: 'Новый раздел',
				kind: 'list',
				hint: 'что сюда записывать',
				max: 5,
				enabled: true,
				place: 'extra',
				checkboxes: false
			}
		];
	}

	function removeField(i: number) {
		if (!cfg || isCore(cfg.fields[i])) return;
		cfg.fields = cfg.fields.filter((_, k) => k !== i);
	}

	function resetFields() {
		if (cfg && defaults) cfg.fields = JSON.parse(JSON.stringify(defaults.fields));
	}

	function resetPrompts() {
		if (cfg && defaults) cfg.prompts = JSON.parse(JSON.stringify(defaults.prompts));
	}

	async function save(rebuild: boolean) {
		if (!cfg || saving) return;
		saving = true;
		error = '';
		notice = rebuild ? 'Сохраняю и запускаю пересборку…' : '';
		try {
			// cfg is a Svelte state proxy: clone through JSON, not structuredClone
			const payload: Config = JSON.parse(JSON.stringify(cfg));
			for (const f of payload.fields) {
				if (!coreKeys.has(f.key)) f.key = f.key.trim().toLowerCase();
				if (f.kind !== 'list') f.max = 0;
			}
			const r = await fetch('/api/settings', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ config: payload })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось сохранить настройки');
			cfg = JSON.parse(JSON.stringify(res.config));
			preview = res.preview ?? preview;
			if (rebuild) {
				const pr = await fetch('/api/insights', {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ date: day, force: true, full: true })
				});
				const prRes = await pr.json().catch(() => ({}));
				if (!pr.ok) throw new Error(prRes.error || 'Настройки сохранены, но пересборка не запустилась');
				// wait until the worker marks the day as running, so the panel
				// switches to "Собираем…" instead of showing the old result
				for (let i = 0; i < 16; i++) {
					await new Promise((res) => setTimeout(res, 500));
					const st = await fetch('/api/insights?date=' + encodeURIComponent(day))
						.then((x) => x.json())
						.catch(() => ({}));
					if (st.status === 'running') break;
				}
				window.dispatchEvent(new CustomEvent('diary-settings-changed', { detail: { rebuild: true, day } }));
			} else {
				window.dispatchEvent(new CustomEvent('diary-settings-changed', { detail: { rebuild: false, day } }));
			}
			onclose();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Не удалось сохранить настройки';
			notice = '';
		} finally {
			saving = false;
		}
	}
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === 'Escape' && !saving) {
			e.stopPropagation();
			onclose();
		}
	}}
/>

<div
	class="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/65 p-3 sm:p-6"
	role="presentation"
	onclick={(e) => {
		if (e.target === e.currentTarget && !saving) onclose();
	}}
>
	<div
		bind:this={dialogEl}
		tabindex="-1"
		role="dialog"
		aria-modal="true"
		aria-label="Настройки итогов"
		class="flex max-h-[calc(100dvh-1.5rem)] w-full max-w-3xl flex-col rounded-lg border border-[#26313a] bg-[#0b0f13] p-4 text-[#f2ecdd] shadow-2xl outline-none sm:max-h-[calc(100dvh-3rem)] sm:p-6"
	>
		<div class="flex shrink-0 items-start gap-3">
			<div class="min-w-0 flex-1">
				<h2 class="text-[15px] font-medium">Настройки итогов</h2>
				<p class="mt-1 text-[12px] text-[#a49e8e]">Структура, промпты и что показывать в сводке дня.</p>
			</div>
			<button
				type="button"
				onclick={onclose}
				disabled={saving}
				aria-label="Закрыть настройки"
				class="grid size-9 shrink-0 place-items-center rounded text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:size-10"
			>
				<X size={17} aria-hidden="true" />
			</button>
		</div>

		<div class="mt-3 flex shrink-0 gap-5 border-b border-[#26313a] text-[13px]" role="tablist" aria-label="Разделы настроек">
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'fields'}
				onclick={() => (tab = 'fields')}
				class="-mb-px min-h-10 border-b-2 px-0.5 transition {tab === 'fields' ? 'border-[#e2674c] text-[#f2ecdd]' : 'border-transparent text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				Структура и вывод
			</button>
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'prompts'}
				onclick={() => (tab = 'prompts')}
				class="-mb-px min-h-10 border-b-2 px-0.5 transition {tab === 'prompts' ? 'border-[#e2674c] text-[#f2ecdd]' : 'border-transparent text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				Промпты
			</button>
		</div>

		<div class="min-h-0 flex-1 overflow-y-auto pr-1">
		{#if error}
			<p role="alert" class="mt-3 rounded border border-[#e2674c]/40 bg-[#e2674c]/10 px-3 py-2 text-[12px] text-[#e08a78]">{error}</p>
		{/if}

		{#if loading}
			<p class="py-10 text-center text-[13px] text-[#a49e8e]">Загружаю настройки…</p>
		{:else if cfg}
			{#if tab === 'fields'}
				<div class="mt-3 flex flex-wrap items-center gap-2 text-[12px] text-[#a49e8e]">
					<p class="min-w-[220px] flex-1 leading-relaxed">
						Порядок задаёт последовательность в промпте и в панели. «Основной» блок виден сразу,
						«прочее» прячется под раскрывающийся список. Можно добавлять свои разделы.
					</p>
					<button
						type="button"
						onclick={addField}
						class="inline-flex items-center gap-1.5 rounded border border-[#26313a] px-2.5 py-1.5 text-[12px] text-[#f2ecdd] transition hover:border-[#a9bb95]/60 max-sm:min-h-10"
					>
						<Plus size={14} aria-hidden="true" /> Добавить раздел
					</button>
					<button
						type="button"
						onclick={resetFields}
						class="inline-flex items-center gap-1.5 rounded border border-[#26313a] px-2.5 py-1.5 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10"
					>
						<RotateCcw size={13} aria-hidden="true" /> Стандартная структура
					</button>
				</div>

				<ul class="mt-3 space-y-2">
					{#each cfg.fields as f, i}
						<li class="rounded border border-[#26313a] bg-[#0d1216] p-2.5 sm:p-3 {f.enabled ? '' : 'opacity-60'}">
							<div class="flex flex-wrap items-center gap-2">
								<span class="flex shrink-0 items-center gap-0.5">
									<button
										type="button"
										onclick={() => move(i, -1)}
										disabled={i === 0}
										aria-label="Поднять раздел выше"
										class="grid size-8 place-items-center rounded text-[#a49e8e] transition hover:text-[#f2ecdd] disabled:opacity-30 max-sm:size-10"
									>
										<ArrowUp size={15} aria-hidden="true" />
									</button>
									<button
										type="button"
										onclick={() => move(i, 1)}
										disabled={i === cfg.fields.length - 1}
										aria-label="Опустить раздел ниже"
										class="grid size-8 place-items-center rounded text-[#a49e8e] transition hover:text-[#f2ecdd] disabled:opacity-30 max-sm:size-10"
									>
										<ArrowDown size={15} aria-hidden="true" />
									</button>
								</span>
								<label class="inline-flex items-center gap-2 text-[12px] text-[#bcb6a6] max-sm:min-h-10">
									<input
										type="checkbox"
										bind:checked={f.enabled}
										disabled={f.key === 'summary'}
										class="size-4 accent-[#a9bb95]"
									/>
									вкл
								</label>
								<input
									type="text"
									bind:value={f.label}
									aria-label="Название раздела"
									maxlength="40"
									class="h-9 min-w-[130px] flex-1 rounded border border-[#26313a] bg-transparent px-2 text-[13px] text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none max-sm:h-10"
								/>
								<span class="shrink-0 rounded border border-[#26313a] px-1.5 py-0.5 text-[10px] text-[#a49e8e]">
									{kindLabel(f.kind)}
								</span>
								{#if !isCore(f)}
									<input
										type="text"
										bind:value={f.key}
										aria-label="Ключ раздела в JSON"
										maxlength="32"
										spellcheck="false"
										class="h-9 w-[120px] rounded border border-[#26313a] bg-transparent px-2 font-mono text-[12px] text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none max-sm:h-10"
									/>
									<button
										type="button"
										onclick={() => removeField(i)}
										aria-label="Удалить раздел"
										class="grid size-9 place-items-center rounded text-[#e08a78] transition hover:bg-[#e08a78]/10 max-sm:size-10"
									>
										<Trash2 size={15} aria-hidden="true" />
									</button>
								{/if}
							</div>
							<div class="mt-2 flex flex-wrap items-end gap-2">
								<label class="min-w-[180px] flex-1 text-[11px] text-[#a49e8e]">
									подсказка для модели
									<textarea
										bind:value={f.hint}
										rows="2"
										maxlength="400"
										class="mt-1 block w-full resize-y rounded border border-[#26313a] bg-[#070a0e] px-2 py-1.5 text-[12px] leading-snug text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none"
									></textarea>
								</label>
								<label class="text-[11px] text-[#a49e8e]">
									блок
									<select
										bind:value={f.place}
										class="mt-1 block h-9 rounded border border-[#26313a] bg-[#070a0e] px-2 text-[12px] text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none max-sm:h-10"
									>
										<option value="main">основной</option>
										<option value="extra">прочее</option>
									</select>
								</label>
								{#if f.kind === 'list'}
									<label class="text-[11px] text-[#a49e8e]">
										макс. пунктов
										<input
											type="number"
											min="1"
											max="12"
											bind:value={f.max}
											class="mt-1 block h-9 w-[84px] rounded border border-[#26313a] bg-[#070a0e] px-2 text-[12px] text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none max-sm:h-10"
										/>
									</label>
								{/if}
							</div>
							<p class="mt-1.5 text-[10px] text-[#8a8576]">
								ключ: <code>{f.key}</code>{#if f.key === 'tasks'} · с чекбоксами{/if}{#if f.key === 'summary'} · обязательный{/if}
							</p>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="mt-3 text-[12px] leading-relaxed text-[#a49e8e]">
					В промптах можно писать свои правила. Вставки <code>{'{fields}'}</code> (включённые разделы
					с подсказками) и <code>{'{schema}'}</code> (JSON-схема ответа) подставляются из структуры;
					без хотя бы одной из них сохранение не пройдёт.
				</p>
				{#each PROMPT_BLOCKS as p (p.key)}
					<div class="mt-3">
						<div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
							<label for="prompt-{p.key}" class="text-[12px] text-[#f2ecdd]">{p.title}</label>
							<span class="text-[11px] text-[#8a8576]">{p.hint}</span>
						</div>
						<textarea
							id="prompt-{p.key}"
							bind:value={cfg.prompts[p.key]}
							rows={p.rows}
							maxlength="8000"
							spellcheck="false"
							class="mt-1 block w-full resize-y rounded border border-[#26313a] bg-[#070a0e] px-2.5 py-2 font-mono text-[12px] leading-relaxed text-[#f2ecdd] focus:border-[#a9bb95] focus:outline-none"
						></textarea>
					</div>
				{/each}
				<div class="mt-3 flex flex-wrap items-center gap-2">
					<button
						type="button"
						onclick={resetPrompts}
						class="inline-flex items-center gap-1.5 rounded border border-[#26313a] px-2.5 py-1.5 text-[11px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10"
					>
						<RotateCcw size={13} aria-hidden="true" /> Вернуть стандартные промпты
					</button>
				</div>
				{#if preview}
					<details class="mt-3 text-[11px] text-[#a49e8e]">
						<summary class="cursor-pointer select-none hover:text-[#bcb6a6] max-sm:py-2">
							как выглядит основной запрос после подстановки
						</summary>
						<pre class="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded border border-[#26313a] bg-[#070a0e] p-2 font-mono text-[11px] leading-relaxed text-[#bcb6a6]">{preview.system}</pre>
					</details>
				{/if}
			{/if}
		{/if}
		</div>

		<div class="mt-4 flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-[#26313a] pt-4">
			{#if notice}<span class="mr-auto text-[11px] text-[#a9bb95]">{notice}</span>{/if}
			<button
				type="button"
				onclick={onclose}
				disabled={saving}
				class="rounded border border-[#26313a] px-3 py-1.5 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-50 max-sm:min-h-10"
			>
				Отмена
			</button>
			<button
				type="button"
				onclick={() => save(false)}
				disabled={saving || loading || !cfg}
				class="rounded border border-[#26313a] px-3 py-1.5 text-[12px] text-[#f2ecdd] transition hover:border-[#a9bb95]/60 disabled:opacity-50 max-sm:min-h-10"
			>
				{saving && !notice ? 'Сохраняю…' : 'Сохранить'}
			</button>
			<button
				type="button"
				onclick={() => save(true)}
				disabled={saving || loading || !cfg}
				title="Сохранить настройки и заново собрать итоги выбранного дня"
				class="rounded border border-[#a9bb95]/60 bg-[#a9bb95]/15 px-3 py-1.5 text-[12px] text-[#dcebc8] transition hover:bg-[#a9bb95]/25 disabled:opacity-50 max-sm:min-h-10"
			>
				Сохранить и пересобрать
			</button>
		</div>
	</div>
</div>
