import type { TowerRow } from './types';

export function lapTime(t: number | null): string {
  if (t == null) return '';
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  return m ? `${m}:${s.toFixed(3).padStart(6, '0')}` : s.toFixed(3);
}

export function secs(t: number | null, plus = true): string {
  if (t == null) return '';
  return `${plus && t >= 0 ? '+' : ''}${t.toFixed(3)}`;
}

export function clock(s: number | null): string {
  if (s == null) return '';
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(sec).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** What the gap column says for a row, in broadcast terms. */
export function gapText(row: TowerRow, mode: 'gap' | 'interval', racing = true): string {
  if (row.state === 'retired' || row.state === 'knocked_out') return 'OUT';
  if (racing && row.state === 'pit') return 'PIT';
  if (row.pos === 1) return racing ? 'LEADER' : row.gap_s === 0 ? 'FASTEST' : '';
  if (mode === 'interval') return row.interval_s != null ? secs(row.interval_s) : row.interval_raw;
  if (row.gap_s != null) return secs(row.gap_s);
  return row.gap_raw.replace(/\s+/g, ' ').trim();
}

export const COMPOUND_LETTER: Record<string, string> = {
  SOFT: 'S', MEDIUM: 'M', HARD: 'H', INTERMEDIATE: 'I', WET: 'W',
};
