import React, {useState} from 'react';
import {api} from '../api';
import {RegionChips, STYLE_LABEL, usePoll, useRegion, View} from '../shared';
import {ProjectCard, regionCounts} from './Home';

type StyleFilter = 'all' | 'montage' | 'countdown' | 'longform';

export function Compilations({go}: {go: (v: View) => void}) {
  const {data} = usePoll(api.jobs, 3000);
  const [style, setStyle] = useState<StyleFilter>('all');
  const [query, setQuery] = useState('');
  const [region, setRegion] = useRegion();
  const comps = (data || []).filter((j) => j.kind === 'compilation');
  const inRegion = comps.filter((c) => region === 'all' || c.region === region);
  const inStyle = comps.filter((c) => style === 'all' || (c.style || 'countdown') === style);
  const counts: Record<string, number> = {all: inRegion.length};
  for (const c of inRegion) counts[c.style || 'countdown'] = (counts[c.style || 'countdown'] ?? 0) + 1;
  const q = query.trim().toLowerCase();
  const shown = comps.filter(
    (c) => (style === 'all' || (c.style || 'countdown') === style) && (region === 'all' || c.region === region) && (!q || `${c.title} ${c.video_title || ''}`.toLowerCase().includes(q)),
  );
  return (
    <div className="page">
      <div className="section-head">
        <div>
          <h1>Compilations</h1>
          <p className="muted">Videos built from one or more sources: short montages, countdowns and long YouTube videos.</p>
        </div>
        <button className="btn primary big" onClick={() => go({kind: 'compile'})}>
          + New compilation
        </button>
      </div>
      <div className="filters">
        <RegionChips value={region} onChange={setRegion} counts={regionCounts(inStyle)} />
        <div className="chips" role="tablist" aria-label="Compilation type">
          {(['all', 'montage', 'countdown', 'longform'] as const).map((k) => (
            <button key={k} role="tab" aria-selected={style === k} className={style === k ? 'chip active' : 'chip'} onClick={() => setStyle(k)}>
              {k === 'all' ? 'All' : STYLE_LABEL[k]} <span className="chip-count">{counts[k] ?? 0}</span>
            </button>
          ))}
        </div>
        <div className="filters-right">
          <input className="search" placeholder="Search title" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search compilations" />
        </div>
      </div>
      <div className="projects">
        {shown.map((j) => (
          <ProjectCard key={j.id} j={j} open={() => go({kind: 'project', id: j.id})} />
        ))}
      </div>
      {data && !comps.length && <p className="muted">No compilations yet. Click "New compilation", or ask the agent on a source page.</p>}
      {data && comps.length > 0 && !shown.length && (
        <p className="muted">
          Nothing matches these filters.{' '}
          <button type="button" className="link" onClick={() => (setStyle('all'), setRegion('all'), setQuery(''))}>
            Clear filters
          </button>
        </p>
      )}
    </div>
  );
}
