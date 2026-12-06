<script lang="ts">
  import Header from './lib/Header.svelte';
  import Tower from './lib/Tower.svelte';
  import Battles from './lib/Battles.svelte';
  import RaceControl from './lib/RaceControl.svelte';
  import ReplayBar from './lib/ReplayBar.svelte';
  import Idle from './lib/Idle.svelte';
  import Strategy from './lib/Strategy.svelte';
  import StrikeDetail from './lib/StrikeDetail.svelte';
  import PastSessions from './lib/PastSessions.svelte';
  import { tick } from 'svelte';
  import { announcements } from './lib/announce';
  import { connectStream, type Connection } from './lib/stream.svelte';
  import { isRacing, recordingLabel, type RecordingInfo, type View } from './lib/types';

  type FixtureEntry = { name: string; label: string };

  const FAV_KEY = 'boxbox.favourites';
  const STRIKE_KEY = 'boxbox.strikePair';
  const MOVE_FLASH_MS = 1500;
  const fixtureMode = new URL(location.href).searchParams.has('fixture');

  let fixtures = $state<FixtureEntry[]>([]);
  let current = $state<string>('');
  let view = $state<View | null>(null);
  let error = $state<string | null>(null);
  let favourites = $state<number[]>(readFavourites());
  let strikePair = $state<[number | null, number | null]>(readPair());
  let announcement = $state('');
  let connection = $state<Connection>('connecting');
  let moved = $state<Record<number, 'gained' | 'lost'>>({});
  // A past session this viewer is watching (their own replay on the server).
  let replay = $state<{ id: string; label: string } | null>(null);
  let notice = $state<string | null>(null);
  let starting = $state<string | null>(null);   // label of a replay being opened
  const api = $derived(replay ? `api/replays/${replay.id}` : 'api');

  const racing = $derived(isRacing(view?.session.kind));
  const sessionEnded = $derived(['Finished', 'Finalised', 'Ends'].includes(view?.session.status ?? ''));

  function readFavourites(): number[] {
    try {
      const v = JSON.parse(localStorage.getItem(FAV_KEY) ?? '[]');
      return Array.isArray(v) ? v.filter((n) => Number.isInteger(n)) : [];
    } catch {
      return [];
    }
  }

  function readPair(): [number | null, number | null] {
    try {
      const v = JSON.parse(localStorage.getItem(STRIKE_KEY) ?? 'null');
      return Array.isArray(v) && v.length === 2 ? [v[0] ?? null, v[1] ?? null] : [null, null];
    } catch {
      return [null, null];
    }
  }

  function setPair(pair: [number | null, number | null]) {
    strikePair = pair;
    localStorage.setItem(STRIKE_KEY, JSON.stringify(pair));
  }

  async function showDetails(chaser: number, target: number) {
    setPair([chaser, target]);
    await tick();
    const el = document.getElementById('strike');
    el?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
    el?.focus({ preventScroll: true });
  }

  function setFavourites(nums: number[]) {
    favourites = nums;
    localStorage.setItem(FAV_KEY, JSON.stringify(nums));
  }

  /** Single entry point for every new view: announcements, overtake flash. */
  function accept(next: View) {
    const said = announcements(view, next);
    if (said.length) announcement = said.join('. ');
    if (view) {
      const before = new Map(view.tower.map((r) => [r.num, r.pos]));
      const changes: Record<number, 'gained' | 'lost'> = {};
      for (const r of next.tower) {
        const p = before.get(r.num);
        if (p != null && r.state !== 'retired' && p !== r.pos) changes[r.num] = r.pos < p ? 'gained' : 'lost';
      }
      if (Object.keys(changes).length) {
        moved = { ...moved, ...changes };
        setTimeout(() => {
          const rest = { ...moved };
          for (const n of Object.keys(changes)) if (rest[+n] === changes[+n]) delete rest[+n];
          moved = rest;
        }, MOVE_FLASH_MS);
      }
    }
    view = next;
  }

  async function load(name: string) {
    try {
      const res = await fetch(`fixtures/${name}.json`);
      if (!res.ok) throw new Error(`${res.status} loading ${name}`);
      accept(await res.json());
      current = name;
      error = null;
      const url = new URL(location.href);
      url.searchParams.set('fixture', name);
      history.replaceState(null, '', url);
    } catch (e) {
      error = String(e);
    }
  }

  $effect(() => {
    if (fixtureMode) return;
    const url = replay ? `api/replays/${replay.id}/stream` : 'api/stream';
    view = null;
    moved = {};
    return connectStream(url, accept, (c) => {
      connection = c;
      if (c === 'closed' && replay) {
        notice = 'That replay ended after a while with no viewers. Pick it again to restart.';
        replay = null;
      }
    });
  });

  async function startReplay(rec: Pick<RecordingInfo, 'id' | 'event' | 'session'>, lap?: number) {
    if (starting) return;
    notice = null;
    starting = recordingLabel(rec);
    let res: Response;
    try {
      res = await fetch('api/replays', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ recording: rec.id, lap }),
      });
    } catch {
      notice = "Couldn't reach the server. Try again.";
      return;
    } finally {
      starting = null;
    }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      notice = body.error ?? `Couldn't start the replay (${res.status}).`;
      return;
    }
    replay = { id: body.id, label: recordingLabel(rec) };
    const url = new URL(location.href);
    url.searchParams.set('replay', rec.id);
    history.replaceState(null, '', url);
  }

  function exitReplay() {
    if (replay) fetch(`api/replays/${replay.id}`, { method: 'DELETE' }).catch(() => {});
    replay = null;
    const url = new URL(location.href);
    url.searchParams.delete('replay');
    history.replaceState(null, '', url);
  }

  // ?replay=<recording id> opens that session straight away (shareable link).
  const wantedReplay = new URL(location.href).searchParams.get('replay');
  if (!fixtureMode && wantedReplay) {
    fetch('api/recordings')
      .then((r) => r.json())
      .then((b) => {
        const rec = (b.recordings as RecordingInfo[]).find((r) => r.id === wantedReplay);
        if (rec) startReplay(rec);
        else notice = 'That recording is no longer available.';
      })
      .catch(() => {});
  }

  $effect(() => {
    if (!fixtureMode) return;
    fetch('fixtures/index.json')
      .then((r) => r.json())
      .then((list: FixtureEntry[]) => {
        fixtures = list;
        const wanted = new URL(location.href).searchParams.get('fixture');
        load(list.some((f) => f.name === wanted) ? wanted! : list[0].name);
      })
      .catch((e) => (error = String(e)));
  });

  const CONNECTION_LABEL: Record<Connection, string> = {
    connecting: 'Connecting to live feed…',
    live: 'Live feed connected',
    reconnecting: 'Connection lost, reconnecting…',
    closed: 'Stream closed',
  };

  function step(delta: number) {
    const i = fixtures.findIndex((f) => f.name === current);
    const next = fixtures[(i + delta + fixtures.length) % fixtures.length];
    if (next) load(next.name);
  }
