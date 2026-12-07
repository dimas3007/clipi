import React from 'react';
import {AbsoluteFill, Audio, Img, interpolate, Sequence, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {Gif} from '@remotion/gif';
import {Effect} from './types';

/** Zoom punch + shake applied to the clip video (captions/hook stay steady on top). */
export const useCameraFx = (effects: Effect[] | undefined): React.CSSProperties => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  let scale = 1;
  let dx = 0;
  let dy = 0;
  for (const e of effects || []) {
    const dur = e.dur ?? 0.6;
    if (t < e.t || t > e.t + dur) continue;
    const local = t - e.t;
    if (e.type === 'zoom') {
      // Snap in fast, hold, ease back out.
      const env = interpolate(local, [0, 0.08, Math.max(0.09, dur - 0.15), dur], [0, 1, 1, 0], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
      });
      scale = Math.max(scale, 1 + ((e.scale ?? 1.15) - 1) * env);
    } else if (e.type === 'shake') {
      const decay = 1 - local / dur;
      dx += Math.sin(local * 90) * 22 * decay;
      dy += Math.cos(local * 77) * 16 * decay;
    }
  }
  return {transform: `translate(${dx}px, ${dy}px) scale(${scale})`, transformOrigin: '50% 50%'};
};

const POS: Record<string, React.CSSProperties> = {
  top: {top: '8%', left: 0, right: 0, display: 'flex', justifyContent: 'center'},
  center: {top: '38%', left: 0, right: 0, display: 'flex', justifyContent: 'center'},
  'bottom-left': {top: '55%', left: '6%'},
  'bottom-right': {top: '55%', right: '12%'},
};

const Meme: React.FC<{e: Effect}> = ({e}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const pop = spring({frame, fps, config: {damping: 11, stiffness: 220}});
  const out = interpolate(frame, [(e.dur ?? 1.5) * fps - 6, (e.dur ?? 1.5) * fps], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const size = Math.min(width, height) * (e.pos === 'center' ? 0.55 : 0.4);
  const style: React.CSSProperties = {width: size, height: size, objectFit: 'contain'};
  return (
    <div style={{position: 'absolute', ...POS[e.pos || 'center'], opacity: out, transform: `scale(${0.4 + 0.6 * pop}) rotate(${(1 - pop) * -8}deg)`}}>
      {e.gif ? <Gif src={staticFile(e.src!)} width={size} height={size} fit="contain" /> : <Img src={staticFile(e.src!)} style={style} />}
    </div>
  );
};

/** Meme overlays and (for the in-browser preview) sound effects. Final renders mix SFX with FFmpeg. */
export const EffectsLayer: React.FC<{effects?: Effect[]; withAudio?: boolean}> = ({effects, withAudio = true}) => {
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      {(effects || []).map((e, i) => {
        const from = Math.round(e.t * fps);
        if (e.type === 'meme' && e.src) {
          return (
            <Sequence key={i} from={from} durationInFrames={Math.max(1, Math.round((e.dur ?? 1.5) * fps))}>
              <Meme e={e} />
            </Sequence>
          );
        }
        if (e.type === 'sfx' && e.src && withAudio) {
          return (
            <Sequence key={i} from={from} durationInFrames={Math.max(1, Math.round((e.len ?? 1) * fps))}>
              <Audio src={staticFile(e.src)} volume={e.volume ?? 0.8} />
            </Sequence>
          );
        }
        return null;
      })}
    </AbsoluteFill>
  );
};
