import React, {useEffect, useMemo, useState} from 'react';
import type {MainProps} from '../../../remotion/src/types';
import {api, EdlClip, Line, Word} from '../api';
import {fmt, fmtPrecise, Pill, Preview, propsFor, ScoreBadge, usePoll, View} from '../shared';
import {BrandingField} from './Home';

type Draft = {
  hook: string;
  title: string;
  description: string;
  caption: string;
  hashtags: string;
  start: number;
  end: number;
  layout: string;
  words: Word[]; // relative to the cut clip start (props meta.start)
};

type Tab = 'text' | 'subs' | 'trim' | 'layout' | 'fx';

// Subtitle lines for editing: up to 7 words, break on pauses.
function toLines(words: Word[]): {from: number; to: number}[] {
  const lines: {from: number; to: number}[] = [];
  let from = 0;
  for (let i = 1; i <= words.length; i++) {
    const brk = i === words.length || i - from >= 7 || words[i].start - words[i - 1].end > 0.6;
    if (brk) {
      lines.push({from, to: i});
      from = i;
    }
  }
  return lines;
}

function spread(text: string, start: number, end: number): Word[] {
  const parts = text.split(/\s+/).filter(Boolean);
  if (!parts.length) return [];
  const step = Math.max(0.05, (end - start) / parts.length);
  return parts.map((w, i) => ({start: +(start + i * step).toFixed(2), end: +(start + (i + 1) * step).toFixed(2), word: w}));
}

const LAYOUTS: [string, string, string][] = [
  ['streamer', 'Streamer', 'Facecam on top, gameplay below'],
  ['vertical', 'Blur', 'Full video centered, blurred background'],
  ['crop', 'Crop', 'Full-screen center crop'],
];

