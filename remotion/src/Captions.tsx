import React, {useMemo} from 'react';
import {AbsoluteFill, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {SEAM} from './Overlay';
import {Layout, Word} from './types';

type Page = {start: number; end: number; words: Word[]};

const MAX_WORDS = 3;
const GAP_BREAK = 0.6;

// Group words into short pages (max 3 words, break on pauses or sentence ends).
const toPages = (words: Word[]): Page[] => {
  const pages: Page[] = [];
  let cur: Word[] = [];
  const flush = () => {
    if (cur.length) pages.push({start: cur[0].start, end: cur[cur.length - 1].end, words: cur});
    cur = [];
  };
  words.forEach((w, i) => {
    const prev = words[i - 1];
    if (cur.length >= MAX_WORDS || (prev && w.start - prev.end > GAP_BREAK)) flush();
    cur.push(w);
    if (/[.!?]$/.test(w.word)) flush();
  });
  flush();
  // Each page stays until the next one starts (max 0.8s after its last word).
  return pages.map((p, i) => ({
    ...p,
    end: Math.min(pages[i + 1]?.start ?? Infinity, p.end + 0.8),
  }));
};

export const Captions: React.FC<{words: Word[]; layout?: Layout}> = ({words, layout}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const pages = useMemo(() => toPages(words), [words]);
  const t = frame / fps;
  const page = pages.find((p) => t >= p.start && t < p.end);
  if (!page) return null;

  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;
  const onSeam = layout === 'streamer'; // straddle the facecam/gameplay boundary
  const pop = spring({frame: frame - Math.round(page.start * fps), fps, config: {damping: 14, stiffness: 220}});

  return (
    <AbsoluteFill
      style={
        onSeam
          ? {alignItems: 'center', top: height * SEAM, bottom: 'auto', height: 0, justifyContent: 'center'}
          : {justifyContent: 'flex-end', alignItems: 'center', paddingBottom: vertical ? height * 0.27 : height * 0.14}
      }
    >
      <div
        style={{
          transform: `scale(${0.85 + 0.15 * pop})`,
          maxWidth: width * 0.9,
          textAlign: 'center',
          fontFamily: '"Arial Black", "Segoe UI Black", Impact, sans-serif',
          fontWeight: 900,
          fontSize: (onSeam ? 54 : vertical ? 62 : 54) * unit,
          lineHeight: 1.15,
          textTransform: 'uppercase',
          color: 'white',
          WebkitTextStroke: `${(onSeam ? 8 : 9) * unit}px black`,
          paintOrder: 'stroke fill',
          textShadow: `0 ${6 * unit}px ${18 * unit}px rgba(0,0,0,0.6)`,
        }}
      >
        {page.words.map((w, i) => {
          const active = t >= w.start && t < w.end + 0.05;
          return (
            <span key={i} style={{color: active ? '#FFE14D' : 'white'}}>
              {w.word}
              {i < page.words.length - 1 ? ' ' : ''}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