</script>

<a class="skip" href="#timing">Skip to timing</a>

{#if starting}
  <p class="notice" role="status">Opening {starting}… The first viewer of a session waits a few seconds while it loads.</p>
{:else if notice}
  <p class="notice" role="status">{notice} <button type="button" onclick={() => (notice = null)}>Dismiss</button></p>
{/if}

{#if view && !fixtureMode && !replay && view.tower.length === 0}
  <Idle onreplay={startReplay} />
{:else if view}
  <Header
    {view}
    source={fixtureMode
      ? `Design preview: ${fixtures.find((f) => f.name === current)?.label ?? current}`
      : replay ? `Replay: ${replay.label}` : CONNECTION_LABEL[connection]}
  />

  {#if replay}
    {#key replay.id}<ReplayBar base={api} label={replay.label} onexit={exitReplay} />{/key}
  {:else if !fixtureMode}
    <ReplayBar />
    <PastSessions onpick={startReplay} />
  {/if}

  {#if fixtureMode}
  <nav class="fixtures" aria-label="Design fixtures">
    <button type="button" onclick={() => step(-1)} aria-label="Previous fixture">‹</button>
    <label>
      <span class="visually-hidden">Fixture</span>
      <select value={current} onchange={(e) => load((e.currentTarget as HTMLSelectElement).value)}>
        {#each fixtures as f (f.name)}<option value={f.name}>{f.label}</option>{/each}
      </select>
    </label>
    <button type="button" onclick={() => step(1)} aria-label="Next fixture">›</button>
  </nav>
  {/if}

  <main class="layout">
    <div class="main-col">
      <div id="timing" tabindex="-1"><Tower rows={view.tower} highlight={favourites} {moved} kind={view.session.kind} /></div>
      {#if !fixtureMode && racing}<StrikeDetail rows={view.tower} pair={strikePair} onpair={setPair} endpoint="{api}/strike" />{/if}
      <Strategy rows={view.tower} totalLaps={view.session.lap.total} currentLap={sessionEnded ? null : view.session.lap.current} highlight={favourites} />
    </div>
    <aside class="side">
      {#if racing}
      <Battles battles={view.battles} rows={view.tower} {favourites} onfavourites={setFavourites}
        ondetails={fixtureMode ? undefined : showDetails} ended={sessionEnded} />
      {/if}
      <RaceControl messages={view.race_control} />
    </aside>
  </main>
{:else if error}
  <p class="error" role="alert">Could not load data: {error}</p>
{:else}
  <p class="loading">{fixtureMode ? 'Loading…' : CONNECTION_LABEL[connection]}</p>
{/if}

<div class="visually-hidden" aria-live="polite" aria-atomic="true">{announcement}</div>

<style>
  .skip { position: absolute; left: -100rem; top: var(--space-2); background: var(--surface-2); padding: var(--space-2) var(--space-3); z-index: 10; }
  .skip:focus { left: var(--space-2); }

  .fixtures {
    display: flex; align-items: center; gap: var(--space-2); justify-content: flex-end;
    padding: var(--space-2) var(--space-6); border-bottom: 1px solid var(--line); background: var(--bg);
  }
  .fixtures button, .fixtures select {
    background: var(--surface); color: var(--text); border: 1px solid var(--line);
    border-radius: var(--radius); padding: var(--space-1) var(--space-3); font-size: 0.8125rem;
  }

  .layout {
    display: grid; grid-template-columns: minmax(0, 2fr) minmax(18rem, 1fr);
    gap: var(--space-6); padding: var(--space-6); max-width: 100rem; margin: 0 auto;
  }
  .main-col, .side { display: grid; gap: var(--space-6); align-content: start; min-width: 0; }
  #timing:focus { outline: none; }

  @media (max-width: 64rem) {
    .layout { grid-template-columns: minmax(0, 1fr); padding: var(--space-4); }
  }

  .error, .loading { padding: var(--space-6); }
  .notice {
    margin: 0; padding: var(--space-2) var(--space-6); background: var(--surface-2); border-bottom: 1px solid var(--line);
    font-size: 0.875rem; display: flex; gap: var(--space-3); align-items: center; flex-wrap: wrap;
  }
  .notice button {
    background: transparent; color: var(--text-muted); border: 1px solid var(--line);
    border-radius: var(--radius); padding: 0 var(--space-2); font-size: 0.75rem;
  }
  .error { color: var(--red-text); }
</style>
