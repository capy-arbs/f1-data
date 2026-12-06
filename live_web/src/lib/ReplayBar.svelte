<script lang="ts">
  type Status = {
    speed: number; paused: boolean; feed_time: string | null; progress: number;
    laps: number[]; segments: number[]; finished: boolean; build_ms: number;
  };

  let {
    base = 'api/replay',
    label = null,
    onexit,
  }: { base?: string; label?: string | null; onexit?: () => void } = $props();

  let status = $state<Status | null>(null);
  const SPEEDS = [1, 5, 20, 60];

  let timer: ReturnType<typeof setInterval> | undefined;

  async function send(body: Record<string, unknown> | null) {
    const res = await fetch(base, body
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : undefined);
    if (res.ok) status = await res.json();
    else if (res.status === 404) clearInterval(timer);   // no replay here (live mode, or it ended)
  }

  $effect(() => {
    send(null);
    timer = setInterval(() => send(null), 2000);
    return () => clearInterval(timer);
  });
</script>

{#if status}
  <nav class="replay" aria-label="Replay controls">
    <span class="tag">Replay</span>
    {#if label}<span class="label">{label}</span>{/if}
    <button type="button" onclick={() => send({ paused: !status!.paused })} aria-pressed={status.paused}>
      {status.paused ? 'Play' : 'Pause'}
    </button>
    <div class="speeds" role="group" aria-label="Playback speed">
      {#each SPEEDS as s (s)}
        <button type="button" aria-pressed={status.speed === s} onclick={() => send({ speed: s })}>{s}x</button>
      {/each}
    </div>
    {#if status.segments.length}
    <label>
      Jump to segment
      <select onchange={(e) => send({ segment: Number((e.currentTarget as HTMLSelectElement).value) })}>
        <option value="" selected disabled>–</option>
        {#each status.segments as part (part)}<option value={part}>Q{part}</option>{/each}
      </select>
    </label>
    {/if}
    {#if status.laps.length}
    <label>
      Jump to lap
      <select onchange={(e) => send({ lap: Number((e.currentTarget as HTMLSelectElement).value) })}>
        <option value="" selected disabled>–</option>
        {#each status.laps as lap (lap)}<option value={lap}>{lap}</option>{/each}
      </select>
    </label>
    {/if}
    <progress max="1" value={status.progress} aria-label="Position in recording"></progress>
    <span class="meta mono">{status.finished ? 'End of recording' : `view ${status.build_ms.toFixed(0)} ms`}</span>
    {#if onexit}<button type="button" class="exit" onclick={onexit}>Back to live</button>{/if}
  </nav>
{/if}

<style>
  .replay {
    display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3);
    padding: var(--space-2) var(--space-6); border-bottom: 1px solid var(--line); font-size: 0.8125rem;
  }
  .tag { font-size: 0.6875rem; font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase; color: var(--amber); }
  button, select {
    background: var(--surface); color: var(--text); border: 1px solid var(--line);
    border-radius: var(--radius); padding: var(--space-1) var(--space-3); font-size: 0.8125rem;
  }
  .speeds { display: inline-flex; }
  .speeds button { border-radius: 0; margin-left: -1px; }
  .speeds button:first-child { border-radius: var(--radius) 0 0 var(--radius); }
  .speeds button:last-child { border-radius: 0 var(--radius) var(--radius) 0; }
  button[aria-pressed='true'] { background: var(--surface-2); border-color: var(--text-muted); }
  label { display: inline-flex; align-items: center; gap: var(--space-2); color: var(--text-muted); }
  progress { flex: 1; min-width: 6rem; height: 0.375rem; accent-color: var(--red); }
  .meta { color: var(--text-muted); font-size: 0.75rem; }
  .label { font-weight: 700; }
  .exit { border-color: var(--red); }
</style>
