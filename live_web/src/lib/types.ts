// Mirrors live/view_model.py (VIEW_VERSION 2). The server owns every number;
// the UI only formats and animates.
export type Flag = 'overall' | 'personal' | null;
export type DriverState = 'running' | 'pit' | 'pit_out' | 'lapped' | 'retired' | 'knocked_out';
export type SessionKind = 'race' | 'sprint' | 'qualifying' | 'practice' | 'testing';
/** Race and sprint have battles and Time to Strike; the rest rank on best laps. */
export const isRacing = (kind: SessionKind | null | undefined) => kind === 'race' || kind === 'sprint';

export interface Sector { t: number | null; flag: Flag; current: boolean }

export interface TowerRow {
  pos: number; num: number; tla: string; name: string; team: string; colour: string;
  state: DriverState; grid: number | null; pos_change: number | null;
  gap_s: number | null; gap_raw: string; interval_s: number | null; interval_raw: string;
  catching: boolean; laps: number | null; pits: number; out_in: number | null;
  last_lap: { t: number | null; flag: Flag };
  best_lap: { t: number | null; lap: number | null; fastest: boolean };
  sectors: Sector[];
  tyre: { compound: string | null; age: number | null; new: boolean | null };
  stints: Stint[];
}

export interface Stint { compound: string | null; from: number | null; to: number | null; age_start: number | null }

export interface Battle {
  chaser: number; target: number; for_pos: number;
  gap_s: number | null; catching: boolean; pace_delta: number | null;
  laps_to_catch: number | null; on_lap: number | null;
  eta: string; eta_detail: string; verdict: string;
  confidence: 'high' | 'medium' | 'low' | 'unknown';
}

export interface RaceControlMsg {
  utc: string | null; lap: number | null; category: string; flag: string | null; message: string;
}

export interface View {
  v: number;
  feed_time: string | null;
  session: {
    event: string | null; circuit: string | null; name: string | null; type: string | null;
    kind: SessionKind; part: number | null;
    status: string | null;
    lap: { current: number | null; total: number | null };
    track: { code: string; label: string };
    clock: { remaining_s: number | null; running: boolean };
  };
  tower: TowerRow[];
  battles: Battle[];
  race_control: RaceControlMsg[];
  weather: {
    air_c: number | null; track_c: number | null; humidity_pct: number | null;
    wind_ms: number | null; wind_dir_deg: number | null; rain: boolean;
  } | null;
}

export interface RecordingInfo {
  id: string; event: string; session: string; start: string | null;
  first_lap: number | null; last_lap: number | null;
}

export const recordingLabel = (r: Pick<RecordingInfo, 'event' | 'session'>) => `${r.event}, ${r.session}`;
