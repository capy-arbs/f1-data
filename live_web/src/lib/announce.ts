import type { View } from './types';

/** Screen-reader announcements for a view change: overtakes, retirements,
 *  track status and the finish. Gap changes are deliberately not announced. */
export function announcements(prev: View | null, next: View): string[] {
  if (!prev) return [];
  const out: string[] = [];
  const prevTrack = prev.session.track.code;
  if (next.session.track.code !== prevTrack) out.push(next.session.track.label);

  const before = new Map(prev.tower.map((r) => [r.num, r]));
  for (const r of next.tower) {
    const p = before.get(r.num);
    if (!p) continue;
    if (r.state === 'retired' && p.state !== 'retired') out.push(`${r.tla} has retired`);
    else if (r.state !== 'retired' && r.pos < p.pos && r.pos <= 10) {
      const passed = prev.tower.find((x) => x.pos === r.pos);
      if (passed && passed.num !== r.num) out.push(`${r.tla} passes ${passed.tla} for P${r.pos}`);
    }
  }
  const ended = (v: View) => ['Finished', 'Finalised'].includes(v.session.status ?? '');
  if (ended(next) && !ended(prev)) out.push('Chequered flag');
  return out.slice(0, 3);
}
