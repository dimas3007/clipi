import React, {useState} from 'react';
import {api, ScoutItem} from '../api';
import {compact, fmt, usePoll, View} from '../shared';

function Row({it, sel, toggle, clip}: {it: ScoutItem; sel: boolean; toggle: () => void; clip: () => void}) {
  return (
    <div className="scout-row">
      <input type="checkbox" disabled={it.live} checked={sel} onChange={toggle} aria-label="Select for compilation" />
      <div className="scout-thumb">
        {it.platform === 'youtube' ? <img src={`https://i.ytimg.com/vi/${it.id}/mqdefault.jpg`} alt="" loading="lazy" /> : <div className="thumb-fallback">Twitch</div>}
        {it.live ? <span className="corner live">LIVE</span> : it.duration ? <span className="corner">{fmt(it.duration)}</span> : null}
      </div>
      <div className="scout-info">
        <div className="scout-title">
          <a href={it.url} target="_blank" rel="noreferrer">
            {it.title}
          </a>
        </div>
        <div className="small muted">
          {it.watchlist && <span className="tag">watchlist</span>} {it.channel}
        </div>
      </div>
      <div className="scout-stats">
        <b>{it.live ? `${compact(it.viewers)} watching` : `${compact(it.views)} views`}</b>
        {it.velocity_per_hour ? <span className="small hot">+{compact(it.velocity_per_hour)}/hr</span> : null}
        {it.competition != null ? <span className="small muted">{it.competition} other clippers</span> : null}
      </div>
      <div className="scout-score mono">{it.score}</div>
      <button className="btn" onClick={clip}>
        {it.live ? 'Clip live' : 'Clip'}
      </button>
    </div>
  );
}

export function Scout({go}: {go: (v: View) => void}) {
  const {data, reload} = usePoll(api.scout, 4000);
  const [region, setRegion] = useState('all');
  const [competition, setCompetition] = useState(false);
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [msg, setMsg] = useState('');
  const items = data?.items || [];
  const clip = async (it: ScoutItem) => {
    try {
      const r = it.live ? await api.startLive(it.url, {count: 2}, 600) : await api.createJob(it.url, {count: 5, format: 'auto'}, 'pick');
      go({kind: 'project', id: r.id});
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const groups: [string, string][] = [
    ['id', 'Indonesia'],
    ['global', 'International'],
  ];
  const picked = items.filter((i) => sel[i.url] && !i.live).map((i) => i.url);
  return (
    <div className="page">
      <div className="section-head">
        <h1>Scout trending</h1>
        {data?.time && <span className="muted small">Updated {new Date(data.time * 1000).toLocaleString('en-US')}</span>}
      </div>
      <div className="toolbar">
        <select value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region">
          <option value="all">All regions</option>
          <option value="id">Indonesia</option>
          <option value="global">International</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={competition} onChange={(e) => setCompetition(e.target.checked)} /> Count other clippers
        </label>
        <button className="btn primary" disabled={data?.running} onClick={() => api.runScout(region, competition).then(reload, (e) => setMsg(e.message))}>
          {data?.running ? 'Searching... (1-2 min)' : 'Search now'}
        </button>
        <button className="btn" disabled={!picked.length} onClick={() => go({kind: 'compile', urls: picked})}>
          Compile {picked.length || ''} selected
        </button>
      </div>
      {msg && <div className="error">{msg}</div>}
      {groups.map(([r, label]) => {
        const rows = items.filter((i) => (i.region || 'global') === r);
        if (!rows.length) return null;
        return (
          <section key={r}>
            <h2>{label}</h2>
            <div className="scout-list">
              {rows.map((it) => (
                <Row key={it.url} it={it} sel={!!sel[it.url]} toggle={() => setSel({...sel, [it.url]: !sel[it.url]})} clip={() => clip(it)} />
              ))}
            </div>
          </section>
        );
      })}
      {!items.length && <p className="muted">No results yet. Click "Search now".</p>}
    </div>
  );
}
