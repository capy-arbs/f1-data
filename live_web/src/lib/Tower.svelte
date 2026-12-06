<script lang="ts">
  import { flip } from 'svelte/animate';
  import { isRacing, type SessionKind, type TowerRow } from './types';
  import { COMPOUND_LETTER, gapText, lapTime } from './format';
  import { motionMs } from './motion';

  let {
    rows,
    highlight = [],
    moved = {},
    kind = 'race',
  }: { rows: TowerRow[]; highlight?: number[]; moved?: Record<number, 'gained' | 'lost'>; kind?: SessionKind } = $props();

  // Practice, qualifying and testing rank on best laps: gaps are to the
  // fastest time, and there are no grid places or race stops to show.
  const racing = $derived(isRacing(kind));

  let mode = $state<'gap' | 'interval'>('interval');

  const STATE_LABEL: Record<string, string> = {
    pit: 'In pit lane', pit_out: 'Out lap', lapped: 'Lapped', retired: 'Retired',
  };
  const stateLabel = (row: TowerRow) =>
    row.state === 'knocked_out' ? (row.out_in ? `Out in Q${row.out_in}` : 'Knocked out') : STATE_LABEL[row.state];
</script>

<section class="tower" aria-labelledby="tower-title">
  <div class="tower-head">
    <h2 class="section" id="tower-title">Timing</h2>
    <div class="toggle" role="group" aria-label="Gap column shows">
      <button type="button" aria-pressed={mode === 'interval'} onclick={() => (mode = 'interval')}>Interval</button>
      <button type="button" aria-pressed={mode === 'gap'} onclick={() => (mode = 'gap')}>{racing ? 'Leader' : 'Fastest'}</button>
    </div>
  </div>

  <div class="scroll">
  <table class:timed={!racing}>
    <caption class="visually-hidden">Live running order</caption>
    <thead>
      <tr>
        <th scope="col" class="c-pos">Pos</th>
        <th scope="col" class="c-drv">Driver</th>
        <th scope="col" class="c-gap">{mode === 'interval' ? 'Interval' : 'Gap'}</th>
        {#if !racing}<th scope="col" class="c-best">Best lap</th>{/if}
        <th scope="col" class="c-last">Last lap</th>
        <th scope="col" class="c-sec"><span aria-hidden="true">S1 S2 S3</span><span class="visually-hidden">Sectors</span></th>
        <th scope="col" class="c-tyre">Tyre</th>
        {#if racing}
          <th scope="col" class="c-pits">Stops</th>
          <th scope="col" class="c-chg"><abbr title="Places gained or lost since the start">+/-</abbr></th>
        {:else}
          <th scope="col" class="c-pits">Laps</th>
        {/if}
      </tr>
    </thead>
    <tbody>
      {#each rows as row (row.num)}
        <tr
          animate:flip={{ duration: motionMs(450) }}
          class="state-{row.state}"
          class:hl={highlight.includes(row.num)}
          class:gained={moved[row.num] === 'gained'}
          class:lost={moved[row.num] === 'lost'}
          style="--team: {row.colour}"
        >
          <td class="c-pos mono">{row.state === 'retired' ? '' : row.pos}</td>
          <th scope="row" class="c-drv"><div class="cell">
            <span class="bar" aria-hidden="true"></span>
            <span class="tla">{row.tla}</span>
            {#if row.best_lap.fastest && racing}<span class="fl" title="Fastest lap of the race: {lapTime(row.best_lap.t)}">FL<span class="visually-hidden">, fastest lap {lapTime(row.best_lap.t)}</span></span>{/if}
            <span class="team">{row.team}</span>
            {#if stateLabel(row)}
              <span class="badge badge-{row.state}">{stateLabel(row)}</span>
            {/if}
          </div></th>
          <td class="c-gap mono" class:catching={row.catching && mode === 'interval'}>
            {gapText(row, mode, racing)}
          </td>
          {#if !racing}
            <td class="c-best mono" class:flag-overall={row.best_lap.fastest}>{lapTime(row.best_lap.t)}</td>
          {/if}
          <td class="c-last mono flag-{row.last_lap.flag}">
            {lapTime(row.last_lap.t)}
          </td>
          <td class="c-sec">
            <span class="sectors">
              {#each row.sectors as s, i}
                <span
                  class="sector flag-{s.flag}"
                  class:pending={!s.current}
                  title={s.t != null ? `Sector ${i + 1}: ${s.t.toFixed(3)}` : `Sector ${i + 1}`}
                ></span>
              {/each}
            </span>
            <span class="visually-hidden">
              {row.sectors.map((s, i) => `S${i + 1} ${s.t?.toFixed(3) ?? 'none'}${s.flag ? ` ${s.flag} best` : ''}`).join(', ')}
            </span>
          </td>
          <td class="c-tyre"><div class="cell">
            {#if row.tyre.compound && row.state !== 'retired'}
              <span class="tyre tyre-{row.tyre.compound.toLowerCase()}" title="{row.tyre.compound}{row.tyre.new === false ? ' (used set)' : ''}">
                {COMPOUND_LETTER[row.tyre.compound] ?? '?'}
              </span>
              <span class="mono age">{row.tyre.age ?? ''}</span>
              <span class="visually-hidden">{row.tyre.compound}, {row.tyre.age} laps old</span>
            {/if}
          </div></td>
          {#if !racing}
          <td class="c-pits mono">{row.laps ?? ''}</td>
          {:else}
          <td class="c-pits mono">{row.pits || ''}</td>
          <td class="c-chg mono">
            {#if row.pos_change != null && row.pos_change !== 0 && row.state !== 'retired'}
              <span class={row.pos_change > 0 ? 'up' : 'down'}>
                <span aria-hidden="true">{row.pos_change > 0 ? '▲' : '▼'}</span>{Math.abs(row.pos_change)}
                <span class="visually-hidden">{row.pos_change > 0 ? 'gained' : 'lost'}</span>
              </span>
            {/if}
          </td>
          {/if}
        </tr>
      {/each}
    </tbody>
  </table>
  </div>
</section>

<style>
  .tower-head { display: flex; align-items: center; justify-content: space-between; }

  .toggle { display: inline-flex; border: 1px solid var(--line); border-radius: var(--radius); overflow: hidden; }
  .toggle button {
    background: transparent; border: 0; padding: var(--space-1) var(--space-3);
    font-size: 0.75rem; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-muted);
  }
  .toggle button[aria-pressed='true'] { background: var(--surface-2); color: var(--text); }

  table { width: 100%; border-collapse: separate; border-spacing: 0 0.125rem; font-size: 0.9375rem; }
  thead th {
    font-size: 0.6875rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
    color: var(--text-muted); text-align: left; padding: 0 var(--space-2) var(--space-1);
  }
  tbody tr { background: var(--surface); height: var(--row-h); transition: background-color var(--motion-fade); }
  tbody tr.hl { background: var(--surface-2); }
  tbody tr.hl .tla { text-decoration: underline; text-decoration-color: var(--red); text-underline-offset: 0.3em; text-decoration-thickness: 0.125rem; }
  /* Overtake flash: a coloured inset edge that fades out. Colour is decorative;
     the change is also announced through the live region. */
  tbody tr.gained > :first-child { box-shadow: inset 0.25rem 0 0 var(--green); }
  tbody tr.lost > :first-child { box-shadow: inset 0.25rem 0 0 var(--loss); }
  tbody tr > :first-child { transition: box-shadow var(--motion-move) ease-out; }
  td, tbody th { padding: 0 var(--space-2); white-space: nowrap; text-align: left; font-weight: 400; }
  tbody tr > :first-child { border-radius: var(--radius) 0 0 var(--radius); }
  tbody tr > :last-child { border-radius: 0 var(--radius) var(--radius) 0; }

  .c-pos { width: 2.5rem; text-align: right; font-weight: 700; }
  .cell { display: flex; align-items: center; gap: var(--space-2); }
  .bar { width: 0.25rem; height: 1.25rem; border-radius: 0.125rem; background: var(--team); flex: none; }
  .tla { font-weight: 700; letter-spacing: 0.04em; min-width: 2.75rem; }
  .team { color: var(--text-muted); font-size: 0.75rem; overflow: hidden; text-overflow: ellipsis; max-width: 9rem; }

  .badge {
    font-size: 0.625rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
    padding: 0.0625rem var(--space-2); border-radius: 1rem; border: 1px solid currentColor;
  }
  .badge-pit, .badge-pit_out { color: var(--amber); }
  .badge-lapped { color: var(--text-muted); }
  .badge-retired { color: var(--loss); }
  .badge-knocked_out { color: var(--text-muted); }

  .c-gap { text-align: right; min-width: 6rem; }
  .c-gap.catching { color: var(--green); }
  .c-last, .c-best { text-align: right; }
  .c-best { font-weight: 600; }
  .flag-overall { color: var(--purple); }
  .flag-personal { color: var(--green); }
  .scroll { overflow-x: auto; container-type: inline-size; }
  /* Sized by the tower's own width, not the viewport: beside the battles in a
     narrow window (or framed inside Box-Box) the team name goes first; the
     colour bar still shows the team. */
  @container (max-width: 44rem) {
    .team, .timed .c-pits { display: none; }
  }
  .fl {
    font-size: 0.625rem; font-weight: 700; color: var(--bg);
    background: var(--purple); border-radius: 0.1875rem; padding: 0 0.1875rem; vertical-align: middle;
  }

  .sectors { display: inline-flex; gap: 0.1875rem; vertical-align: middle; }
  .sector { width: 1.25rem; height: 0.375rem; border-radius: 0.125rem; background: var(--amber); transition: background-color var(--motion-fade); }
  .sector.flag-personal { background: var(--green); }
  .sector.flag-overall { background: var(--purple); }
  .sector.pending { background: var(--line); }

    .tyre {
    display: inline-grid; place-items: center; width: 1.375rem; height: 1.375rem; border-radius: 50%;
    border: 0.1875rem solid var(--text-muted); font-size: 0.6875rem; font-weight: 700; line-height: 1;
  }
  .tyre-soft { border-color: var(--tyre-soft); }
  .tyre-medium { border-color: var(--tyre-medium); }
  .tyre-hard { border-color: var(--tyre-hard); }
  .tyre-intermediate { border-color: var(--tyre-inter); }
  .tyre-wet { border-color: var(--tyre-wet); }
  .age { color: var(--text-muted); font-size: 0.8125rem; min-width: 1.25rem; }

  .c-pits, .c-chg { text-align: right; width: 3rem; }
  .up { color: var(--green); }
  .down { color: var(--loss); }

  tr.state-retired, tr.state-knocked_out { color: var(--text-muted); }
  tr.state-retired .bar, tr.state-knocked_out .bar { background: var(--line); }

  @media (max-width: 48rem) {
    .team, .c-sec, .c-pits { display: none; }
    .c-gap { min-width: 4.5rem; }
  }
  @media (max-width: 30rem) {
    table { font-size: 0.875rem; }
    .c-last, .badge { display: none; }
    .c-pos { width: 1.75rem; }
    .tla { min-width: 2.5rem; }
  }
</style>
