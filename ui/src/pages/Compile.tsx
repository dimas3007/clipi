import React, {useState} from 'react';
import {api, JobSummary} from '../api';
import {fmt, usePoll, View} from '../shared';
import {OptionsFields} from './Home';

type Style = 'countdown' | 'montage' | 'longform';
type Focus = 'best' | 'first' | 'topic';
type SourceMode = 'search' | 'links' | 'projects';

// One-click starting points for the GTA 6 formats.
const PRESETS: {label: string; topic: string; style: Style; focus: Focus; minutes?: number; seconds?: number; sources: SourceMode}[] = [
  {label: 'Funny moments short', topic: 'Momen kocak Windah main GTA 6', style: 'montage', focus: 'best', seconds: 60, sources: 'projects'},
  {label: 'GTA 6 map reactions short', topic: 'Reaksi streamer lihat map GTA 6', style: 'montage', focus: 'topic', seconds: 60, sources: 'projects'},
  {label: 'One streamer playing GTA 6', topic: 'Momen Windah main GTA 6', style: 'longform', focus: 'best', minutes: 12, sources: 'projects'},
  {label: 'Streamer reactions playing GTA 6', topic: 'Reaksi streamer pertama kali main GTA 6', style: 'longform', focus: 'first', minutes: 15, sources: 'projects'},
  {label: 'GTA 6 features', topic: 'Fitur-fitur baru GTA 6 yang bikin streamer kaget', style: 'longform', focus: 'topic', minutes: 12, sources: 'projects'},
  {label: 'First reaction countdown', topic: 'first reaction gta 6', style: 'countdown', focus: 'first', sources: 'search'},
];

function ProjectPicker({sel, toggle}: {sel: string[]; toggle: (id: string) => void}) {
  const {data} = usePoll(api.jobs, 10000);
  const rows = (data || []).filter((j: JobSummary) => j.kind === 'job' && (j.duration || 0) > 0);
  if (!data) return <p className="muted small">Loading projects...</p>;
  if (!rows.length) return <p className="muted small">No analyzed projects yet. Add a stream on the Projects page first.</p>;
  return (
    <div className="pick-list" role="group" aria-label="Source projects">
      {rows.map((j) => (
        <label key={j.id} className={sel.includes(j.id) ? 'pick-row on' : 'pick-row'}>
          <input type="checkbox" checked={sel.includes(j.id)} onChange={() => toggle(j.id)} />
          <span className="pick-title">{j.title}</span>
          <span className="small muted">
            {j.channel} · {fmt(j.duration || 0)}
            {j.source ? ` · ${j.source}` : ''}
          </span>
        </label>
      ))}
    </div>
  );
}

