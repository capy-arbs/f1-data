<script lang="ts">
  import type { TowerRow } from './types';
  import { COMPOUND_LETTER } from './format';

  let {
    rows,
    totalLaps,
    currentLap,
    highlight = [],
  }: { rows: TowerRow[]; totalLaps: number | null; currentLap: number | null; highlight?: number[] } = $props();

  // Lap axis: race distance when known, else however far the longest stint reaches.
  const span = $derived(
    Math.max(totalLaps ?? 0, ...rows.flatMap((r) => r.stints.map((s) => s.to ?? 0)), 1),
  );
  const pct = (lap: number) => ((lap - 1) / span) * 100;
  const ticks = $derived(Array.from({ length: Math.floor(span / 10) }, (_, i) => (i + 1) * 10));

  const name = (c: string | null) => (c ? c.charAt(0) + c.slice(1).toLowerCase() : 'Unknown');
  function describe(r: TowerRow): string {
    if (!r.stints.length) return `${r.tla}: no tyre data`;
    return `${r.tla}: ` + r.stints
      .map((s) => `${name(s.compound)} laps ${s.from} to ${s.to}${s.age_start ? `, ${s.age_start} laps old when fitted` : ''}`)
      .join('; ');
  }
</script>

<section aria-labelledby="strategy-title" class="strategy">
  <div class="head">
    <h2 class="section" id="strategy-title">Tyre strategy</h2>
    <p class="legend"><span class="swatch used" aria-hidden="true"></span>Striped: used set when fitted.{currentLap ? ' Red line: current lap.' : ''}</p>
  </div>
  <div class="chart" class:no-now={!currentLap} style="--now: {currentLap ? pct(currentLap) : 0}%">
    <div class="axis" aria-hidden="true">
      <span class="lbl"></span>
      <div class="track">
        {#each ticks as t (t)}<span class="tick mono" style="left: {pct(t)}%">{t}</span>{/each}
      </div>
    </div>
    <ol class="rows">
      {#each rows as r (r.num)}
        <li class="row" class:hl={highlight.includes(r.num)} class:out={r.state === 'retired'}>
          <span class="lbl" aria-hidden="true"><span class="pos mono">{r.pos}</span>{r.tla}</span>
          <span class="visually-hidden">{describe(r)}</span>
          <div class="track" aria-hidden="true">
            {#each r.stints as s, i (i)}
              {#if s.from != null && s.to != null}
                <span
                  class="stint tyre-{(s.compound ?? 'unknown').toLowerCase()}"
                  class:used={!!s.age_start}
                  style="left: {pct(s.from)}%; width: {Math.max(((s.to - s.from + 1) / span) * 100, 0.6)}%"
                  title="{name(s.compound)}, laps {s.from}-{s.to}{s.age_start ? ` (used, ${s.age_start} laps)` : ''}"
                >{s.to - s.from >= 3 ? (COMPOUND_LETTER[s.compound ?? ''] ?? '?') : ''}</span>
              {/if}
            {/each}
          </div>
        </li>
      {/each}
    </ol>
  </div>
</section>

<style>
  .strategy { padding: 0 var(--space-6) var(--space-6); max-width: 100rem; margin: 0 auto; }
  .head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: var(--space-3); }
  .legend { margin: 0 0 var(--space-2); font-size: 0.75rem; color: var(--text-muted); display: inline-flex; align-items: center; gap: var(--space-2); }
  .swatch { display: inline-block; width: 1.25rem; height: 0.75rem; border-radius: 0.1875rem; background-color: var(--tyre-medium); }
  .swatch.used { background-image: repeating-linear-gradient(135deg, transparent 0 0.25rem, rgb(0 0 0 / 0.22) 0.25rem 0.375rem); }
  .chart { display: grid; gap: 0.1875rem; }
  .axis, .row { display: grid; grid-template-columns: 4.5rem minmax(0, 1fr); align-items: center; gap: var(--space-2); }
  .track { position: relative; height: 1.125rem; }
  .axis .track { height: 1rem; }
  /* current-lap marker, drawn on every row so it reads as one line */
  .chart.no-now .rows .track::after { display: none; }
  .rows .track::after {
    content: ''; position: absolute; top: -0.125rem; bottom: -0.125rem; left: var(--now);
    width: 0.125rem; background: var(--red); opacity: 0.8;
  }
  .tick { position: absolute; transform: translateX(-50%); font-size: 0.6875rem; color: var(--text-muted); }
  .rows { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.1875rem; }
  .lbl { font-weight: 700; font-size: 0.8125rem; letter-spacing: 0.04em; display: inline-flex; gap: var(--space-2); }
  .pos { color: var(--text-muted); font-weight: 400; min-width: 1.25rem; text-align: right; }
  .row.hl .lbl { text-decoration: underline; text-decoration-color: var(--red); text-underline-offset: 0.3em; text-decoration-thickness: 0.125rem; }
  .row.out .lbl { color: var(--text-muted); }

  .stint {
    position: absolute; top: 0; bottom: 0; border-radius: 0.1875rem;
    display: flex; align-items: center; justify-content: center;
    font-size: 0.6875rem; font-weight: 800; color: #0a0b0f;
    border-right: 0.125rem solid var(--bg);
  }
  .stint.used { background-image: repeating-linear-gradient(135deg, transparent 0 0.25rem, rgb(0 0 0 / 0.22) 0.25rem 0.375rem); }
  .tyre-soft { background-color: var(--tyre-soft); }
  .tyre-medium { background-color: var(--tyre-medium); }
  .tyre-hard { background-color: var(--tyre-hard); }
  .tyre-intermediate { background-color: var(--tyre-inter); }
  .tyre-wet { background-color: var(--tyre-wet); }
  .tyre-unknown { background-color: var(--line); color: var(--text); }

  @media (max-width: 64rem) { .strategy { padding: 0 var(--space-4) var(--space-4); } }
</style>
