import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {ThumbProps} from './types';

export const Thumb: React.FC<ThumbProps> = ({image, text, credit, width, height}) => {
  const vertical = height > width;
  const unit = Math.min(width, height) / 1080;
  return (
    <AbsoluteFill style={{backgroundColor: 'black'}}>
      <Img src={staticFile(image)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      <AbsoluteFill
        style={{
          background: 'linear-gradient(180deg, rgba(0,0,0,0) 35%, rgba(0,0,0,0.85) 100%)',
        }}
      />
      <AbsoluteFill
        style={{
          justifyContent: 'flex-end',
          alignItems: 'center',
          padding: `0 ${50 * unit}px ${(vertical ? 260 : 60) * unit}px`,
        }}
      >
        <div
          style={{
            fontFamily: '"Arial Black", "Segoe UI Black", Impact, sans-serif',
            fontWeight: 900,
            fontSize: (vertical ? 120 : 110) * unit,
            lineHeight: 1.05,
            textAlign: 'center',
            textTransform: 'uppercase',
            color: '#FFE14D',
            WebkitTextStroke: `${14 * unit}px black`,
            paintOrder: 'stroke fill',
            transform: 'rotate(-2deg)',
          }}
        >
          {text}
        </div>
        <div
          style={{
            marginTop: 24 * unit,
            fontFamily: '"Segoe UI", Arial, sans-serif',
            fontWeight: 800,
            fontSize: 40 * unit,
            color: 'white',
            textShadow: '0 2px 10px black',
          }}
        >
          {credit}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
