export type Word = {start: number; end: number; word: string};

export type Effect = {
  t: number; // seconds from clip start
  type: 'sfx' | 'meme' | 'zoom' | 'shake';
  asset?: string;
  src?: string; // path in remotion/public
  volume?: number;
  dur?: number;
  len?: number; // sfx length
  pos?: 'top' | 'center' | 'bottom-left' | 'bottom-right';
  scale?: number;
  gif?: boolean;
};

export type Layout = 'vertical' | 'crop' | 'streamer' | 'horizontal';

export type ClipMeta = {
  job: string;
  start: number;
  end: number;
  source_url: string;
  title: string;
  description: string;
  hashtags: string[];
  reason: string;
  score: number | null;
  caption?: string;
  edl_index?: number;
  edited_words?: boolean;
};

export type Clip = {
  src: string; // path relative to remotion/public
  durationInFrames: number;
  hook: string;
  title: string;
  credit: string;
  layout: Layout;
  rank: number | null; // countdown number in compilation mode
  words: Word[];
  meta?: ClipMeta;
  watermark?: {src: string; mode: 'fullframe' | 'auto'} | null; // campaign logo in remotion/public
  hideCredit?: boolean;
  effects?: Effect[]; // advanced edit
  chapter?: string | null; // long-form: chapter this segment belongs to
  showChapter?: boolean; // long-form: first segment of a chapter shows the lower-third
  chapterNo?: number | null;
};

export type MainProps = {
  fps: number;
  width: number;
  height: number;
  mode: 'shorts' | 'compilation';
  title: string;
  transitionFrames: number; // fade between clips in compilation mode
  outro?: {src: string; durationInFrames: number} | null; // campaign end card
  style?: 'short' | 'countdown' | 'longform' | 'montage';
  videoEngine?: 'media' | 'offthread'; // benchmark override; default: media when rendering
  description?: string;
  hashtags?: string[];
  clips: Clip[];
};

export type ThumbProps = {
  image: string; // path relative to remotion/public
  text: string;
  credit: string;
  width: number;
  height: number;
};
