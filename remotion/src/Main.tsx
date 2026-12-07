import React from 'react';
import {AbsoluteFill, getRemotionEnvironment, OffthreadVideo, Sequence, staticFile} from 'remotion';
import {Video} from '@remotion/media';
import {linearTiming, TransitionSeries} from '@remotion/transitions';
import {fade} from '@remotion/transitions/fade';
import {Captions} from './Captions';
import {EffectsLayer, useCameraFx} from './Effects';
import {Overlay} from './Overlay';
import {Clip, MainProps} from './types';

// Rendering: <Video> from @remotion/media decodes with WebCodecs (lighter than OffthreadVideo's CPU
// decoder). The player preview keeps OffthreadVideo. Props can force one: videoEngine 'media' | 'offthread'.
// Renders stay silent: FFmpeg mixes clip audio, SFX and outro afterwards (render.build_audio). The player
// preview plays the clip's own sound so you can judge the moment.
const BaseVideo: React.FC<{src: string; engine?: string}> = ({src, engine}) => {
  const rendering = getRemotionEnvironment().isRendering;
  const useMedia = engine ? engine === 'media' : rendering;
  return useMedia ? (
    <Video src={staticFile(src)} muted={rendering} />
  ) : (
    <OffthreadVideo src={staticFile(src)} muted={rendering} />
  );
};

const ClipScene: React.FC<{clip: Clip; engine?: string}> = ({clip, engine}) => {
  const camera = useCameraFx(clip.effects);
  return (
    <AbsoluteFill style={{backgroundColor: 'black', overflow: 'hidden'}}>
      {/* Base clip is already composed to the output frame by FFmpeg (GPU). */}
      <AbsoluteFill style={camera}>
        <BaseVideo src={clip.src} engine={engine} />
      </AbsoluteFill>
      <EffectsLayer effects={clip.effects} />
      <Captions words={clip.words} layout={clip.layout} />
      <Overlay clip={clip} />
    </AbsoluteFill>
  );
};

export const bodyFrames = (p: MainProps) => {
  const sum = p.clips.reduce((a, c) => a + c.durationInFrames, 0);
  return p.mode === 'compilation' ? sum - Math.max(0, p.clips.length - 1) * p.transitionFrames : sum;
};

const Body: React.FC<MainProps> = ({clips, mode, transitionFrames, videoEngine}) => {
  if (mode === 'shorts' || clips.length === 1) {
    return <ClipScene clip={clips[0]} engine={videoEngine} />;
  }
  return (
    <TransitionSeries>
      {clips.map((clip, i) => (
        <React.Fragment key={clip.src}>
          {i > 0 && (
            <TransitionSeries.Transition presentation={fade()} timing={linearTiming({durationInFrames: transitionFrames})} />
          )}
          <TransitionSeries.Sequence durationInFrames={clip.durationInFrames}>
            <ClipScene clip={clip} engine={videoEngine} />
          </TransitionSeries.Sequence>
        </React.Fragment>
      ))}
    </TransitionSeries>
  );
};

export const Main: React.FC<MainProps> = (props) => {
  if (props.clips.length === 0) {
    return <AbsoluteFill style={{backgroundColor: '#111'}} />;
  }
  const body = bodyFrames(props);
  return (
    <AbsoluteFill style={{backgroundColor: 'black'}}>
      <Sequence durationInFrames={body}>
        <Body {...props} />
      </Sequence>
      {props.outro && (
        // Campaign end card, played untouched (no overlays, no filters) right after the clip.
        <Sequence from={body} durationInFrames={props.outro.durationInFrames}>
          <AbsoluteFill style={{backgroundColor: 'black'}}>
            <OffthreadVideo src={staticFile(props.outro.src)} style={{width: '100%', height: '100%', objectFit: 'contain'}} />
          </AbsoluteFill>
        </Sequence>
      )}
    </AbsoluteFill>
  );
};
