<script lang="ts">
  import type { TowerRow } from './types';
  import { lapTime, secs, COMPOUND_LETTER } from './format';

  type Pair = [number | null, number | null];
  type Side = { num: number; tla: string; pace: number | null; deg: number | null; compound: string | null; tyre_age: number | null };
  type Detail = {
    chaser: Side; target: Side; gap_s: number | null; pace_delta: number | null;
    laps_to_catch: number | null; on_lap: number | null; laps_remaining: number | null;
    eta: string; eta_detail: string; verdict: string;
    confidence: 'high' | 'medium' | 'low' | 'unknown'; notes: string[];
  };

  let {
    rows,
    pair,
    onpair,
    endpoint = 'api/strike',
  }: {
    rows: TowerRow[];
    pair: Pair;
    onpair: (pair: Pair) => void;
    endpoint?: string;
  } = $props();

  const REFRESH_MS = 5000;
  let detail = $state<Detail | null>(null);
  let failed = $state(false);

  const byPos = $derived([...rows].sort((a, b) => a.pos - b.pos));
  const chaser = $derived(pair[0]);
  const target = $derived(pair[1]);

  $effect(() => {
    if (chaser == null || target == null || chaser === target) {
      detail = null;
      return;
    }
    const url = `${endpoint}?chaser=${chaser}&target=${target}`;
    let ctrl = new AbortController();
    const load = async () => {
      ctrl.abort();
      ctrl = new AbortController();
      try {
        const res = await fetch(url, { signal: ctrl.signal });
        if (!res.ok) throw new Error(String(res.status));
        detail = await res.json();
        failed = false;
      } catch (e) {
        if ((e as Error).name !== 'AbortError') failed = true;
      }
    };
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => { clearInterval(id); ctrl.abort(); };
  });

  function pick(which: 0 | 1, value: string) {
    const next: Pair = [chaser, target];
    next[which] = value ? Number(value) : null;
    onpair(next);
  }

  function wear(d: number | null): string {
    if (d == null) return '–';
    const v = d.toFixed(2);
    return v === '0.00' || v === '-0.00' ? '0.00 s/lap' : `${d > 0 ? '+' : ''}${v} s/lap`;
  }
  const tyre = (s: Side) => (s.compound ? `${COMPOUND_LETTER[s.compound] ?? '?'}, ${s.tyre_age ?? '?'} laps` : '–');
  const sameCar = $derived(chaser != null && chaser === target);
</script>

<section aria-labelledby="strike-title" id="strike" tabindex="-1">
  <h2 class="section" id="strike-title">Time to Strike</h2>
  <div class="pick">
    <label>
      <span class="visually-hidden">Chaser</span>
      <select value={chaser ?? ''} onchange={(e) => pick(0, e.currentTarget.value)}>
        <option value="">Chaser…</option>
        {#each byPos as r (r.num)}<option value={r.num}>P{r.pos} {r.tla}</option>{/each}
      </select>
    </label>
    <span class="muted">chasing</span>
    <label>
      <span class="visually-hidden">Target</span>
      <select value={target ?? ''} onchange={(e) => pick(1, e.currentTarget.value)}>
        <option value="">Target…</option>
        {#each byPos as r (r.num)}<option value={r.num}>P{r.pos} {r.tla}</option>{/each}
      </select>
    </label>
    <button type="button" class="swap" aria-label="Swap chaser and target" disabled={chaser == null || target == null}
      onclick={() => onpair([target, chaser])}>⇄</button>
  </div>

  {#if sameCar}
    <p class="muted">Pick two different drivers.</p>
  {:else if failed && !detail}
    <p class="muted" role="status">Couldn't load the prediction. Retrying…</p>
  {:else if detail}
    <div class="body">
    <div class="summary">
      <div class="result" aria-live="polite" aria-atomic="true">
        {#if detail.laps_to_catch != null}
          <p class="eta"><strong>{detail.eta}</strong> <span class="muted">{detail.eta_detail}</span></p>
        {/if}
        <p class="verdict">{detail.verdict}</p>
      </div>
      <p class="conf conf-{detail.confidence}">
        <span class="dot" aria-hidden="true"></span>{detail.confidence === 'unknown' ? 'No prediction' : `${detail.confidence} confidence`}
      </p>
      {#if detail.notes.length}
        <ul class="notes">{#each detail.notes as n, i (i)}<li>{n}</li>{/each}</ul>
      {/if}
    </div>
    <table>
      <caption class="visually-hidden">Inputs behind the prediction</caption>
      <thead>
        <tr><th scope="col"></th><th scope="col">{detail.chaser.tla}</th><th scope="col">{detail.target.tla}</th></tr>
      </thead>
      <tbody>
        <tr><th scope="row">Gap</th><td class="mono" colspan="2">{detail.gap_s != null ? secs(detail.gap_s) : '–'}</td></tr>
        <tr><th scope="row">Pace</th><td class="mono">{lapTime(detail.chaser.pace) || '–'}</td><td class="mono">{lapTime(detail.target.pace) || '–'}</td></tr>
        <tr><th scope="row">Tyre wear</th><td class="mono">{wear(detail.chaser.deg)}</td><td class="mono">{wear(detail.target.deg)}</td></tr>
        <tr><th scope="row">Tyres</th><td>{tyre(detail.chaser)}</td><td>{tyre(detail.target)}</td></tr>
      </tbody>
    </table>
    </div>
  {:else}
    <p class="muted">Pick any two drivers, or use Details on a battle.</p>
  {/if}
</section>

<style>
  section {
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: var(--space-3) var(--space-4);
    container-type: inline-size; scroll-margin-top: var(--space-4);
  }
  .summary { display: grid; gap: var(--space-2); align-content: start; }
  /* Under the tower there is room for the prediction and its inputs side by side. */
  @container (min-width: 40rem) {
    .body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: var(--space-6); align-items: start; }
    .body table { margin: 0; }
  }
  section:focus { outline: none; }
  .pick { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-bottom: var(--space-3); }
  select, .swap {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--line);
    border-radius: var(--radius); padding: var(--space-1) var(--space-2); font-size: 0.8125rem;
  }
  .swap:disabled { color: var(--text-muted); }
  .muted { color: var(--text-muted); font-size: 0.8125rem; }
  .result p { margin: 0; }
  .eta strong { font-size: 1.25rem; }
  .verdict { font-size: 0.875rem; margin-top: var(--space-1) !important; }
  table { width: 100%; border-collapse: collapse; margin: var(--space-3) 0; font-size: 0.8125rem; }
  th, td { text-align: left; padding: var(--space-1) var(--space-2); border-bottom: 1px solid var(--line); }
  thead th { color: var(--text-muted); font-weight: 700; letter-spacing: 0.04em; }
  tbody th { color: var(--text-muted); font-weight: 400; }
  .conf { display: inline-flex; align-items: center; gap: var(--space-1); text-transform: capitalize; color: var(--text-muted); font-size: 0.75rem; margin: 0; }
  .dot { width: 0.5rem; height: 0.5rem; border-radius: 50%; background: var(--line); }
  .conf-high .dot { background: var(--green); }
  .conf-medium .dot { background: var(--amber); }
  .conf-low .dot { background: var(--loss); }
  .notes { margin: var(--space-2) 0 0; padding-left: var(--space-4); font-size: 0.8125rem; color: var(--text-muted); display: grid; gap: var(--space-1); }
</style>
