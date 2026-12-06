<script lang="ts">
  import Sessions from './Sessions.svelte';
  import type { RecordingInfo } from './types';

  let { onpick }: { onpick: (rec: RecordingInfo) => void } = $props();
  let open = $state(false);
</script>

<div class="past">
  <button type="button" aria-expanded={open} aria-controls="past-list" onclick={() => (open = !open)}>
    Watch a past session
  </button>
  {#if open}
    <div id="past-list" class="list"><Sessions onpick={(r) => { open = false; onpick(r); }} /></div>
  {/if}
</div>

<style>
  .past { padding: var(--space-2) var(--space-6); border-bottom: 1px solid var(--line); }
  .past > button {
    background: transparent; color: var(--text-muted); border: 1px solid var(--line); border-radius: 1rem;
    padding: 0.125rem var(--space-3); font-size: 0.75rem;
  }
  .past > button[aria-expanded='true'] { color: var(--text); border-color: var(--text-muted); }
  .list { margin-top: var(--space-2); max-width: 40rem; }
</style>
