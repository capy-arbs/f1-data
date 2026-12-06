<script lang="ts">
  import type { RaceControlMsg } from './types';

  let { messages }: { messages: RaceControlMsg[] } = $props();

  function time(utc: string | null): string {
    if (!utc) return '';
    const d = new Date(utc.endsWith('Z') ? utc : `${utc}Z`);
    return d.toISOString().slice(11, 16);
  }
</script>

<section aria-labelledby="rc-title">
  <h2 class="section" id="rc-title">Race control</h2>
  <ol class="feed">
    {#each messages.slice(0, 10) as m (`${m.utc}-${m.message}`)}
      <li>
        <span class="meta mono">{time(m.utc)}{m.lap ? ` · L${m.lap}` : ''}</span>
        {#if m.flag}<span class="flag flag-{m.flag.toLowerCase().replace(/\s+/g, '-')}">{m.flag}</span>{/if}
        <span class="msg">{m.message}</span>
      </li>
    {:else}
      <li class="meta">No messages yet</li>
    {/each}
  </ol>
</section>

<style>
  .feed { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); font-size: 0.8125rem; }
  li { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-2); padding-bottom: var(--space-2); border-bottom: 1px solid var(--line); }
  .meta { color: var(--text-muted); font-size: 0.75rem; }
  .msg { flex-basis: 100%; }
  .flag {
    font-size: 0.625rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
    padding: 0 var(--space-1); border-radius: 0.1875rem; border: 1px solid currentColor; color: var(--text-muted);
  }
  .flag-green, .flag-clear { color: var(--green); }
  .flag-yellow, .flag-double-yellow { color: var(--amber); }
  .flag-red { color: var(--red-text); }
  .flag-blue { color: var(--tyre-wet); }
  .flag-chequered, .flag-black-and-white { color: var(--text); }
</style>
