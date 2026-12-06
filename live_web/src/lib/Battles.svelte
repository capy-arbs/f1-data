<script lang="ts">
  import { fade } from 'svelte/transition';
  import type { Battle, TowerRow } from './types';
  import { secs } from './format';
  import { motionMs } from './motion';

  let {
    battles,
    rows,
    favourites,
    onfavourites,
    ondetails,
    ended = false,
  }: {
    battles: Battle[];
    rows: TowerRow[];
    favourites: number[];
    onfavourites: (nums: number[]) => void;
    ondetails?: (chaser: number, target: number) => void;
    ended?: boolean;
  } = $props();

  const GAP_SCALE_S = 5;
  const DEFAULT_COUNT = 6;
  let showAll = $state(false);
  let picking = $state(false);

  const byNum = $derived(new Map(rows.map((r) => [r.num, r])));
  // Fixed order by position: each card keeps its slot and only its contents
  // change. Sorting by gap reshuffled the list every few seconds.
  const byPosition = $derived([...battles].sort((a, b) => a.for_pos - b.for_pos));
  const mine = $derived(
    byPosition.filter((b) => favourites.includes(b.chaser) || favourites.includes(b.target)),
  );
  const filtering = $derived(favourites.length > 0 && !showAll);
  const visible = $derived(
    filtering ? mine : showAll ? byPosition : byPosition.slice(0, DEFAULT_COUNT),
  );
  // Picker order is by team, so buttons don't move when positions change.
  const pickable = $derived(
    [...rows].sort((a, b) => a.team.localeCompare(b.team) || a.tla.localeCompare(b.tla)),
  );

  function toggle(num: number) {
    onfavourites(favourites.includes(num) ? favourites.filter((n) => n !== num) : [...favourites, num]);
  }

  function closing(b: Battle): { text: string; cls: string } {
    if (b.pace_delta == null) return { text: 'Pace not settled', cls: 'muted' };
    const v = Math.abs(b.pace_delta).toFixed(2);
    return b.pace_delta > 0
      ? { text: `Closing ${v} s/lap`, cls: 'closing' }
      : { text: `Dropping ${v} s/lap`, cls: 'muted' };
  }
</script>

<section aria-labelledby="battles-title">
  <div class="head">
    <h2 class="section" id="battles-title">{ended ? 'Final gaps' : 'Battles'}</h2>
    <button type="button" class="pick" aria-expanded={picking} aria-controls="driver-picker"
      onclick={() => (picking = !picking)}>
      {favourites.length ? `Your drivers (${favourites.length})` : 'Choose drivers'}
    </button>
  </div>

  {#if picking}
    <div id="driver-picker" class="picker" role="group" aria-label="Your drivers">
      {#each pickable as r (r.num)}
        <button type="button" class="chip" style="--team: {r.colour}" aria-pressed={favourites.includes(r.num)}
          aria-label="{r.name}" onclick={() => toggle(r.num)}>{r.tla}</button>
      {/each}
      {#if favourites.length}
        <button type="button" class="clear" onclick={() => onfavourites([])}>Clear</button>
      {/if}
    </div>
  {/if}

  {#if filtering && mine.length === 0}
    <p class="muted empty">No battles involving your drivers right now.</p>
  {/if}

  <ol class="cards">
    {#each visible as b (b.for_pos)}
      {@const chaser = byNum.get(b.chaser)}
      {@const target = byNum.get(b.target)}
      {@const c = closing(b)}
      <li class="card" transition:fade={{ duration: motionMs(200) }}>
        <div class="card-top">
          <span class="for">Fight for P{b.for_pos}</span>
          {#if ondetails && !ended}
            <button type="button" class="details" onclick={() => ondetails(b.chaser, b.target)}
              aria-label="Time to Strike details for {chaser?.tla} chasing {target?.tla}">Details</button>
          {/if}
        </div>

        <div class="pair">
          <span class="drv" class:fav={favourites.includes(b.chaser)} style="--team: {chaser?.colour}">{chaser?.tla}</span>
          <span class="arrow" aria-hidden="true">→</span>
          <span class="visually-hidden">chasing</span>
          <span class="drv" class:fav={favourites.includes(b.target)} style="--team: {target?.colour}">{target?.tla}</span>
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
  {#if favourites.length}
    <button type="button" class="more" aria-pressed={showAll} onclick={() => (showAll = !showAll)}>
      {showAll ? 'Show only your drivers' : `Show all ${battles.length}`}
    </button>
  {:else if battles.length > DEFAULT_COUNT}
    <button type="button" class="more" aria-expanded={showAll} onclick={() => (showAll = !showAll)}>
      {showAll ? `Show top ${DEFAULT_COUNT}` : `Show all ${battles.length}`}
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
  .head { display: flex; justify-content: space-between; align-items: baseline; gap: var(--space-3); }
  .pick, .clear {
    background: transparent; border: 1px solid var(--line); border-radius: 1rem;
    padding: 0.125rem var(--space-3); font-size: 0.75rem; color: var(--text-muted);
  }
  .pick[aria-expanded='true'] { color: var(--text); border-color: var(--text-muted); }
  .picker { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-bottom: var(--space-3); }
  .chip {
    background: var(--surface); color: var(--text-muted); border: 1px solid var(--line);
    border-left: 0.25rem solid var(--team); border-radius: var(--radius);
    padding: var(--space-1) var(--space-2); font-weight: 700; font-size: 0.8125rem; letter-spacing: 0.04em;
  }
  .chip[aria-pressed='true'] { color: var(--text); background: var(--surface-2); border-color: var(--text); border-left-color: var(--team); }
  .card-top { display: flex; justify-content: space-between; align-items: center; }
  .details {
    background: transparent; border: 1px solid var(--line); border-radius: 1rem;
    padding: 0 var(--space-3); font-size: 0.6875rem; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-muted);
  }
  .empty { font-size: 0.8125rem; margin: 0 0 var(--space-3); }
  .drv.fav { text-decoration: underline; text-decoration-color: var(--red); text-underline-offset: 0.3em; text-decoration-thickness: 0.125rem; }

  .for { font-size: 0.6875rem; font-weight: 700; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); }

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
