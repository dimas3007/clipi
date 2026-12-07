import React, {useEffect, useState} from 'react';
import {api} from './api';
import {Compile} from './pages/Compile';
import {Compilations} from './pages/Compilations';
import {Library} from './pages/Library';
import {Editor} from './pages/Editor';
import {Home} from './pages/Home';
import {Project} from './pages/Project';
import {Scout} from './pages/Scout';
import {usePoll, View} from './shared';

// Tiny hash router so the browser back button and reloads keep the current page.
function parse(hash: string): View {
  const [kind, id, idx] = hash.replace(/^#\/?/, '').split('/');
  if (kind === 'project' && id) return {kind: 'project', id};
  if (kind === 'editor' && id) return {kind: 'editor', id, idx: Number(idx) || 0};
  if (kind === 'scout') return {kind: 'scout'};
  if (kind === 'compile') return {kind: 'compile'};
  if (kind === 'compilations') return {kind: 'comps'};
  if (kind === 'library') return {kind: 'library'};
  return {kind: 'home'};
}

function toHash(v: View): string {
  if (v.kind === 'project') return `#/project/${v.id}`;
  if (v.kind === 'editor') return `#/editor/${v.id}/${v.idx}`;
  if (v.kind === 'home') return '#/';
  if (v.kind === 'comps') return '#/compilations';
  return `#/${v.kind}`;
}

function Logs() {
  const [open, setOpen] = useState(false);
  const {data} = usePoll(api.logs, 2500);
  const last = data?.[data.length - 1]?.replace('[clipper] ', '');
  return (
    <div className={open ? 'logs open' : 'logs'}>
      <button className="logtoggle" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? 'Close log' : 'Log'}
        {!open && last ? <span className="muted"> · {last}</span> : null}
      </button>
      {open && <pre>{(data || []).join('\n')}</pre>}
    </div>
  );
}

export function App() {
  const [view, setView] = useState<View>(() => parse(window.location.hash));
  const [compileUrls, setCompileUrls] = useState<string[] | undefined>();
  // Project/editor pages report whether they show a compilation, so the right nav tab lights up.
  const [inComp, setInComp] = useState(false);
  useEffect(() => {
    const on = (e: Event) => setInComp(!!(e as CustomEvent).detail);
    window.addEventListener('clipper:comp', on);
    return () => window.removeEventListener('clipper:comp', on);
  }, []);
  useEffect(() => {
    const on = () => setView(parse(window.location.hash));
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  const go = (v: View) => {
    if (v.kind === 'compile') setCompileUrls(v.urls);
    window.location.hash = toHash(v);
    setView(v);
    window.scrollTo(0, 0);
  };
  const nav: [View['kind'], string][] = [
    ['home', 'Sources'],
    ['comps', 'Compilations'],
    ['library', 'Library'],
    ['scout', 'Scout trending'],
  ];
  const active = view.kind === 'project' || view.kind === 'editor' ? (inComp ? 'comps' : 'home') : view.kind === 'compile' ? 'comps' : view.kind;
  return (
    <div className="app">
      <header className="topbar">
        <button className="brand" onClick={() => go({kind: 'home'})}>
          AI<span>Clipper</span>
        </button>
        <nav>
          {nav.map(([k, l]) => (
            <button key={k} className={active === k ? 'navlink active' : 'navlink'} onClick={() => go({kind: k} as View)}>
              {l}
            </button>
          ))}
        </nav>
      </header>
      <main>
        {view.kind === 'home' && <Home go={go} />}
        {view.kind === 'project' && <Project id={view.id} go={go} />}
        {view.kind === 'editor' && <Editor id={view.id} idx={view.idx} go={go} />}
        {view.kind === 'scout' && <Scout go={go} />}
        {view.kind === 'compile' && <Compile go={go} initialUrls={compileUrls} />}
        {view.kind === 'comps' && <Compilations go={go} />}
        {view.kind === 'library' && <Library go={go} />}
      </main>
      <Logs />
    </div>
  );
}
