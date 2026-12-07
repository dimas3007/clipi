import React, {useState} from 'react';
import {api, JobSummary} from '../api';
import {fmt, Pill, RegionChips, stepOf, STYLE_LABEL, thumbOf, usePoll, useRegion, View} from '../shared';

const FORMAT_OPTS: [string, string][] = [
  ['auto', 'Auto: facecam top + gameplay bottom'],
  ['vertical', '9:16 with blurred background'],
  ['crop', '9:16 center crop'],
  ['horizontal', '16:9 (regular YouTube)'],
];

export function BrandingField({value, onChange}: {value?: string; onChange: (v: string) => void}) {
  const [presets, setPresets] = useState<{id: string; name: string; channels: string[]}[]>([]);
  React.useEffect(() => {
    api.branding().then(setPresets, () => setPresets([]));
  }, []);
  return (
    <label>
      Branding / watermark
      <select value={value || 'auto'} onChange={(e) => onChange(e.target.value)}>
        <option value="auto">Auto (matches channel)</option>
        {presets.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.channels.length ? ` (auto: ${p.channels.join(', ')})` : ''}
          </option>
        ))}
        <option value="none">No branding</option>
      </select>
    </label>
  );
}

export function OptionsFields({opts, set, hide = []}: {opts: Record<string, any>; set: (o: Record<string, any>) => void; hide?: string[]}) {
  const f = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    set({...opts, [k]: e.target.value === '' ? undefined : e.target.value});
  return (
    <div className="grid-fields">
      {!hide.includes('mode') && (
        <label>
          Output type
          <select value={opts.mode || 'shorts'} onChange={f('mode')}>
            <option value="shorts">Separate shorts</option>
            <option value="compilation">One compilation video</option>
          </select>
        </label>
      )}
      {!hide.includes('count') && (
      <label>
        Clip count
        <select
          value={opts.count && opts.count !== 'auto' ? 'manual' : 'auto'}
          onChange={(e) => set({...opts, count: e.target.value === 'auto' ? 'auto' : 5})}
        >
          <option value="auto">Auto: all good moments</option>
          <option value="manual">Set manually</option>
        </select>
        {opts.count && opts.count !== 'auto' && (
          <input type="number" min={1} max={30} value={opts.count} onChange={(e) => set({...opts, count: +e.target.value})} aria-label="Clip count" />
        )}
      </label>
      )}
      <BrandingField value={opts.branding} onChange={(v) => set({...opts, branding: v})} />
      <label>
        Format
        <select value={opts.format || 'auto'} onChange={f('format')}>
          {FORMAT_OPTS.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </label>
      <label>
        Agent
        <select value={opts.provider || ''} onChange={f('provider')}>
          <option value="">Default (CLIPPER_PROVIDER in .env)</option>
          <option value="claude">Claude</option>
          <option value="gemini">Gemini (API key)</option>
          <option value="manual">Manual / via MCP</option>
        </select>
      </label>
      <label>
        Subtitle translation
        <select value={opts.translate || 'auto'} onChange={f('translate')}>
          <option value="auto">Auto (non-ID/EN to Indonesian)</option>
          <option value="id">Always Indonesian</option>
          <option value="en">Always English</option>
          <option value="none">Original language</option>
        </select>
      </label>
      <label>
        Edit mode
        <select value={opts.edit || 'simple'} onChange={f('edit')}>
          <option value="simple">Simple: hook + subtitle</option>
          <option value="advanced">Advanced: + SFX, memes, zoom, shake</option>
        </select>
      </label>
      <label>
        Hook, title, caption language
        <select value={opts.lang || 'auto'} onChange={f('lang')}>
          <option value="auto">Auto (ID for Indonesian creators, English otherwise)</option>
          <option value="Indonesia">Indonesian</option>
          <option value="English">English</option>
        </select>
      </label>
    </div>
  );
}

export function regionCounts(list: {region?: string}[]): Record<string, number> {
  const c: Record<string, number> = {all: list.length, id: 0, global: 0};
  for (const x of list) if (x.region === 'id' || x.region === 'global') c[x.region] += 1;
  return c;
}

const SOURCE_LABEL: Record<string, string> = {stream: 'Stream', clip: 'Clip', compilation: 'Compilation', live: 'Live'};

const STATUS_OF = (j: JobSummary) => (j.busy || j.state === 'running' ? 'running' : j.state === 'done' ? 'done' : j.state === 'error' ? 'error' : 'ready');

export function ProjectCard({j, open}: {j: JobSummary; open: () => void}) {
  const thumb = thumbOf(j);
  const step = stepOf(j.stage);
  const pct = j.state === 'done' ? 100 : Math.round(((step + (j.state === 'running' ? 0.5 : 1)) / 4) * 100);
  return (
    <button className="project" onClick={open}>
      <div className="project-thumb">
        {thumb || j.thumbnail ? (
          <img src={(thumb || j.thumbnail)!} alt="" loading="lazy" />
        ) : j.preview ? (
          <video src={`${j.preview}#t=1`} muted preload="metadata" playsInline />
        ) : (
          <div className="thumb-fallback">{j.kind === 'compilation' ? 'Compilation' : 'Video'}</div>
        )}
        <span className={`corner-tag tag-${j.kind === 'compilation' ? j.style || 'countdown' : j.source || 'clip'}`}>
          {j.kind === 'compilation' ? STYLE_LABEL[j.style || 'countdown'] : SOURCE_LABEL[j.source || 'clip']}
        </span>
        {j.duration ? <span className="corner">{fmt(j.duration)}</span> : null}
        {j.clips ? (
          <span className="corner left">
            {j.clips} clips{j.videos ? ` · ${j.videos} rendered` : ''}
          </span>
        ) : null}
      </div>
      <div className="project-body">
        <div className="project-title">{j.title}</div>
        <div className="project-meta">
          <Pill state={j.state} busy={j.busy} />
          <span className="muted">{j.channel || (j.kind === 'compilation' ? 'Compilation' : '')}</span>
        </div>
        {j.state === 'running' || j.busy ? (
          <div className="bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <span style={{width: `${pct}%`}} />
          </div>
        ) : null}
        {j.message ? <div className="project-msg">{j.message}</div> : null}
      </div>
    </button>
  );
}

export function Home({go}: {go: (v: View) => void}) {
  const {data: all} = usePoll(api.jobs, 3000);
  // Compilations, montages and long videos live on their own page; this page lists the sources.
  const jobs = all ? all.filter((j) => j.kind === 'job') : null;
  const made = all ? all.filter((j) => j.kind === 'compilation').length : 0;
  const [kind, setKind] = useState<'all' | 'stream' | 'clip' | 'live'>(() => {
    try {
      const k = localStorage.getItem('clipper.kind') as any;
      return ['stream', 'clip', 'live'].includes(k) ? k : 'all';
    } catch {
      return 'all';
    }
  });
  const [status, setStatus] = useState('all');
  const [region, setRegion] = useRegion();
  const [query, setQuery] = useState('');
  React.useEffect(() => {
    try {
      localStorage.setItem('clipper.kind', kind);
    } catch {
      /* storage unavailable */
    }
  }, [kind]);
  const inRegion = (jobs || []).filter((j) => region === 'all' || j.region === region);
  const inKind = (jobs || []).filter((j) => kind === 'all' || (j.source || 'clip') === kind);
  const counts: Record<string, number> = {all: inRegion.length};
  for (const j of inRegion) counts[j.source || 'clip'] = (counts[j.source || 'clip'] ?? 0) + 1;
  const clearFilters = () => {
    setKind('all');
    setRegion('all');
    setStatus('all');
    setQuery('');
  };
  const q = query.trim().toLowerCase();
  const shown = (jobs || []).filter(
    (j) =>
      (kind === 'all' || (j.source || 'clip') === kind) &&
      (region === 'all' || j.region === region) &&
      (status === 'all' || STATUS_OF(j) === status) &&
      (!q || `${j.title} ${j.channel || ''}`.toLowerCase().includes(q)),
  );
  const [url, setUrl] = useState('');
  const [showOpts, setShowOpts] = useState(false);
  const [opts, setOpts] = useState<Record<string, any>>({mode: 'shorts', count: 'auto', format: 'auto', provider: '', branding: 'auto'});
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr('');
    try {
      const r = live ? await api.startLive(url, opts, 600) : await api.createJob(url, opts, 'pick');
      setUrl('');
      go({kind: 'project', id: r.id});
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <section className="hero">
        <h1>Turn streams into viral clips</h1>
        <p className="muted">Paste a YouTube or Twitch link: a video, an hours-long VOD, or a live stream.</p>
        <form className="hero-form" onSubmit={submit}>
          <input
            className="hero-input"
            placeholder="https://www.youtube.com/watch?v=..."
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            aria-label="Video or stream link"
          />
          <button className="btn primary big" disabled={!url || busy}>
            {busy ? 'Starting...' : 'Make clips'}
          </button>
        </form>
        <div className="hero-row">
          <label className="check">
            <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Stream is LIVE (clips every 10 minutes)
          </label>
          <button type="button" className="link" onClick={() => setShowOpts(!showOpts)} aria-expanded={showOpts}>
            {showOpts ? 'Hide settings' : 'Settings'}
          </button>
        </div>
        {showOpts && <OptionsFields opts={opts} set={setOpts} />}
        {err && <div className="error">{err}</div>}
      </section>

      <section>
        <div className="section-head">
          <h2>Sources</h2>
          <span className="muted small">{jobs ? `${jobs.length} streams and clips` : ''}</span>
        </div>
        <p className="muted small section-note">
          Each stream or clip you add is a source project with its own shorts. Videos built from one or more sources (montages, countdowns, long
          videos) are under{' '}
          <button type="button" className="link" onClick={() => go({kind: 'comps'})}>
            Compilations ({made})
          </button>
          . Every rendered video is in the{' '}
          <button type="button" className="link" onClick={() => go({kind: 'library'})}>
            Library
          </button>
          .
        </p>
        <div className="filters">
          <RegionChips value={region} onChange={setRegion} counts={regionCounts(inKind)} />
          <div className="chips" role="tablist" aria-label="Project type">
            {(['all', 'stream', 'clip', 'live'] as const).map((k) => (
              <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'chip active' : 'chip'} onClick={() => setKind(k)}>
                {k === 'all' ? 'All' : SOURCE_LABEL[k] + 's'} <span className="chip-count">{counts[k] ?? 0}</span>
              </button>
            ))}
          </div>
          <div className="filters-right">
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="all">Any status</option>
              <option value="running">In progress</option>
              <option value="ready">Ready to edit</option>
              <option value="done">Rendered</option>
              <option value="error">Error</option>
            </select>
            <input className="search" placeholder="Search title or channel" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search projects" />
          </div>
        </div>
        <div className="projects">
          {shown.map((j) => (
            <ProjectCard key={j.id} j={j} open={() => go({kind: 'project', id: j.id})} />
          ))}
        </div>
        {jobs && jobs.length > 0 && !shown.length && (
          <p className="muted">
            Nothing matches these filters.{' '}
            <button type="button" className="link" onClick={clearFilters}>
              Clear filters
            </button>
          </p>
        )}
        {jobs && !jobs.length && <p className="muted">No projects yet. Paste a link above to start.</p>}
      </section>
    </div>
  );
}
