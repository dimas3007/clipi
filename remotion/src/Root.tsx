import {CalculateMetadataFunction, Composition} from 'remotion';
import {bodyFrames, Main} from './Main';
import {Thumb} from './Thumb';
import {MainProps, ThumbProps} from './types';

export const totalFrames = (props: MainProps) => Math.max(1, bodyFrames(props) + (props.outro?.durationInFrames ?? 0));

const calculateMetadata: CalculateMetadataFunction<MainProps> = ({props}) => ({
  durationInFrames: totalFrames(props),
  fps: props.fps,
  width: props.width,
  height: props.height,
});

const thumbMetadata: CalculateMetadataFunction<ThumbProps> = ({props}) => ({
  width: props.width,
  height: props.height,
});

const sample: MainProps = {
  fps: 30,
  width: 1080,
  height: 1920,
  mode: 'shorts',
  title: '',
  transitionFrames: 8,
  outro: null,
  clips: [],
};

const sampleThumb: ThumbProps = {image: '', text: 'HOOK', credit: '', width: 1080, height: 1920};

export const RemotionRoot: React.FC = () => (
  <>
    <Composition
      id="Main"
      component={Main}
      defaultProps={sample}
      calculateMetadata={calculateMetadata}
      durationInFrames={300}
      fps={30}
      width={1080}
      height={1920}
    />
    <Composition
      id="Thumb"
      component={Thumb}
      defaultProps={sampleThumb}
      calculateMetadata={thumbMetadata}
      durationInFrames={1}
      fps={30}
      width={1080}
      height={1920}
    />
  </>
);
