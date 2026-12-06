<script lang="ts">
  import { flip } from 'svelte/animate';
  import type { Battle, TowerRow } from './types';
  import { secs } from './format';
  import { motionMs } from './motion';

  let {
    battles,
    rows,
    pinned,
    onpin,
    ended = false,
  }: {
    battles: Battle[];
    rows: TowerRow[];
    pinned: string | null;
    onpin: (key: string | null) => void;
    ended?: boolean;
  } = $props();

  const GAP_SCALE_S = 5;
  let showAll = $state(false);

  const byNum = $derived(new Map(rows.map((r) => [r.num, r])));
  const keyOf = (b: Battle) => `${b.chaser}-${b.target}`;

  const ordered = $derived(
    [...battles].sort((a, b) => {
      if (pinned) {
        if (keyOf(a) === pinned) return -1;
        if (keyOf(b) === pinned) return 1;
      }
      return (a.gap_s ?? Infinity) - (b.gap_s ?? Infinity);
    }),
  );
  const visible = $derived(showAll ? ordered : ordered.slice(0, 6));

  function closing(b: Battle): { text: string; cls: string } {
    if (b.pace_delta == null) return { text: 'Pace not settled', cls: 'muted' };
    const v = Math.abs(b.pace_delta).toFixed(2);
    return b.pace_delta > 0
      ? { text: `Closing ${v} s/lap`, cls: 'closing' }
      : { text: `Dropping ${v} s/lap`, cls: 'muted' };
  }
</script>

<section aria-labelledby="battles-title">
  <h2 class="section" id="battles-title">{ended ? 'Final gaps' : 'Battles'}</h2>
  <ol class="cards">
    {#each visible as b (keyOf(b))}
      {@const chaser = byNum.get(b.chaser)}
      {@const target = byNum.get(b.target)}
      {@const isPinned = pinned === keyOf(b)}
      {@const c = closing(b)}
      <li class="card" class:pinned={isPinned} animate:flip={{ duration: motionMs(450) }}>
        <div class="card-top">
          <span class="for">Fight for P{b.for_pos}</span>
          <button
            type="button"
            class="pin"
            aria-pressed={isPinned}
            aria-label="{isPinned ? 'Unpin' : 'Pin'} {chaser?.tla} chasing {target?.tla}"
            onclick={() => onpin(isPinned ? null : keyOf(b))}
          >{isPinned ? 'Pinned' : 'Pin'}</button>
        </div>

        <div class="pair">
          <span class="drv" style="--team: {chaser?.colour}">{chaser?.tla}</span>
          <span class="arrow" aria-hidden="true">→</span>
          <span class="visually-hidden">chasing</span>
          <span class="drv" style="--team: {target?.colour}">{target?.tla}</span>
          <span class="gap mono">{b.gap_s != null ? secs(b.gap_s) : '–'}</span>
        </div>

        <div class="meter" aria-hidden="true">
          <span
            class="fill"
            class:close={b.gap_s != null && b.gap_s <= 1}
            style="width: {b.gap_s != null ? Math.max(2, 100 - (Math.min(b.gap_s, GAP_SCALE_S) / GAP_SCALE_S) * 100) : 0}%"
          ></span>
        </div>

        {#if !ended}
        <div class="detail">
          <span class={c.cls}>{c.text}</span>
          <span class="eta">
            <strong>{b.eta}</strong>
            {#if b.eta_detail && b.laps_to_catch != null}<span class="muted">{b.eta_detail}</span>{/if}
          </span>
        </div>
        <div class="foot">
          <span class="conf conf-{b.confidence}">
            <span class="dot" aria-hidden="true"></span>{b.confidence === 'unknown' ? 'No prediction' : `${b.confidence} confidence`}
          </span>
          {#if b.laps_to_catch == null}<span class="muted verdict">{b.verdict}</span>{/if}
        </div>
        {/if}
      </li>
    {/each}
  </ol>
  {#if battles.length > 6}
    <button type="button" class="more" aria-expanded={showAll} onclick={() => (showAll = !showAll)}>
      {showAll ? 'Show closest 6' : `Show all ${battles.length}`}
    </button>
  {/if}
</section>

<style>
  .cards { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-3); }
  .card {
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
    padding: var(--space-3) var(--space-4); display: grid; gap: var(--space-2);
    transition: border-color var(--motion-fade);
  }
  .card.pinned { border-color: var(--red); }

  .card-top { display: flex; justify-content: space-between; align-items: center; }
  .for { font-size: 0.6875rem; font-weight: 700; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); }
  .pin {
    background: transparent; border: 1px solid var(--line); border-radius: 1rem;
    padding: 0.0625rem var(--space-3); font-size: 0.6875rem; letter-spacing: 0.06em; text-transform: uppercase;
    color: var(--text-muted);
  }
  .pin[aria-pressed='true'] { border-color: var(--red); color: var(--text); background: var(--surface-2); }

  .pair { display: flex; align-items: baseline; gap: var(--space-2); }
  .drv { font-weight: 700; font-size: 1.25rem; letter-spacing: 0.04em; border-left: 0.25rem solid var(--team); padding-left: var(--space-2); }
  .arrow { color: var(--text-muted); }
  .gap { margin-left: auto; font-size: 1.25rem; font-weight: 700; }

  .meter { height: 0.25rem; background: var(--line); border-radius: 0.125rem; overflow: hidden; }
  .fill { display: block; height: 100%; background: var(--text-muted); transition: width var(--motion-move) ease-out, background-color var(--motion-fade); }
  .fill.close { background: var(--red); }

  .detail { display: flex; justify-content: space-between; gap: var(--space-3); font-size: 0.8125rem; flex-wrap: wrap; }
  .eta { display: inline-flex; gap: var(--space-2); }
  .closing { color: var(--green); }
  .muted { color: var(--text-muted); }

  .foot { display: flex; justify-content: space-between; gap: var(--space-3); font-size: 0.75rem; }
  .verdict { text-align: right; }
  .conf { display: inline-flex; align-items: center; gap: var(--space-1); text-transform: capitalize; color: var(--text-muted); }
  .dot { width: 0.5rem; height: 0.5rem; border-radius: 50%; background: var(--line); }
  .conf-high .dot { background: var(--green); }
  .conf-medium .dot { background: var(--amber); }
  .conf-low .dot { background: var(--loss); }

  .more {
    margin-top: var(--space-3); width: 100%; background: transparent; border: 1px solid var(--line);
    border-radius: var(--radius); padding: var(--space-2); color: var(--text-muted); font-size: 0.8125rem;
  }
</style>
