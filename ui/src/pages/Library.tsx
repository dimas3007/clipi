import React, {useState} from 'react';
import {api, LibraryItem} from '../api';
import {RegionChips, STYLE_LABEL, usePoll, useRegion, View} from '../shared';
import {regionCounts} from './Home';

type Kind = 'all' | LibraryItem['kind'];

function VideoCard({it, go}: {it: LibraryItem; go: (v: View) => void}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(it.caption || it.title);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked */
    }
  };
  return (
    <article className={it.vertical ? 'lib-card' : 'lib-card wide'}>
      <video src={it.video} poster={it.thumb || undefined} controls preload="none" playsInline className={it.vertical ? 'lib-video' : 'lib-video wide'} />
      <div className="lib-body">
        <div className="lib-tags">
          <span className={`tag tag-${it.kind}`}>{STYLE_LABEL[it.kind]}</span>
          {it.region !== 'unknown' && <span className="tag">{it.region === 'id' ? 'Indonesia' : 'International'}</span>}
        </div>
        <div className="lib-title">{it.title}</div>
        <div className="small muted">{it.credits.join(', ')}</div>
        <div className="lib-actions">
          <button className="btn" onClick={() => go({kind: 'project', id: it.project})}>
            Open project
          </button>
          <a className="btn" href={it.video} download>
            Download
          </a>
          <button className="btn" onClick={copy}>
            {copied ? 'Copied' : 'Copy caption'}
          </button>
          {it.txt && (
            <a className="link small" href={it.txt} target="_blank" rel="noreferrer">
              Upload texts
            </a>
          )}
        </div>
      </div>
    </article>
  );
}

export function Library({go}: {go: (v: View) => void}) {
  const {data} = usePoll(api.library, 8000);
  const [kind, setKind] = useState<Kind>('all');
  const [region, setRegion] = useRegion();
  const [query, setQuery] = useState('');
  const items = data || [];
  const inRegion = items.filter((i) => region === 'all' || i.region === region);
  const inKind = items.filter((i) => kind === 'all' || i.kind === kind);
  const counts: Record<string, number> = {all: inRegion.length};
  for (const i of inRegion) counts[i.kind] = (counts[i.kind] ?? 0) + 1;
  const q = query.trim().toLowerCase();
  const shown = items.filter(
    (i) =>
      (kind === 'all' || i.kind === kind) &&
      (region === 'all' || i.region === region) &&
      (!q || `${i.title} ${i.credits.join(' ')}`.toLowerCase().includes(q)),
  );
  return (
    <div className="page">
      <div className="section-head">
        <div>
          <h1>Library</h1>
          <p className="muted">Every rendered video, ready to download and post.</p>
        </div>
      </div>
      <div className="filters">
        <RegionChips value={region} onChange={setRegion} counts={regionCounts(inKind)} />
        <div className="chips" role="tablist" aria-label="Video type">
          {(['all', 'short', 'montage', 'countdown', 'longform'] as const).map((k) => (
            <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'chip active' : 'chip'} onClick={() => setKind(k)}>
              {k === 'all' ? 'All' : STYLE_LABEL[k] + 's'} <span className="chip-count">{counts[k] ?? 0}</span>
            </button>
          ))}
        </div>
        <div className="filters-right">
          <input className="search" placeholder="Search title or creator" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search videos" />
        </div>
      </div>
      <div className="lib-grid">
        {shown.map((it) => (
          <VideoCard key={it.video} it={it} go={go} />
        ))}
      </div>
      {data && !items.length && <p className="muted">Nothing rendered yet.</p>}
      {data && items.length > 0 && !shown.length && (
        <p className="muted">
          Nothing matches these filters.{' '}
          <button type="button" className="link" onClick={() => (setKind('all'), setRegion('all'), setQuery(''))}>
            Clear filters
          </button>
        </p>
      )}
    </div>
  );
}