export function Editor({id, idx, go}: {id: string; idx: number; go: (v: View) => void}) {
  const {data: job, reload} = usePoll(() => api.job(id), 2500, [id]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [wordsEdited, setWordsEdited] = useState(false);
  const [tab, setTab] = useState<Tab>('text');
  const [lines, setLines] = useState<Line[] | null>(null);
  const [msg, setMsg] = useState('');
  const [saving, setSaving] = useState(false);

  const clip: EdlClip | undefined = job?.edl?.clips[idx];
  const pc = job ? propsFor(job, idx) : null;
  const busy = !!job && (job.busy || job.status?.state === 'running');
  const vertical = pc ? pc.props.height > pc.props.width : true;
  const isComp = job?.kind === 'compilation';
  const unit = isComp ? 'segment' : 'clip';
  const Unit = isComp ? 'Segment' : 'Clip';

  // Load the draft from the saved clip, unless the user has unsaved edits.
  useEffect(() => {
    if (!clip || dirty) return;
    setDraft({
      hook: clip.hook || '',
      title: clip.title || '',
      description: clip.description || '',
      caption: clip.caption || '',
      hashtags: (clip.hashtags || []).join(' '),
      start: clip.start,
      end: clip.end,
      layout: pc?.clip.layout || clip.layout || 'streamer',
      words: pc?.clip.words || [],
    });
    setWordsEdited(!!clip.words_abs);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clip, pc?.clip, dirty]);

  useEffect(() => {
    if (!clip) return;
    api.transcript(id, Math.max(0, clip.start - 45), clip.end + 45, clip.job).then(setLines, () => setLines([]));
  }, [id, clip?.start, clip?.end, clip?.job]);

  const set = (patch: Partial<Draft>) => {
    setDraft((d) => (d ? {...d, ...patch} : d));
    setDirty(true);
  };

  const liveProps: MainProps | null = useMemo(() => {
    if (!pc || !draft) return null;
    const edited = pc.props.clips.map((c, k) => (k === pc.k ? {...c, hook: draft.hook, words: draft.words} : c));
    // A compilation segment previews on its own (the whole video is on the project page).
    if (job?.kind === 'compilation') return {...pc.props, clips: [edited[pc.k]], outro: null};
    return {...pc.props, clips: edited};
  }, [pc, draft, job?.kind]);

  useEffect(() => {
    if (job) window.dispatchEvent(new CustomEvent('clipper:comp', {detail: job.kind === 'compilation'}));
  }, [job?.kind]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!job) return <div className="page">Loading...</div>;
  if (!clip || !draft) return <div className="page">Clip not found.</div>;

  const cutStart = pc?.clip.meta?.start ?? clip.start;
  const trimChanged = Math.abs(draft.start - clip.start) > 0.01 || Math.abs(draft.end - clip.end) > 0.01;
  const layoutChanged = !!pc && draft.layout !== pc.clip.layout;
  const needsRecut = trimChanged || layoutChanged;
  const total = job.edl?.clips.length || 0;

  const save = async (andRender: boolean) => {
    setSaving(true);
    setMsg('');
    try {
      const body: Partial<EdlClip> = {
        hook: draft.hook,
        title: draft.title,
        description: draft.description,
        caption: draft.caption,
        hashtags: draft.hashtags.split(/\s+/).filter(Boolean),
        start: +draft.start.toFixed(2),
        end: +draft.end.toFixed(2),
        layout: draft.layout,
      };
      if (trimChanged) body.words_abs = null; // re-derived from the transcript for the new cut
      else if (wordsEdited) body.words_abs = draft.words.map((w) => ({...w, start: +(w.start + cutStart).toFixed(2), end: +(w.end + cutStart).toFixed(2)}));
      await api.patchClip(id, idx, body);
      if (andRender) await api.renderClip(id, idx);
      else await api.prepare(id);
      setDirty(false);
      setMsg(
        andRender
          ? isComp
            ? 'Saved. Rendering the whole video; it appears in the Renders tab.'
            : 'Saved. Rendering; the result will appear in the Renders tab.'
          : 'Saved. The preview updates when processing finishes.',
      );
      reload();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setSaving(false);
    }
  };

  const fxSave = async (list: EdlClip['effects_abs']) => {
    setSaving(true);
    try {
      await api.patchClip(id, idx, {effects_abs: list});
      await api.prepare(id);
      setMsg('Effects updated. The preview follows when processing finishes.');
      reload();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setSaving(false);
    }
  };
  const fxRegen = () => {
    setSaving(true);
    api
      .patchClip(id, idx, {effects_abs: null, want_effects: true})
      .then(() => api.prepare(id))
      .then(() => (setMsg('Agent is building effects...'), reload()), (e) => setMsg(e.message))
      .finally(() => setSaving(false));
  };

  const subLines = toLines(draft.words);
  const editLine = (from: number, to: number, text: string) => {
    const seg = draft.words.slice(from, to);
    const next = [...draft.words.slice(0, from), ...spread(text, seg[0].start, seg[seg.length - 1].end), ...draft.words.slice(to)];
    setWordsEdited(true);
    set({words: next});
  };

  return (
    <div className="page editor">
      <div className="editor-top">
        <button className="link back" onClick={() => go({kind: 'project', id})}>
          {isComp ? '← Back to compilation' : '← Back to project'}
        </button>
        <div className="editor-nav">
          <button className="btn small" disabled={idx === 0} onClick={() => go({kind: 'editor', id, idx: idx - 1})}>
            ‹ Previous {unit}
          </button>
          <span className="small muted">
            {Unit} {idx + 1} of {total}
          </span>
          <button className="btn small" disabled={idx >= total - 1} onClick={() => go({kind: 'editor', id, idx: idx + 1})}>
            Next {unit} ›
          </button>
        </div>
      </div>

      <div className="editor-grid">
        <section className="editor-stage">
          {isComp && (
            <div className="small muted seg-of">
              Segment {idx + 1} of <b>{job.edl?.title}</b>
              {pc?.clip.credit ? ` · ${pc.clip.credit}` : ''}
            </div>
          )}
          {liveProps ? <Preview props={liveProps} maxWidth={vertical ? 380 : 760} /> : <div className="thumb-fallback tall">Trim not ready yet</div>}
          {needsRecut && <div className="note">Trim or layout changed: the video preview updates after saving.</div>}
          <div className="stage-meta">
            <ScoreBadge score={clip.score} />
            <span className="mono small">
              {fmtPrecise(draft.start)} - {fmtPrecise(draft.end)} ({Math.round(draft.end - draft.start)} s)
            </span>
            <Pill state={job.status?.state} busy={busy} />
          </div>
          {clip.reason && <p className="small muted">Agent reason: {clip.reason}</p>}
        </section>

        <section className="editor-panel">
          <div className="tabs" role="tablist">
            {(
              [
                ['text', 'Text'],
                ['subs', 'Subtitle'],
                ['trim', 'Trim'],
                ['layout', 'Layout'],
                ['fx', `Effects${clip.effects_abs?.length ? ` (${clip.effects_abs.length})` : ''}`],
              ] as [Tab, string][]
            ).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'tab active' : 'tab'} onClick={() => setTab(k)}>
                {l}
              </button>
            ))}
          </div>

          {tab === 'text' && (
            <div className="fields">
              <label>
                On-screen hook <span className="muted">({draft.hook.length}/60)</span>
                <input value={draft.hook} maxLength={80} onChange={(e) => set({hook: e.target.value})} />
              </label>
              {isComp && (
                <p className="small muted">
                  {(job.options?.style as string) === 'countdown'
                    ? 'The hook shows at the start of this segment.'
                    : 'Only the first segment shows a hook.'}{' '}
                  Upload title, caption and hashtags belong to the whole video and are edited on the compilation page.
                </p>
              )}
              {isComp && (
                <label>
                  Segment note (not shown in the video)
                  <input value={draft.title} onChange={(e) => set({title: e.target.value})} />
                </label>
              )}
              {!isComp && (
              <>
              <label>
                Upload title
                <input value={draft.title} onChange={(e) => set({title: e.target.value})} />
              </label>
              <label>
                Post caption (TikTok / Reels / Shorts)
                <textarea rows={4} value={draft.caption} onChange={(e) => set({caption: e.target.value})} />
              </label>
              <label>
                YouTube description
                <textarea rows={3} value={draft.description} onChange={(e) => set({description: e.target.value})} />
              </label>
              <label>
                Hashtags
                <input value={draft.hashtags} onChange={(e) => set({hashtags: e.target.value})} placeholder="#gta6 #windah" />
              </label>
              </>
              )}
            </div>
          )}

          {tab === 'subs' && (
            <div className="sub-lines">
              {trimChanged && <div className="note">Trim changed: subtitles are rebuilt from the transcript on save.</div>}
              {!draft.words.length && <p className="muted">No subtitles for this clip yet.</p>}
              {subLines.map(({from, to}) => {
                const text = draft.words.slice(from, to).map((w) => w.word).join(' ');
                return (
                  <label key={`${from}-${to}`} className="sub-line">
                    <span className="mono small muted">{fmtPrecise(draft.words[from].start)}</span>
                    <input defaultValue={text} onBlur={(e) => e.target.value !== text && editLine(from, to, e.target.value)} />
                  </label>
                );
              })}
            </div>
          )}

          {tab === 'trim' && (
            <div className="trim">
              <div className="trim-row">
                {(['start', 'end'] as const).map((k) => (
                  <div key={k} className="trim-field">
                    <span className="small muted">{k === 'start' ? 'Start' : 'End'}</span>
                    <div className="nudge">
                      <button className="btn small" onClick={() => set({[k]: +(draft[k] - 1).toFixed(2)})} aria-label="Back 1 second">
                        −1
                      </button>
                      <button className="btn small" onClick={() => set({[k]: +(draft[k] - 0.2).toFixed(2)})} aria-label="Back 0.2 seconds">
                        −0.2
                      </button>
                      <input
                        type="number"
                        step={0.1}
                        value={draft[k]}
                        onChange={(e) => set({[k]: +e.target.value})}
                        aria-label={k === 'start' ? 'Start second' : 'End second'}
                      />
                      <button className="btn small" onClick={() => set({[k]: +(draft[k] + 0.2).toFixed(2)})} aria-label="Forward 0.2 seconds">
                        +0.2
                      </button>
                      <button className="btn small" onClick={() => set({[k]: +(draft[k] + 1).toFixed(2)})} aria-label="Forward 1 second">
                        +1
                      </button>
                    </div>
                  </div>
                ))}
              </div>
              <p className="small muted">Or pick directly from the transcript around the clip:</p>
              <div className="lines">
                {!lines && <p className="muted">Loading transcript...</p>}
                {lines?.map((l) => {
                  const inside = l.end > draft.start && l.start < draft.end;
                  return (
                    <div key={l.start} className={inside ? 'line inside' : 'line'}>
                      <span className="mono small">{fmt(l.start)}</span>
                      <span className="line-text">{l.text}</span>
                      <span className="line-actions">
                        <button className="btn small" onClick={() => set({start: +(l.start - 0.1).toFixed(2)})}>
                          Start
                        </button>
                        <button className="btn small" onClick={() => set({end: +(l.end + 0.3).toFixed(2)})}>
                          End
                        </button>
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {tab === 'layout' && (
            <div className="branding-row">
              <BrandingField
                value={clip.branding}
                onChange={(v) => {
                  setSaving(true);
                  api
                    .patchClip(id, idx, {branding: v})
                    .then(() => api.prepare(id))
                    .then(() => (setMsg('Branding updated. The preview follows.'), reload()), (err) => setMsg(err.message))
                    .finally(() => setSaving(false));
                }}
              />
              <p className="small muted">Watermark and outro from the branding preset are added automatically at render.</p>
            </div>
          )}
          {tab === 'layout' && (
            <div className="layouts">
              {!vertical && <p className="muted">This video is 16:9; layout options are for vertical format only.</p>}
              {vertical &&
                LAYOUTS.map(([v, l, d]) => (
                  <button key={v} className={draft.layout === v ? 'layout-opt active' : 'layout-opt'} onClick={() => set({layout: v})} aria-pressed={draft.layout === v}>
                    <span className={`layout-icon li-${v}`} aria-hidden />
                    <b>{l}</b>
                    <span className="small muted">{d}</span>
                  </button>
                ))}
            </div>
          )}

          {tab === 'fx' && (
            <div className="fx-list">
              <p className="small muted">
                Advanced mode: the agent places SFX, memes, zoom, and shake at the right moments. Assets come from the assets/sfx and assets/memes folders.
              </p>
              {!clip.effects_abs?.length && <p className="muted">No effects on this clip yet.</p>}
              {clip.effects_abs?.map((fx, k) => (
                <div key={k} className="fx-row">
                  <span className="mono small">{fmtPrecise(Math.max(0, fx.t - cutStart))}</span>
                  <span className={`fx-type fx-${fx.type}`}>{fx.type}</span>
                  <span className="fx-detail">
                    {fx.asset || (fx.type === 'zoom' ? `x${fx.scale}` : '')} {fx.dur ? `· ${fx.dur} s` : ''} {fx.pos ? `· ${fx.pos}` : ''}
                  </span>
                  <button
                    className="btn small"
                    disabled={saving || busy}
                    onClick={() => fxSave(clip.effects_abs!.filter((_, j) => j !== k))}
                  >
                    Delete
                  </button>
                </div>
              ))}
              <div className="row">
                <button className="btn" disabled={saving || busy} onClick={() => fxRegen()}>
                  {clip.effects_abs?.length ? 'Regenerate effects (agent)' : 'Add effects (agent)'}
                </button>
                {!!clip.effects_abs?.length && (
                  <button className="btn ghost" disabled={saving || busy} onClick={() => fxSave([])}>
                    Delete all effects
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="editor-actions">
            <button className="btn" disabled={!dirty || saving || busy} onClick={() => save(false)}>
              {saving ? 'Saving...' : 'Save'}
            </button>
            <button className="btn primary" disabled={saving || (busy && job.status?.stage !== 'render')} onClick={() => save(true)}>
              {isComp ? (dirty ? 'Save & render whole video' : 'Render whole video') : dirty ? 'Save & render' : 'Render this clip'}
            </button>
          </div>
          {msg && <div className="small editor-msg">{msg}</div>}
        </section>
      </div>
    </div>
  );
}
