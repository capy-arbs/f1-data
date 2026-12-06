<script lang="ts">
  import Sessions from './Sessions.svelte';
  import type { RecordingInfo } from './types';

  let { onreplay }: { onreplay: (rec: RecordingInfo) => void } = $props();
  type SourceStatus = {
    mode: string;
    session: string | null;
    recording?: boolean;
    next_session?: { key: string; start: string } | null;
  };

  let status = $state<SourceStatus | null>(null);

  async function poll() {
    const res = await fetch('api/source');
    if (res.ok) status = await res.json();
  }

  $effect(() => {
    poll();
    const id = setInterval(poll, 30000);
    return () => clearInterval(id);
  });

  const when = (iso: string) =>
    new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })
      .format(new Date(iso));

  function until(iso: string): string {
    const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
    if (mins < 60) return `in ${Math.max(mins, 0)} min`;
    const hours = Math.round(mins / 60);
    if (hours < 48) return `in ${hours} h`;
    return `in ${Math.round(hours / 24)} days`;
  }

  // "2027|Australian Grand Prix|Race" -> "Australian Grand Prix, Race"
  const label = (key: string) => key.split('|').slice(1).join(', ');
</script>

<main class="idle">
  <h1>Box-Box Live</h1>
  {#if status?.recording}
    <p class="lead">{label(status.session ?? '')} is about to start. Timing appears as soon as the feed sends it.</p>
  {:else}
    <p class="lead">No session on track right now.</p>
    {#if status?.next_session}
      <p>
        Next: <strong>{label(status.next_session.key)}</strong><br />
        <time datetime={status.next_session.start}>{when(status.next_session.start)}</time>
        <span class="muted">({until(status.next_session.start)})</span>
      </p>
      <p class="muted">This page goes live on its own when the session starts.</p>
    {:else if status}
      <p>The next season's calendar isn't published yet. This page picks it up on its own and goes
        live when the first session starts.</p>
    {/if}
  {/if}

  <h2 class="section">Watch a past session</h2>
  <Sessions onpick={onreplay} />
</main>

<style>
  .idle { max-width: 40rem; margin: 0 auto; padding: 4rem var(--space-6); }
  .lead { font-size: 1.25rem; }
  .muted { color: var(--text-muted); }
</style>
