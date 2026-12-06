<script lang="ts">
  import type { View } from './types';
  import { clock } from './format';

  let { view, source }: { view: View; source: string } = $props();

  const s = $derived(view.session);
  const ended = $derived(['Finished', 'Finalised', 'Ends'].includes(s.status ?? ''));
  const w = $derived(view.weather);
</script>

<header class="bar">
  <div class="title">
    <p class="event">{s.event ?? 'No session'}</p>
    <h1>{s.name ?? ''}</h1>
  </div>

  {#if s.part}
    <p class="lap mono">
      <span class="lbl">Segment</span>
      <strong>Q{s.part}</strong>
    </p>
  {:else if s.lap.current != null}
    <p class="lap mono">
      <span class="visually-hidden">Lap {s.lap.current}{s.lap.total ? ` of ${s.lap.total}` : ''}</span>
      <span class="lbl" aria-hidden="true">Lap</span>
      <span aria-hidden="true"><strong>{s.lap.current}</strong>{#if s.lap.total}<span class="of">/&#8202;{s.lap.total}</span>{/if}</span>
    </p>
  {/if}

  <p class="track track-{s.track.code}">
    <span class="lamp" aria-hidden="true"></span>{s.track.label}
  </p>

  <p class="status">
    {#if ended}
      <span class="chip chip-ended">Finished</span>
    {:else if s.status === 'Started'}
      <span class="chip chip-live">Live</span>
      {#if s.clock.remaining_s != null}<span class="mono clock" title="Session time remaining">{clock(s.clock.remaining_s)}</span>{/if}
    {:else if s.status}
      <span class="chip">{s.status}</span>
    {/if}
  </p>

  {#if w}
    <dl class="weather">
      <div><dt>Track</dt><dd class="mono">{w.track_c?.toFixed(1)}°C</dd></div>
      <div><dt>Air</dt><dd class="mono">{w.air_c?.toFixed(1)}°C</dd></div>
      <div><dt>Humidity</dt><dd class="mono">{w.humidity_pct?.toFixed(0)}%</dd></div>
      <div><dt>Wind</dt><dd class="mono">{w.wind_ms?.toFixed(1)} m/s</dd></div>
      {#if w.rain}<div class="rain"><dt>Rain</dt><dd>Yes</dd></div>{/if}
    </dl>
  {/if}

  <p class="source">{source}</p>
</header>

<style>
  .bar {
    display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3) var(--space-6);
    padding: var(--space-3) var(--space-6); background: var(--surface);
    border-bottom: 0.1875rem solid var(--red);
  }
  p { margin: 0; }
  .title { margin-right: auto; }
  .event { font-size: 0.75rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); }
  h1 { margin: 0; font-size: 1.5rem; font-weight: 800; letter-spacing: 0.02em; text-transform: uppercase; }

  .lap { display: flex; align-items: baseline; gap: var(--space-2); }
  .lap .lbl { font-family: var(--font-ui); font-size: 0.75rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); }
  .lap strong { font-size: 1.75rem; }
  .lap .of { font-size: 1.125rem; color: var(--text-muted); margin-left: var(--space-1); }

  .track { display: inline-flex; align-items: center; gap: var(--space-2); font-weight: 600; font-size: 0.875rem; }
  .lamp { width: 0.75rem; height: 0.75rem; border-radius: 50%; background: var(--text-muted); }
  .track-green .lamp { background: var(--green); }
  .track-yellow .lamp, .track-vsc .lamp, .track-vsc_ending .lamp, .track-sc .lamp { background: var(--amber); }
  .track-red .lamp { background: var(--red); }
  .track-sc, .track-vsc, .track-yellow { color: var(--amber); }
  .track-red { color: var(--red-text); }

  .status { display: inline-flex; align-items: center; gap: var(--space-2); }
  .chip {
    font-size: 0.6875rem; font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase;
    padding: 0.125rem var(--space-2); border-radius: 0.25rem; background: var(--surface-2);
  }
  .chip-live { background: var(--red); color: #fff; }
  .chip-ended { background: var(--text); color: var(--bg); }
  .clock { font-size: 0.9375rem; }

  .weather { display: flex; gap: var(--space-4); margin: 0; }
  .weather div { display: grid; }
  dt { font-size: 0.625rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); }
  dd { margin: 0; font-size: 0.875rem; }
  .rain dd { color: var(--tyre-wet); font-weight: 700; }

  .source { font-size: 0.6875rem; color: var(--text-muted); }
</style>
