import React from 'react';
import {AbsoluteFill, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {Clip} from './types';

const HOOK_SECONDS = 3;
export const SEAM = 640 / 1920; // facecam/gameplay boundary in the streamer layout
// Lowest point still clear of social app UI (TikTok, Reels and Shorts overlay ~25% at the bottom).
export const SAFE_BOTTOM = 0.74;

// Brutalist hook: flat colors, thick black outline, hard offset layers, no blur, no rounded corners.
const BrutalHook: React.FC<{text: string; unit: number; vertical: boolean; maxWidth: number}> = ({
  text,
  unit,
  vertical,
  maxWidth,
}) => {
  const border = 7 * unit;
  const box: React.CSSProperties = {position: 'absolute', inset: 0, border: `${border}px solid #000`};
  return (
    <div style={{position: 'relative', maxWidth}}>
      <div style={{...box, background: '#000', transform: `translate(${22 * unit}px, ${22 * unit}px)`}} />
      <div style={{...box, background: '#FF3D7F', transform: `translate(${11 * unit}px, ${11 * unit}px)`}} />
      <div
        style={{
          position: 'relative',
          background: '#FFE14D',
          color: '#000',
          border: `${border}px solid #000`,
          padding: `${16 * unit}px ${30 * unit}px ${12 * unit}px`,
          fontSize: (vertical ? 84 : 64) * unit,
          fontWeight: 900,
          lineHeight: 1.02,
          letterSpacing: -1 * unit,
          textAlign: 'center',
          textTransform: 'uppercase',
        }}
      >
        {text}
      </div>
    </div>
  );
};

// Long-form chapter lower-third: same brutalist language as the hook, but small and out of the way.
const CHAPTER_SECONDS = 4.5;
const ChapterCard: React.FC<{clip: Clip; unit: number}> = ({clip, unit}) => {
  const {fps} = useVideoConfig();
  // Opening segment: wait until the big hook is gone.
  const frame = useCurrentFrame() - (clip.hook ? HOOK_SECONDS * fps : 0);
  const enter = spring({frame: frame - 6, fps, config: {damping: 14, stiffness: 160}});
  const exit = interpolate(frame, [CHAPTER_SECONDS * fps - 10, CHAPTER_SECONDS * fps], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const x = interpolate(enter - exit, [0, 1], [-900 * unit, 0]);
  if (frame < 0 || frame > CHAPTER_SECONDS * fps) return null;
  return (
    <div style={{position: 'absolute', left: 60 * unit, top: 56 * unit, transform: `translateX(${x}px)`}}>
      <div
        style={{
          display: 'inline-block',
          background: '#FF3D7F',
          color: '#000',
          border: `${5 * unit}px solid #000`,
          fontSize: 26 * unit,
          fontWeight: 900,
          letterSpacing: 2 * unit,
          padding: `${4 * unit}px ${16 * unit}px`,
          textTransform: 'uppercase',
        }}
      >
        Chapter {clip.chapterNo ?? ''}
      </div>
      <div style={{position: 'relative', marginTop: -5 * unit}}>
        <div style={{position: 'absolute', inset: 0, background: '#000', transform: `translate(${12 * unit}px, ${12 * unit}px)`}} />
        <div
          style={{
            position: 'relative',
            background: '#FFE14D',
            color: '#000',
            border: `${6 * unit}px solid #000`,
            fontSize: 54 * unit,
            fontWeight: 900,
            lineHeight: 1.05,
            padding: `${10 * unit}px ${24 * unit}px ${8 * unit}px`,
            maxWidth: 1100 * unit,
            textTransform: 'uppercase',
          }}
        >
          {clip.chapter}
        </div>
      </div>
    </div>
  );
};

export const Overlay: React.FC<{clip: Clip}> = ({clip}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const unit = Math.min(width, height) / 1080;
  const vertical = height > width;

  const hookIn = spring({frame, fps, config: {damping: 12, stiffness: 180}});
  const hookOut = interpolate(frame, [HOOK_SECONDS * fps - 8, HOOK_SECONDS * fps], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <AbsoluteFill style={{fontFamily: '"Arial Black", "Segoe UI Black", Impact, sans-serif'}}>
      {clip.hook && hookOut > 0 && (
        <div
          style={{
            position: 'absolute',
            // Streamer layout: on the gameplay just under the seam captions, so the face stays clear.
            top: clip.layout === 'streamer' ? height * SEAM + 90 * unit : vertical ? height * 0.12 : height * 0.06,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'center',
            opacity: hookOut,
            transform: `scale(${1.1 - 0.1 * hookIn}) rotate(-2deg)`,
          }}
        >
          <BrutalHook text={clip.hook} unit={unit} vertical={vertical} maxWidth={width * 0.84} />
        </div>
      )}

      {clip.showChapter && clip.chapter && <ChapterCard clip={clip} unit={unit} />}

      {clip.rank !== null && (
        <div
          style={{
            position: 'absolute',
            top: 40 * unit,
            left: 40 * unit,
            background: 'rgba(0,0,0,0.75)',
            color: '#FFE14D',
            fontSize: 64 * unit,
            fontWeight: 900,
            padding: `${6 * unit}px ${26 * unit}px`,
            borderRadius: 14 * unit,
          }}
        >
          #{clip.rank}
        </div>
      )}

      {clip.watermark?.mode === 'fullframe' && (
        // Campaign template: a full-frame transparent PNG whose designer already placed the logo.
        <Img src={staticFile(clip.watermark.src)} style={{position: 'absolute', inset: 0, width: '100%', height: '100%'}} />
      )}
      {clip.watermark?.mode === 'auto' && (
        <Img
          src={staticFile(clip.watermark.src)}
          style={
            vertical
              ? {
                  // TikTok/Reels/Shorts cover the bottom ~25% (caption, account) and a right column
                  // (buttons): keep the logo centered and fully inside the safe area.
                  position: 'absolute',
                  left: '50%',
                  transform: 'translateX(-50%)',
                  bottom: height * (1 - SAFE_BOTTOM) + 70 * unit,
                  width: width * 0.36,
                  maxHeight: height * 0.1,
                  objectFit: 'contain',
                }
              : {position: 'absolute', right: 36 * unit, top: 30 * unit, width: width * 0.16, objectFit: 'contain'}
          }
        />
      )}

      {clip.credit && !clip.hideCredit && (
        <div
          style={{
            position: 'absolute',
            bottom: vertical ? height * (1 - SAFE_BOTTOM) + 16 * unit : 30 * unit,
            left: 0,
            right: 0,
            textAlign: 'center',
            color: 'rgba(255,255,255,0.85)',
            fontFamily: '"Segoe UI", Arial, sans-serif',
            fontWeight: 700,
            fontSize: 30 * unit,
            textShadow: '0 2px 8px rgba(0,0,0,0.8)',
          }}
        >
          sumber: {clip.credit}
        </div>
      )}
    </AbsoluteFill>
  );
};
