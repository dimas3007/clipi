import React, {useEffect, useMemo, useState} from 'react';
import {api, Candidate, EdlClip, JobDetail, Output} from '../api';
import {fmt, num, Pill, Preview, propsFor, ScoreBadge, Steps, STYLE_LABEL, usePoll, View} from '../shared';
import {totalFrames} from '../../../remotion/src/Root';

const ASK_EXAMPLES = [
  'Find every time he gets chased by the police',
  'Make a 60 s short of his funniest moments',
  'Make a 45 s short of his reactions to the GTA 6 map',
  'Make a 12 minute YouTube video of the whole stream',
];

const ACTION_LABEL: Record<string, string> = {clips: 'New clips', montage: 'Short montage', countdown: 'Countdown', longform: 'Long video'};

function AgentBox({job, go, reload}: {job: JobDetail; go: (v: View) => void; reload: () => void}) {
  const [text, setText] = useState('');
  const [err, setErr] = useState('');
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    try {
      await api.ask(job.id, text);
      setText('');
      reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const reqs = job.requests || [];
  return (
    <section className="agent-box" aria-label="Agent mode">
      <form onSubmit={send} className="agent-form">
        <label htmlFor="agent-input" className="agent-label">
          Ask the agent
        </label>
        <div className="agent-row">
          <input
            id="agent-input"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="e.g. find every time he crashes a car, or make a 60 s short of his funniest moments"
          />
          <button className="btn primary" disabled={!text.trim() || job.asking}>
            {job.asking ? 'Working...' : 'Send'}
          </button>
        </div>
        {!reqs.length && (
          <div className="agent-examples">
            {ASK_EXAMPLES.map((x) => (
              <button key={x} type="button" className="chip" onClick={() => setText(x)}>
                {x}
              </button>
            ))}
          </div>
        )}
      </form>
      {err && <div className="error">{err}</div>}
      {reqs.slice(0, 4).map((r) => (
        <div key={r.id} className={`agent-req agent-${r.state}`}>
          <span className={`pill pill-${r.state === 'error' ? 'error' : r.state === 'done' ? 'done' : 'running'}`}>
            {r.state === 'running' ? 'Working' : r.state === 'done' ? 'Done' : 'Error'}
          </span>
          <div className="agent-req-body">
            <div className="agent-req-prompt">{r.prompt}</div>
            <div className="small muted">
              {r.plan ? `${ACTION_LABEL[r.plan.action] || r.plan.action} · ` : ''}
              {r.message}
            </div>
          </div>
          {r.result?.kind === 'compilation' && (
            <button className="btn" onClick={() => go({kind: 'project', id: r.result!.id})}>
              Open
            </button>
          )}
        </div>
      ))}
    </section>
  );
}

function MadeFrom({id, go}: {id: string; go: (v: View) => void}) {
  const {data} = usePoll(api.jobs, 8000, [id]);
  const made = (data || []).filter((j) => j.kind === 'compilation' && (j.sources || []).includes(id));
  if (!made.length) return null;
  return (
    <section className="made-from" aria-label="Videos made from this source">
      <span className="small muted">Made from this source:</span>
      {made.map((m) => (
        <button key={m.id} className="chip" onClick={() => go({kind: 'project', id: m.id})}>
          {STYLE_LABEL[m.style || 'countdown']}: {m.title}
        </button>
      ))}
    </section>
  );
}

function outputFor(job: JobDetail, idx: number): Output | undefined {
  const pf = propsFor(job, idx);
  if (!pf) return undefined;
  const name = pf.name.replace(/^props_/, '');
  return job.outputs.find((o) => o.name === name);
}

type SegOps = {remove: () => void; up?: () => void; down?: () => void; disabled: boolean};
type SelectState = {order: number | null; toggle: () => void};

function ClipCard({
  job,
  idx,
  clip,
  go,
  busy,
  ops,
  select,
}: {
  job: JobDetail;
  idx: number;
  clip: EdlClip;
  go: (v: View) => void;
  busy: boolean;
  ops?: SegOps;
  select?: SelectState;
}) {
  const pc = propsFor(job, idx);
  if (job.kind === 'compilation')
    return <SegmentCard job={job} idx={idx} clip={clip} go={go} src={pc ? `/${pc.clip.src}` : null} credit={pc?.clip.credit} ops={ops} />;
  const out = outputFor(job, idx);
  const [msg, setMsg] = useState('');
  const src = pc ? `/${pc.clip.src}` : null;
  return (
    <article className={select && select.order != null ? 'clip-card picked' : 'clip-card'}>
      <button
        className="clip-thumb"
        onClick={() => (select ? select.toggle() : go({kind: 'editor', id: job.id, idx}))}
        aria-label={select ? `Select clip ${idx + 1}` : `Edit clip ${idx + 1}`}
        aria-pressed={select ? select.order != null : undefined}
      >
        {select && <span className={select.order != null ? 'pick-badge on' : 'pick-badge'}>{select.order != null ? select.order + 1 : ''}</span>}
        {src ? (
          <video
            src={`${src}#t=1`}
            muted
            preload="metadata"
            playsInline
            onMouseEnter={(e) => e.currentTarget.play().catch(() => {})}
            onMouseLeave={(e) => {
              e.currentTarget.pause();
              e.currentTarget.currentTime = 1;
            }}
          />
        ) : (
          <div className="thumb-fallback">Waiting for trim</div>
        )}
        <span className="corner">{fmt(clip.end - clip.start)}</span>
        <span className="corner left">
          <ScoreBadge score={clip.score} />
        </span>
        {clip.hook && <span className="thumb-hook">{clip.hook}</span>}
      </button>
      <div className="clip-body">
        {clip.chapter && <div className="small muted">Chapter: {clip.chapter}</div>}
        <div className="clip-title">{clip.title || clip.hook || `Clip ${idx + 1}`}</div>
        {clip.reason && <p className="clip-reason">{clip.reason}</p>}
        <div className="clip-actions">
          <button className="btn" onClick={() => go({kind: 'editor', id: job.id, idx})}>
            Edit
          </button>
          {out ? (
            <a className="btn ghost" href={out.video} download>
              Download
            </a>
          ) : (
            <button
              className="btn ghost"
              disabled={busy && job.status?.stage !== 'render'}
              onClick={() => api.renderClip(job.id, idx).then(() => setMsg('Rendering...'), (e) => setMsg(e.message))}
            >
              Render
            </button>
          )}
        </div>
        {out && <div className="small ok">Rendered</div>}
        {msg && <div className="small muted">{msg}</div>}
      </div>
    </article>
  );
}

/** A piece of a compilation: not uploaded on its own, so no upload title / render button here. */
function SegmentCard({
  job,
  idx,
  clip,
  go,
  src,
  credit,
  ops,
}: {
  job: JobDetail;
  idx: number;
  clip: EdlClip;
  go: (v: View) => void;
  src: string | null;
  credit?: string;
  ops?: SegOps;
}) {
  const label = clip.chapter || clip.hook || clip.title || `Segment ${idx + 1}`;
  return (
    <article className="clip-card">
      <button className="clip-thumb" onClick={() => go({kind: 'editor', id: job.id, idx})} aria-label={`Edit segment ${idx + 1}`}>
        {src ? (
          <video
            src={`${src}#t=1`}
            muted
            preload="metadata"
            playsInline
            onMouseEnter={(e) => e.currentTarget.play().catch(() => {})}
            onMouseLeave={(e) => {
              e.currentTarget.pause();
              e.currentTarget.currentTime = 1;
            }}
          />
        ) : (
          <div className="thumb-fallback">Waiting for trim</div>
        )}
        <span className="corner">{fmt(clip.end - clip.start)}</span>
        <span className="corner left seg-no">#{idx + 1}</span>
        {clip.hook && <span className="thumb-hook">{clip.hook}</span>}
      </button>
      <div className="clip-body">
        <div className="small muted">
          Segment {idx + 1}
          {credit ? ` · ${credit}` : ''}
          {clip.chapter ? ' · chapter' : ''}
        </div>
        <div className="clip-title">{label}</div>
        {clip.reason && <p className="clip-reason">{clip.reason}</p>}
        <div className="clip-actions">
          <button className="btn" onClick={() => go({kind: 'editor', id: job.id, idx})}>
            Edit segment
          </button>
          {ops && (
            <>
              <button className="btn ghost icon" disabled={ops.disabled || !ops.up} onClick={ops.up} aria-label={`Move segment ${idx + 1} earlier`} title="Move earlier">
                ↑
              </button>
              <button className="btn ghost icon" disabled={ops.disabled || !ops.down} onClick={ops.down} aria-label={`Move segment ${idx + 1} later`} title="Move later">
                ↓
              </button>
              <button className="btn ghost danger" disabled={ops.disabled} onClick={ops.remove}>
                Remove
              </button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

/** Compilation overview: the whole video, its upload texts, render/download. */
const LAYOUTS: [string, string][] = [
  ['horizontal', '16:9 (YouTube)'],
  ['auto', '9:16 facecam top + gameplay bottom'],
  ['vertical', '9:16 with blurred background'],
  ['crop', '9:16 center crop'],
];

function CompOverview({job, busy, reload, go}: {job: JobDetail; busy: boolean; reload: () => void; go: (v: View) => void}) {
  const props = job.props[0]?.data;
  const out = job.outputs.find((o) => o.current) || job.outputs[0];
  const edl = job.edl;
  const [d, setD] = useState({title: '', description: '', caption: '', hashtags: ''});
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => {
    if (!edl || dirty) return;
    setD({
      title: edl.title || '',
      description: edl.description || '',
      caption: edl.caption || '',
      hashtags: (edl.hashtags || []).join(' '),
    });
  }, [edl, dirty]);
  const set = (k: keyof typeof d) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    setD({...d, [k]: e.target.value});
    setDirty(true);
  };
  const save = async (render: boolean) => {
    if (!edl) return;
    setMsg('');
    try {
      await api.saveEdl(job.id, {...edl, title: d.title, description: d.description, caption: d.caption, hashtags: d.hashtags.split(/\s+/).filter(Boolean)});
      setDirty(false);
      if (render) await api.render(job.id);
      else await api.prepare(job.id);
      setMsg(render ? 'Saved. Rendering the whole video; it appears under Renders.' : 'Saved.');
      reload();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const vertical = props ? props.height > props.width : false;
  const secs = props ? totalFrames(props) / props.fps : 0;
  const fmtNow = (job.options?.format as string) || (vertical ? 'auto' : 'horizontal');
  const changeLayout = (f: string) =>
    api.setFormat(job.id, f).then(
      () => (setMsg('Rebuilding with the new layout... the preview updates in a moment.'), reload()),
      (e) => setMsg(e.message),
    );
  const portrait = () =>
    api.duplicate(job.id, 'auto').then(
      (r) => go({kind: 'project', id: r.id}),
      (e) => setMsg(e.message),
    );
  const style = (job.options?.style as string) || 'countdown';
  return (
    <section className="comp-overview">
      <div className="comp-player">
        {props ? <Preview props={props} maxWidth={vertical ? 340 : 720} /> : <div className="thumb-fallback tall">Preparing preview...</div>}
        {props && (
          <div className="small muted">
            Whole video · {fmt(secs)} · {props.clips.length} segments · {vertical ? '9:16' : '16:9'}
          </div>
        )}
      </div>
      <div className="comp-details fields">
        <h2>Video details</h2>
        <p className="small muted">
          This {STYLE_LABEL[style].toLowerCase()} is uploaded as one video. Its title and caption are set here; segments below only change what plays on
          screen.
        </p>
        <label>
          Layout
          <select value={['streamer'].includes(fmtNow) ? 'auto' : fmtNow} disabled={busy} onChange={(e) => changeLayout(e.target.value)}>
            {LAYOUTS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {!vertical && fmtNow === 'horizontal' && (
          <div className="portrait-cta">
            <button className="btn" disabled={busy} onClick={portrait}>
              Make portrait version (Shorts)
            </button>
            <span className="small muted">Keeps this 16:9 video and adds a 9:16 copy with the same segments.</span>
          </div>
        )}
        {vertical && secs > 180 && (
          <div className="note small">
            {fmt(secs)} long: YouTube Shorts allow up to 3 minutes. Remove segments or trim them to post it as a Short.
          </div>
        )}
        <label>
          Upload title
          <input value={d.title} onChange={set('title')} />
        </label>
        {style !== 'countdown' && (
          <label>
            {style === 'longform' ? 'YouTube description (chapter timestamps are added on render)' : 'Description'}
            <textarea rows={3} value={d.description} onChange={set('description')} />
          </label>
        )}
        {style === 'montage' && (
          <label>
            Post caption (TikTok / Reels / Shorts)
            <textarea rows={3} value={d.caption} onChange={set('caption')} />
          </label>
        )}
        <label>
          Hashtags
          <input value={d.hashtags} onChange={set('hashtags')} placeholder="#gta6" />
        </label>
        <div className="row">
          <button className="btn" disabled={!dirty || busy} onClick={() => save(false)}>
            Save
          </button>
          <button className="btn primary" disabled={busy || !job.props.length} onClick={() => save(true)}>
            {out ? 'Render again' : 'Render video'}
          </button>
          {out && (
            <a className="btn ghost" href={out.video} download>
              Download
            </a>
          )}
        </div>
        {msg && <div className="small">{msg}</div>}
      </div>
    </section>
  );
}

function swap<T>(list: T[], a: number, b: number): T[] {
  const next = [...list];
  [next[a], next[b]] = [next[b], next[a]];
  return next;
}

function CandidatePlayer({jobId, c}: {jobId: string; c: Candidate}) {
  const [src, setSrc] = useState<string | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const [err, setErr] = useState('');
  const load = () => {
    setState('loading');
    api.preview(jobId, c.start, c.end).then(
      (r) => (setSrc(r.src), setState('idle')),
      (e) => (setErr(e.message), setState('error')),
    );
  };
  if (src) return <video className="cand-video" src={src} controls autoPlay preload="auto" />;
  return (
    <div className="cand-video placeholder">
      <button className="btn" onClick={load} disabled={state === 'loading'}>
        {state === 'loading' ? 'Preparing preview...' : '▶ Play this moment'}
      </button>
      {state === 'error' && <span className="small error">{err}</span>}
    </div>
  );
}

type CandSort = 'score' | 'time' | 'laugh' | 'shock';
type CandKind = 'all' | 'laugh' | 'shock' | 'quote' | 'amazed' | 'paid' | 'loud' | 'replayed';

const CAND_KINDS: [CandKind, string][] = [
  ['all', 'All'],
  ['laugh', 'Chat laughing'],
  ['shock', 'Chat shocked'],
  ['quote', 'Heartfelt (inspiring, sad, touching)'],
  ['amazed', 'Amazed reactions'],
  ['paid', 'Donations'],
  ['loud', 'Loud audio'],
  ['replayed', 'Most replayed'],
];

function candMatches(c: Candidate, kind: CandKind): boolean {
  const ch = 'messages' in c.chat ? c.chat : null;
  switch (kind) {
    case 'laugh':
      return !!ch && ch.laugh >= 5;
    case 'shock':
      return !!ch && ch.shock >= 3;
    case 'quote':
      return (c.signals.quote ?? 0) > 0 && c.mood !== 'kagum';
    case 'amazed':
      return c.mood === 'kagum';
    case 'paid':
      return !!ch && ch.paid > 0;
    case 'loud':
      return (c.signals.audio ?? 0) >= 2;
    case 'replayed':
      return (c.signals.heatmap ?? 0) >= 1.5;
    default:
      return true;
  }
}

function Candidates({job, onAdd}: {job: JobDetail; onAdd: (c: Candidate) => void}) {
  const [cands, setCands] = useState<Candidate[] | null>(null);
  const [err, setErr] = useState('');
  const [sort, setSort] = useState<CandSort>('score');
  const [kind, setKind] = useState<CandKind>('all');
  const [minScore, setMinScore] = useState(0);
  const [q, setQ] = useState('');
  const [hideClipped, setHideClipped] = useState(true);
  useEffect(() => {
    api.candidates(job.id).then(setCands, (e) => setErr(e.message));
  }, [job.id]);
  if (err) return <div className="error">{err}</div>;
  if (!cands) return <p className="muted">Loading candidates...</p>;
  const clips = job.edl?.clips || [];
  const clipped = (c: Candidate) => clips.some((x) => (x.job || job.id) === job.id && c.start < x.end && c.end > x.start);
  const needle = q.trim().toLowerCase();
  const counts: Record<string, number> = {};
  for (const [k] of CAND_KINDS) counts[k] = cands.filter((c) => candMatches(c, k)).length;
  const shown = cands
    .filter((c) => candMatches(c, kind) && c.score >= minScore && (!hideClipped || !clipped(c)) && (!needle || c.transcript.toLowerCase().includes(needle)))
    .sort((x, y) => {
      const cx = 'messages' in x.chat ? x.chat : null;
      const cy = 'messages' in y.chat ? y.chat : null;
      if (sort === 'time') return x.start - y.start;
      if (sort === 'laugh') return (cy?.laugh ?? 0) - (cx?.laugh ?? 0);
      if (sort === 'shock') return (cy?.shock ?? 0) - (cx?.shock ?? 0);
      return y.score - x.score;
    });
  const hasChat = cands.some((c) => 'messages' in c.chat);
  return (
    <div className="cands">
      <div className="filters cand-filters">
        <div className="chips" role="tablist" aria-label="Moment type">
          {CAND_KINDS.filter(([k]) => k === 'all' || counts[k] > 0).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'chip active' : 'chip'} onClick={() => setKind(k)}>
              {l} <span className="chip-count">{counts[k]}</span>
            </button>
          ))}
        </div>
        <div className="filters-right">
          <select value={sort} onChange={(e) => setSort(e.target.value as CandSort)} aria-label="Sort">
            <option value="score">Sort: highest score</option>
            <option value="time">Sort: stream order</option>
            {hasChat && <option value="laugh">Sort: most chat laughs</option>}
            {hasChat && <option value="shock">Sort: most chat shock</option>}
          </select>
          <select value={minScore} onChange={(e) => setMinScore(+e.target.value)} aria-label="Minimum score">
            <option value={0}>Any score</option>
            <option value={1.5}>Score 1.5+</option>
            <option value={2.5}>Score 2.5+</option>
            <option value={3.5}>Score 3.5+</option>
          </select>
          <input className="search" placeholder="Search what was said" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search transcript" />
          <label className="check small">
            <input type="checkbox" checked={hideClipped} onChange={(e) => setHideClipped(e.target.checked)} /> Hide moments already clipped
          </label>
        </div>
      </div>
      <p className="small muted">
        {shown.length} of {cands.length} moments
      </p>
      {shown.map((c) => (
        <div className="cand" key={c.peak}>
          <div className="row between">
            <b className="mono">{c.time}</b>
            <span className="mono small muted">
              score {c.score} | {Object.entries(c.signals).map(([k, v]) => `${k} ${v}`).join(', ')}
            </span>
            {clipped(c) ? (
              <span className="small ok">Already a clip</span>
            ) : (
              <button className="btn small" onClick={() => onAdd(c)}>
                + Make clip
              </button>
            )}
          </div>
          {'messages' in c.chat && (
            <div className="small chat">
              chat {c.chat.messages} | laughs {c.chat.laugh} | shock {c.chat.shock}: {c.chat.top.slice(0, 8).join(' | ')}
            </div>
          )}
          {c.why && <div className="small muted">{c.why}</div>}
          <div className="cand-body">
            <CandidatePlayer jobId={job.id} c={c} />
            <pre className="transcript">{c.transcript}</pre>
          </div>
        </div>
      ))}
      {!shown.length && <p className="muted">No moments match these filters.</p>}
    </div>
  );
}

export function Project({id, go}: {id: string; go: (v: View) => void}) {
  const {data: job, reload} = usePoll(() => api.job(id), 2500, [id]);
  const [tab, setTab] = useState<'clips' | 'cands' | 'out'>('clips');
  const [msg, setMsg] = useState('');
  const [notice, setNotice] = useState('');
  const [removed, setRemoved] = useState<{clip: EdlClip; idx: number} | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [newStyle, setNewStyle] = useState<'montage' | 'countdown' | 'longform'>('montage');
  const [newTitle, setNewTitle] = useState('');
  const clips = useMemo(() => job?.edl?.clips || [], [job?.edl]);

  useEffect(() => {
    // Opening another project starts fresh: no leftover selection or notices.
    setSelecting(false);
    setPicked([]);
    setNotice('');
    setRemoved(null);
  }, [id]);

  useEffect(() => {
    if (job) window.dispatchEvent(new CustomEvent('clipper:comp', {detail: job.kind === 'compilation'}));
  }, [job?.kind]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!job) return <div className="page">Loading...</div>;
  const st = job.status;
  const busy = job.busy || st?.state === 'running';
  const act = (p: Promise<unknown>) => p.then(() => (setMsg(''), reload()), (e) => setMsg(e.message));
  const addCandidate = async (c: Candidate) => {
    const edl = job.edl || {title: '', clips: []};
    await act(api.saveEdl(id, {...edl, clips: [...edl.clips, {start: c.start, end: c.end, hook: '', title: '', reason: 'Added manually', score: 0}]}));
    setTab('clips');
  };
  const isComp = job.kind === 'compilation';
  // Segment list edits: save the EDL, then rebuild the props so the preview follows.
  const editClips = (next: EdlClip[], note: string) => {
    if (!job.edl) return;
    setMsg('');
    api
      .saveEdl(id, {...job.edl, clips: next})
      .then(() => api.prepare(id))
      .then(
        () => (setNotice(note), reload()),
        (e) => setMsg(e.message),
      );
  };
  const opsFor = (i: number): SegOps => ({
    disabled: busy || clips.length <= 1,
    remove: () => {
      setRemoved({clip: clips[i], idx: i});
      editClips(clips.filter((_, k) => k !== i), `Segment ${i + 1} removed. The video is being rebuilt.`);
    },
    up: i > 0 ? () => editClips(swap(clips, i, i - 1), `Segment ${i + 1} moved earlier.`) : undefined,
    down: i < clips.length - 1 ? () => editClips(swap(clips, i, i + 1), `Segment ${i + 1} moved later.`) : undefined,
  });
  const togglePick = (i: number) => setPicked((p) => (p.includes(i) ? p.filter((x) => x !== i) : [...p, i]));
  const pickedSecs = picked.reduce((t, i) => t + (clips[i] ? clips[i].end - clips[i].start : 0), 0);
  const createFromPicked = () =>
    api
      .compilationFromClips({job: id, indices: picked, style: newStyle, title: newTitle})
      .then((r) => go({kind: 'project', id: r.id}), (e) => setMsg(e.message));
  const undo = () => {
    if (!removed) return;
    const next = [...clips.slice(0, removed.idx), removed.clip, ...clips.slice(removed.idx)];
    setRemoved(null);
    editClips(next, 'Segment restored.');
  };

  return (
    <div className="page">
      <button className="link back" onClick={() => go({kind: isComp ? 'comps' : 'home'})}>
        {isComp ? '← All compilations' : '← All sources'}
      </button>
      <header className="project-head">
        <div>
          {isComp && <span className={`tag tag-${(job.options?.style as string) || 'countdown'}`}>{STYLE_LABEL[(job.options?.style as string) || 'countdown']}</span>}
          <h1>{job.info?.title || job.edl?.title || st?.title || id}</h1>
          {isComp && (
            <div className="muted">
              Topic: {(job.options?.query as string) || id} · from {((job.options?.sources as string[]) || []).length} source(s)
            </div>
          )}
          <div className="muted">
            {job.info?.channel}
            {job.info?.duration ? ` · ${fmt(job.info.duration)}` : ''}
            {job.info?.view_count ? ` · ${num(job.info.view_count)} views` : ''}
            {job.signals ? ` · ${job.signals.candidates} candidates` : ''}
            {job.signals?.chat_messages ? ` · ${num(job.signals.chat_messages)} chat messages` : ''}
            {job.info?.webpage_url && (
              <>
                {' · '}
                <a href={job.info.webpage_url} target="_blank" rel="noreferrer">
                  source
                </a>
              </>
            )}
          </div>
        </div>
        <div className="head-actions">
          {job.kind === 'job' && (
            <button className="btn" disabled={busy || !job.signals} onClick={() => act(api.pick(id, {}))}>
              Re-pick moments
            </button>
          )}
          {!isComp && (
            <button className="btn primary" disabled={busy || !job.props.length} onClick={() => act(api.render(id))}>
              Render all
            </button>
          )}
        </div>
      </header>

      <div className="status-row">
        <Steps stage={st?.stage} state={busy ? 'running' : st?.state} />
        <div className="status-msg">
          <Pill state={st?.state} busy={busy} /> <span className="small">{st?.message}</span>
        </div>
      </div>
      {st?.state === 'error' && st.trace && <pre className="trace">{st.trace}</pre>}
      {msg && <div className="error">{msg}</div>}
      {!isComp && job.signals && <AgentBox job={job} go={go} reload={reload} />}
      {!isComp && <MadeFrom id={id} go={go} />}
      {isComp && <CompOverview job={job} busy={busy} reload={reload} go={go} />}

      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'clips'} className={tab === 'clips' ? 'tab active' : 'tab'} onClick={() => setTab('clips')}>
          {isComp ? 'Segments' : 'Clips'} ({clips.length})
        </button>
        {job.kind === 'job' && (
          <button role="tab" aria-selected={tab === 'cands'} className={tab === 'cands' ? 'tab active' : 'tab'} onClick={() => setTab('cands')}>
            Candidate moments
          </button>
        )}
        <button role="tab" aria-selected={tab === 'out'} className={tab === 'out' ? 'tab active' : 'tab'} onClick={() => setTab('out')}>
          Renders ({job.outputs.length})
        </button>
      </div>

      {tab === 'clips' && (
        <>
          {!isComp && clips.length > 1 && (
            <div className="select-row">
              <button
                className={selecting ? 'btn primary' : 'btn'}
                onClick={() => {
                  setSelecting(!selecting);
                  setPicked([]);
                }}
              >
                {selecting ? 'Cancel selection' : 'Select clips → compilation'}
              </button>
              {selecting && <span className="small muted">Click clips in the order they should play.</span>}
            </div>
          )}
          {isComp && clips.length > 0 && (
            <p className="muted small">
              The pieces of this video, in play order. Remove the ones you don't want, reorder with the arrows, or open one to change its trim,
              on-screen text or subtitles.
            </p>
          )}
          {isComp && (notice || removed) && (
            <div className="seg-notice">
              <span className="small">{notice}</span>
              {removed && (
                <button className="link small" disabled={busy} onClick={undo}>
                  Undo remove
                </button>
              )}
            </div>
          )}
          <div className="clip-grid">
            {clips.map((c, i) => (
              <ClipCard key={`${i}-${c.job}-${c.start}`} job={job} idx={i} clip={c} go={go} busy={busy} ops={isComp ? opsFor(i) : undefined}
                select={selecting ? {order: picked.includes(i) ? picked.indexOf(i) : null, toggle: () => togglePick(i)} : undefined}
              />
            ))}
          </div>
          {selecting && (
            <div className="select-bar" role="region" aria-label="Make a compilation from selected clips">
              <b>{picked.length} selected</b>
              <span className="small muted">{fmt(pickedSecs)} total</span>
              <select value={newStyle} onChange={(e) => setNewStyle(e.target.value as any)} aria-label="Compilation type">
                <option value="montage">Short montage (9:16)</option>
                <option value="countdown">Countdown</option>
                <option value="longform">Long video (16:9)</option>
              </select>
              <input value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="Title (optional)" aria-label="Compilation title" />
              <button className="btn primary" disabled={picked.length < 2} onClick={createFromPicked}>
                Create
              </button>
              {newStyle === 'longform' && pickedSecs < 600 && picked.length > 1 && (
                <span className="small warn">Long videos should be at least 10 min (now {fmt(pickedSecs)}).</span>
              )}
              {newStyle === 'montage' && pickedSecs > 180 && <span className="small warn">Over 3 min: too long for Shorts.</span>}
            </div>
          )}
          {!clips.length && <p className="muted">No clips yet. Wait for the agent to finish picking, or add one from the Candidate moments tab.</p>}
        </>
      )}
      {tab === 'cands' && <Candidates job={job} onAdd={addCandidate} />}
      {tab === 'out' && <Renders job={job} reload={reload} />}
    </div>
  );
}

const PHASE: Record<string, string> = {
  starting: 'Starting...',
  frames: 'Rendering frames',
  encoding: 'Encoding video (GPU)',
  thumbnail: 'Making thumbnail',
};

function Renders({job, reload}: {job: JobDetail; reload: () => void}) {
  const [busyName, setBusyName] = useState('');
  const r = job.rendering;
  const queue = (job.render_queue || []).filter((i) => i !== r?.edl_index);
  const old = job.outputs.filter((o) => o.current === false);
  const del = async (names: string[]) => {
    if (!names.length) return;
    const what = names.length === 1 ? 'this render' : `${names.length} old renders`;
    if (!window.confirm(`Delete ${what}? The video files are removed from disk.`)) return;
    for (const n of names) {
      setBusyName(n);
      await api.deleteOutput(job.id, n).catch(() => undefined);
    }
    setBusyName('');
    reload();
  };
  const pct = r && r.total ? Math.min(100, Math.round((r.done / r.total) * 100)) : 0;
  return (
    <>
      {old.length > 0 && (
        <div className="row between renders-bar">
          <span className="small muted">{old.length} render(s) come from an earlier pick and no longer match the current clips.</span>
          <button className="btn small" onClick={() => del(old.map((o) => o.name))}>
            Delete old renders ({old.length})
          </button>
        </div>
      )}
      <div className="clip-grid">
        {r && (
          <article className="clip-card rendering-card" aria-live="polite">
            <div className="render-placeholder">
              <div className="thumb-hook static">{r.hook || r.title || r.name}</div>
              <div className="render-progress">
                <div className="bar big">
                  <span style={{width: `${r.phase === 'frames' ? pct : r.phase === 'starting' ? 3 : 100}%`}} />
                </div>
                <div className="small">
                  {PHASE[r.phase] || r.phase}
                  {r.phase === 'frames' && r.total ? ` · ${r.done}/${r.total} frames (${pct}%)` : ''}
                </div>
              </div>
            </div>
            <div className="clip-body">
              <div className="clip-title">{r.title || r.name}</div>
              <span className="pill pill-running">Rendering</span>
            </div>
          </article>
        )}
        {queue.map((i, k) => {
          const c = job.edl?.clips[i];
          return (
            <article className="clip-card queued-card" key={`q${i}`}>
              <div className="render-placeholder">
                <div className="thumb-hook static">{c?.hook || `Clip ${i + 1}`}</div>
                <div className="small muted">Queued #{k + 1}</div>
              </div>
              <div className="clip-body">
                <div className="clip-title">{c?.title || `Clip ${i + 1}`}</div>
                <span className="pill pill-waiting">Queued</span>
              </div>
            </article>
          );
        })}
        {job.outputs.map((o) => (
          <article className={o.current === false ? 'clip-card old' : 'clip-card'} key={o.video}>
            <video src={o.video} controls preload="metadata" poster={o.thumb || undefined} className="out-video" />
            <div className="clip-body">
              <div className="row between">
                <div className="clip-title">{o.meta?.title || o.name}</div>
                {o.current === false && <span className="pill">Old pick</span>}
              </div>
              {o.meta?.caption && <pre className="caption-box">{o.meta.caption}</pre>}
              <div className="clip-actions">
                <a className="btn" href={o.video} download>
                  MP4 ({(o.size / 1e6).toFixed(0)} MB)
                </a>
                {o.thumb && (
                  <a className="btn ghost" href={o.thumb} download>
                    Thumbnail
                  </a>
                )}
                {o.meta?.caption && (
                  <button className="btn ghost" onClick={() => navigator.clipboard.writeText(o.meta!.caption!)}>
                    Copy caption
                  </button>
                )}
                <button className="btn ghost danger" disabled={busyName === o.name} onClick={() => del([o.name])}>
                  {busyName === o.name ? 'Deleting...' : 'Delete'}
                </button>
              </div>
            </div>
          </article>
        ))}
        {!job.outputs.length && !r && !queue.length && <p className="muted">No renders yet.</p>}
      </div>
    </>
  );
}
