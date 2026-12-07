import type {MainProps} from '../../remotion/src/types';

export type Status = {
  stage: string;
  message: string;
  state: 'running' | 'ready' | 'waiting' | 'done' | 'error' | string;
  updated: number;
  trace?: string;
  title?: string;
};

export type JobSummary = Status & {
  id: string;
  kind: 'job' | 'compilation';
  title: string;
  channel?: string;
  duration?: number;
  source_id?: string;
  extractor?: string;
  clips: number;
  busy: boolean;
  source?: 'stream' | 'clip' | 'compilation' | 'live';
  thumbnail?: string | null;
  preview?: string | null;
  style?: 'countdown' | 'montage' | 'longform';
  query?: string;
  sources?: string[];
  video_title?: string;
  videos?: number;
  region?: 'id' | 'global' | 'unknown';
};

export type LibraryItem = {
  name: string;
  kind: 'short' | 'montage' | 'countdown' | 'longform';
  project: string;
  project_kind: 'job' | 'compilation';
  video: string;
  thumb: string | null;
  txt: string | null;
  title: string;
  caption?: string;
  credits: string[];
  region: 'id' | 'global' | 'unknown';
  vertical: boolean;
  size: number;
  mtime: number;
};

export type Word = {start: number; end: number; word: string};

export type FxEffect = {t: number; type: 'sfx' | 'meme' | 'zoom' | 'shake'; asset?: string; dur?: number; scale?: number; volume?: number; pos?: string};

export type EdlClip = {
  job?: string;
  start: number;
  end: number;
  hook: string;
  title: string;
  description?: string;
  caption?: string;
  hashtags?: string[];
  reason?: string;
  chapter?: string;
  score?: number;
  layout?: string;
  manual?: boolean;
  words_abs?: Word[] | null;
  effects_abs?: FxEffect[] | null;
  want_effects?: boolean;
  branding?: string;
};

export type Edl = {title: string; description?: string; caption?: string; hashtags?: string[]; clips: EdlClip[]};

export type Output = {
  name: string;
  video: string;
  thumb: string | null;
  txt: string | null;
  size: number;
  mtime: number;
  current?: boolean;
  meta: {title: string; description: string; caption?: string; hashtags: string[]; credits: string[]} | null;
};

export type JobDetail = {
  id: string;
  kind: 'job' | 'compilation';
  busy: boolean;
  status: Status | null;
  info: {id: string; title: string; channel: string; duration: number; view_count: number; webpage_url: string; extractor_key?: string} | null;
  options: Record<string, unknown> | null;
  edl: Edl | null;
  signals?: {duration: number; signals_used: string[]; chat_messages: number; candidates: number};
  props: {name: string; data: MainProps}[];
  outputs: Output[];
  render_queue?: number[];
  requests?: AgentRequest[];
  asking?: boolean;
  rendering?: {name: string; phase: 'starting' | 'frames' | 'encoding' | 'thumbnail'; done: number; total: number; hook?: string; title?: string; edl_index?: number} | null;
};

export type AgentRequest = {
  id: string;
  prompt: string;
  state: 'running' | 'done' | 'error';
  message: string;
  created: number;
  plan?: {action: string; title?: string};
  result?: {kind: 'job' | 'compilation'; id: string; added?: number};
};

export type Candidate = {
  peak: number;
  start: number;
  end: number;
  time: string;
  score: number;
  signals: Record<string, number>;
  mood?: string;
  why?: string;
  chat: {messages: number; laugh: number; shock: number; paid: number; top: string[]} | Record<string, never>;
  transcript: string;
};

export type Line = {start: number; end: number; text: string};

export type ScoutItem = {
  platform: string;
  id: string;
  url: string;
  title: string;
  channel: string;
  live: boolean;
  viewers?: number;
  views?: number;
  duration?: number;
  region?: string;
  score: number;
  velocity_per_hour?: number;
  competition?: number;
  watchlist?: boolean;
  found_by: string;
};

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body !== undefined ? {'Content-Type': 'application/json'} : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let msg = `${r.status}`;
    try {
      const j = await r.json();
      msg = j.detail || j.error || msg;
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  jobs: () => req<JobSummary[]>('GET', '/api/jobs'),
  library: () => req<LibraryItem[]>('GET', '/api/library'),
  job: (id: string) => req<JobDetail>('GET', `/api/jobs/${id}`),
  createJob: (url: string, options: Record<string, unknown>, auto: string) =>
    req<{id: string}>('POST', '/api/jobs', {url, options, auto}),
  candidates: (id: string) => req<Candidate[]>('GET', `/api/jobs/${id}/candidates`),
  transcript: (id: string, start: number, end: number, job?: string) =>
    req<Line[]>('GET', `/api/jobs/${id}/transcript?start=${start}&end=${end}${job ? `&job=${job}` : ''}`),
  preview: (id: string, start: number, end: number) => req<{src: string}>('POST', `/api/jobs/${id}/preview`, {start, end}),
  pick: (id: string, options: Record<string, unknown>) => req('POST', `/api/jobs/${id}/pick`, {options}),
  saveEdl: (id: string, edl: Edl) => req<Edl>('PUT', `/api/jobs/${id}/edl`, edl),
  patchClip: (id: string, idx: number, body: Partial<EdlClip>) => req<Edl>('PATCH', `/api/jobs/${id}/clips/${idx}`, body),
  prepare: (id: string, options: Record<string, unknown> = {}) => req('POST', `/api/jobs/${id}/prepare`, {options}),
  render: (id: string, only?: string[]) => req('POST', `/api/jobs/${id}/render`, {only}),
  renderClip: (id: string, idx: number) => req<{queued: number}>('POST', `/api/jobs/${id}/clips/${idx}/render`),
  deleteOutput: (id: string, name: string) => req<{removed: number}>('DELETE', `/api/jobs/${id}/outputs/${encodeURIComponent(name)}`),
  setFormat: (id: string, format: string) => req<{format: string}>('POST', `/api/jobs/${id}/format`, {format}),
  duplicate: (id: string, format: string) => req<{id: string; existing?: boolean}>('POST', `/api/jobs/${id}/duplicate`, {format}),
  ask: (id: string, prompt: string) => req<{id: string}>('POST', `/api/jobs/${id}/ask`, {prompt}),
  compilationFromClips: (body: {job: string; indices: number[]; style: string; title: string; format?: string}) =>
    req<{id: string}>('POST', '/api/compilations/from-clips', body),
  createCompilation: (body: Record<string, unknown>) => req<{id: string}>('POST', '/api/compilations', body),
  startLive: (url: string, options: Record<string, unknown>, interval: number) =>
    req<{id: string}>('POST', '/api/live', {url, options, interval}),
  scout: () => req<{items: ScoutItem[]; running: boolean; time?: number}>('GET', '/api/scout'),
  runScout: (region: string, competition: boolean) => req('POST', '/api/scout', {region, competition, limit: 10}),
  logs: () => req<string[]>('GET', '/api/logs'),
  branding: () => req<{id: string; name: string; channels: string[]}[]>('GET', '/api/branding'),
};
