import React, {useCallback, useEffect, useState} from 'react';
import {Player} from '@remotion/player';
import {Main} from '../../remotion/src/Main';
import {totalFrames} from '../../remotion/src/Root';
import type {Clip, MainProps} from '../../remotion/src/types';
import type {JobDetail, JobSummary} from './api';

export type View =
  | {kind: 'home'}
  | {kind: 'project'; id: string}
  | {kind: 'editor'; id: string; idx: number}
  | {kind: 'scout'}
  | {kind: 'compile'; urls?: string[]}
  | {kind: 'comps'}
  | {kind: 'library'};

export type Region = 'all' | 'id' | 'global';

/** Indonesia / International filter chips; the choice is shared by every list page. */
export function useRegion(): [Region, (r: Region) => void] {
  const [r, setR] = useState<Region>(() => {
    try {
      const v = localStorage.getItem('clipper.region');
      return v === 'id' || v === 'global' ? v : 'all';
    } catch {
      return 'all';
    }
  });
  const set = (v: Region) => {
    setR(v);
    try {
      localStorage.setItem('clipper.region', v);
    } catch {
      /* storage unavailable */
    }
  };
  return [r, set];
}

export function RegionChips({value, onChange, counts}: {value: Region; onChange: (r: Region) => void; counts?: Record<string, number>}) {
  const opts: [Region, string][] = [
    ['all', 'All regions'],
    ['id', 'Indonesia'],
    ['global', 'International'],
  ];
  return (
    <div className="chips" role="tablist" aria-label="Region">
      {opts.map(([k, l]) => (
        <button key={k} role="tab" aria-selected={value === k} className={value === k ? 'chip active' : 'chip'} onClick={() => onChange(k)}>
          {l}
          {counts ? <span className="chip-count"> {counts[k] ?? 0}</span> : null}
        </button>
      ))}
    </div>
  );
}

export const STYLE_LABEL: Record<string, string> = {
  countdown: 'Countdown',
  montage: 'Short montage',
  longform: 'Long video',
  short: 'Short',
};

export const fmt = (s: number) => {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return (h ? `${h}:${String(m).padStart(2, '0')}` : `${m}`) + `:${String(sec).padStart(2, '0')}`;
};

export const fmtPrecise = (s: number) => {
  const whole = Math.floor(s);
  return `${fmt(whole)}.${Math.round((s - whole) * 10)}`;
};

export const num = (n?: number | null) => (n == null ? '-' : n.toLocaleString('en-US'));

export const compact = (n?: number | null) => {
  if (n == null) return '-';
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace('.0', '')}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(0)}K`;
  return String(n);
};

export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    fn().then(
      (d) => {
        setData(d);
        setErr(null);
      },
      (e) => setErr(String(e.message || e)),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    setData(null);
    load();
    const t = setInterval(load, ms);
    return () => clearInterval(t);
  }, [load, ms]);
  return {data, err, reload: load};
}

// Pipeline stages grouped into the four steps the UI shows.
const STEPS: {label: string; stages: string[]}[] = [
  {label: 'Analyze', stages: ['queued', 'metadata', 'download_light', 'signals', 'transcript', 'analyze', 'search', 'analyzed']},
  {label: 'Pick moments', stages: ['agent', 'picked']},
  {label: 'Prepare clips', stages: ['waiting_video', 'video_ready', 'cut', 'prepared']},
  {label: 'Render', stages: ['render', 'done']},
];

export function stepOf(stage?: string) {
  const i = STEPS.findIndex((s) => s.stages.includes(stage || ''));
  return i < 0 ? 0 : i;
}

export function Steps({stage, state}: {stage?: string; state?: string}) {
  const cur = stepOf(stage);
  const done = state === 'done';
  return (
    <ol className="steps" aria-label="Progress">
      {STEPS.map((s, i) => {
        const st = done || i < cur ? 'done' : i === cur ? (state === 'error' ? 'error' : state === 'running' ? 'active' : 'done') : 'todo';
        return (
          <li key={s.label} className={`step step-${st}`}>
            <span className="dot" aria-hidden />
            {s.label}
          </li>
        );
      })}
    </ol>
  );
}

const STATE_LABEL: Record<string, string> = {running: 'Running', ready: 'Ready', waiting: 'Waiting', done: 'Done', error: 'Error'};

export function Pill({state, busy}: {state?: string; busy?: boolean}) {
  const s = busy ? 'running' : state || 'none';
  return <span className={`pill pill-${s}`}>{STATE_LABEL[s] || s}</span>;
}

export function thumbOf(j: {source_id?: string; extractor?: string} | JobSummary): string | null {
  return j.source_id && (j.extractor || '').toLowerCase().startsWith('youtube') ? `https://i.ytimg.com/vi/${j.source_id}/mqdefault.jpg` : null;
}

export function Preview({props, maxWidth}: {props: MainProps; maxWidth?: number}) {
  const vertical = props.height > props.width;
  return (
    <div className={vertical ? 'player vertical' : 'player horizontal'} style={maxWidth ? {maxWidth} : undefined}>
      <Player
        component={Main}
        inputProps={props}
        durationInFrames={totalFrames(props)}
        fps={props.fps}
        compositionWidth={props.width}
        compositionHeight={props.height}
        controls
        style={{width: '100%'}}
        acknowledgeRemotionLicense
      />
    </div>
  );
}

/** Props + clip for EDL index `idx` (each short has its own props file; a compilation shares one). */
export function propsFor(job: JobDetail, idx: number): {props: MainProps; clip: Clip; k: number; name: string} | null {
  for (const p of job.props) {
    const k = p.data.clips.findIndex((c) => c.meta?.edl_index === idx);
    if (k >= 0) return {props: p.data, clip: p.data.clips[k], k, name: p.name};
  }
  // Props built before edl_index existed: same order as the EDL.
  const legacy = job.props.every((p) => p.data.clips.every((c) => c.meta?.edl_index == null));
  if (!legacy) return null;
  if (job.props.length === 1 && job.props[0].data.clips.length > idx) {
    return {props: job.props[0].data, clip: job.props[0].data.clips[idx], k: idx, name: job.props[0].name};
  }
  const p = job.props[idx];
  return p ? {props: p.data, clip: p.data.clips[0], k: 0, name: p.name} : null;
}

export function ScoreBadge({score}: {score?: number}) {
  if (score == null) return null;
  const tier = score >= 8 ? 'hot' : score >= 6 ? 'warm' : 'cool';
  return (
    <span className={`score score-${tier}`} title="Agent viral-potential score (1-10)">
      {score.toFixed(1)}
    </span>
  );
}