export function Compile({go, initialUrls}: {go: (v: View) => void; initialUrls?: string[]}) {
  const [topic, setTopic] = useState('first reaction gta 6');
  const [style, setStyle] = useState<Style>('countdown');
  const [focus, setFocus] = useState<Focus>('best');
  const [minutes, setMinutes] = useState(12);
  const [seconds, setSeconds] = useState(60);
  const [srcMode, setSrcMode] = useState<SourceMode>(initialUrls?.length ? 'links' : 'search');
  const [urls, setUrls] = useState((initialUrls || []).join('\n'));
  const [picked, setPicked] = useState<string[]>([]);
  const [videos, setVideos] = useState(5);
  const [period, setPeriod] = useState('week');
  const [opts, setOpts] = useState<Record<string, any>>({mode: 'compilation', count: 'auto', format: 'horizontal', provider: 'claude', edit: 'advanced'});
  const [err, setErr] = useState('');
  const longform = style === 'longform';
  const montage = style === 'montage';

  const applyPreset = (p: (typeof PRESETS)[number]) => {
    setTopic(p.topic);
    setStyle(p.style);
    setFocus(p.focus);
    if (p.minutes) setMinutes(p.minutes);
    if (p.seconds) setSeconds(p.seconds);
    setSrcMode(p.sources);
    setOpts({...opts, format: p.style === 'longform' ? 'horizontal' : p.style === 'montage' ? 'auto' : opts.format});
  };

  const sources = srcMode === 'projects' ? picked : srcMode === 'links' ? urls.split('\n').filter((u) => u.trim()) : [];
  const ready = !!topic && (srcMode === 'search' || sources.length > 0);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    try {
      const r = await api.createCompilation({
        topic,
        search: srcMode === 'search',
        videos,
        period,
        sources,
        options: {...opts, mode: 'compilation', style, focus, target_minutes: Math.max(10, minutes), target_seconds: seconds, ...(longform || montage ? {count: 'auto'} : {})},
        auto: 'prepare',
      });
      go({kind: 'project', id: r.id});
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="page narrow">
      <button className="link back" onClick={() => go({kind: 'comps'})}>
        ← All compilations
      </button>
      <h1>New compilation</h1>
      <p className="muted">The agent picks moments from one or more streams and edits them into one video.</p>

      <div className="preset-row" aria-label="Presets">
        {PRESETS.map((p) => (
          <button key={p.label} type="button" className="chip" onClick={() => applyPreset(p)}>
            {p.label}
          </button>
        ))}
      </div>

      <form className="fields" onSubmit={submit}>
        <div className="segmented" role="radiogroup" aria-label="Video type">
          {(
            [
              ['countdown', 'Countdown compilation', 'auto'],
              ['montage', 'Short montage (multi-clip)', 'auto'],
              ['longform', 'Long video (YouTube, chapters)', 'horizontal'],
            ] as [Style, string, string][]
          ).map(([v, l, f]) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={style === v}
              className={style === v ? 'seg active' : 'seg'}
              onClick={() => {
                setStyle(v);
                setOpts({...opts, format: f});
              }}
            >
              {l}
            </button>
          ))}
        </div>
        <p className="small muted">
          {longform
            ? 'Horizontal video with longer segments (25 s to 3 min) grouped into chapters. The description gets YouTube chapter timestamps.'
            : montage
              ? 'One vertical short made of many quick cuts (3 to 15 s) on one theme, e.g. funny moments or map reactions. Works with one stream.'
              : 'Fast-paced countdown of short moments (3 to 60 s each), ranked #N to #1.'}
        </p>

        <label>
          Topic / title idea
          <input value={topic} onChange={(e) => setTopic(e.target.value)} />
        </label>

        <div className="grid-fields">
          <label>
            Which moments
            <select value={focus} onChange={(e) => setFocus(e.target.value as Focus)}>
              <option value="best">Best moments (chat, audio, replays)</option>
              <option value="first">First reactions (start of each stream)</option>
              <option value="topic">About the topic (searched in the transcript)</option>
            </select>
          </label>
          {montage && (
            <label>
              Target length (seconds)
              <input type="number" min={20} max={180} step={5} value={seconds} onChange={(e) => setSeconds(+e.target.value)} />
            </label>
          )}
          {longform && (
            <label>
              Target length (minutes, at least 10)
              <input type="number" min={10} max={60} value={minutes} onChange={(e) => setMinutes(Math.max(10, +e.target.value || 10))} />
            </label>
          )}
        </div>

        <div className="segmented" role="radiogroup" aria-label="Sources">
          {(
            [
              ['projects', 'My projects'],
              ['search', 'Auto search YouTube'],
              ['links', 'Paste links'],
            ] as [SourceMode, string][]
          ).map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={srcMode === v} className={srcMode === v ? 'seg active' : 'seg'} onClick={() => setSrcMode(v)}>
              {l}
            </button>
          ))}
        </div>
        {srcMode === 'projects' && (
          <ProjectPicker sel={picked} toggle={(id) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id])} />
        )}
        {srcMode === 'search' && (
          <div className="grid-fields">
            <label>
              Source video count
              <input type="number" value={videos} min={1} max={12} onChange={(e) => setVideos(+e.target.value)} />
            </label>
            <label>
              Period
              <select value={period} onChange={(e) => setPeriod(e.target.value)}>
                <option value="today">Today</option>
                <option value="week">This week</option>
              </select>
            </label>
          </div>
        )}
        {srcMode === 'links' && (
          <label>
            Source links (one per line)
            <textarea rows={6} value={urls} onChange={(e) => setUrls(e.target.value)} />
          </label>
        )}

        <OptionsFields opts={opts} set={setOpts} hide={longform || montage ? ['mode', 'count'] : ['mode']} />
        <button className="btn primary big" disabled={!ready}>
          {longform ? `Create ~${minutes} min video` : montage ? `Create ~${seconds} s short` : 'Create compilation'}
        </button>
        {err && <div className="error">{err}</div>}
      </form>
    </div>
  );
}
