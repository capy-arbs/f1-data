<script lang="ts">
  import { recordingLabel, type RecordingInfo } from './types';

  let { onpick }: { onpick: (rec: RecordingInfo) => void } = $props();

  let recordings = $state<RecordingInfo[] | null>(null);
  let reason = $state<string | null>(null);

  $effect(() => {
    fetch('api/recordings')
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => {
        if (!body) return;
        recordings = body.recordings;
        reason = body.available ? null : body.reason;
      })
      .catch(() => {});
  });

  const date = (iso: string | null) =>
    iso ? new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso)) : '';

  // A recording that started late (the recorder joined mid-session) says so.
  const meta = (r: RecordingInfo) =>
    [date(r.start), r.first_lap && r.first_lap > 1 ? `laps ${r.first_lap} to ${r.last_lap} only` : '']
      .filter(Boolean).join(' · ');
</script>

{#if reason}
  <p class="muted">{reason}</p>
{:else if recordings?.length}
  <ul class="list">
    {#each recordings as r (r.id)}
      <li>
        <button type="button" onclick={() => onpick(r)}>
          <span class="name">{recordingLabel(r)}</span>
          <span class="meta">{meta(r)}</span>
        </button>
      </li>
    {/each}
  </ul>
{:else if recordings}
  <p class="muted">No recorded sessions yet.</p>
{/if}

<style>
  .list { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); }
  button {
    width: 100%; text-align: left; display: flex; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap;
    background: var(--surface); color: var(--text); border: 1px solid var(--line); border-radius: var(--radius);
    padding: var(--space-2) var(--space-3); font-size: 0.875rem;
  }
  button:hover { border-color: var(--text-muted); }
  .name { font-weight: 700; }
  .meta, .muted { color: var(--text-muted); font-size: 0.8125rem; }
</style>
