import { useEffect, useState } from 'react';
import { Polyline } from 'react-native-maps';

import type { Trail } from '../../api/gameApi';

// 지도 위 산책로 — 노란빛이 천천히 밝아졌다 어두워진다.
export default function TrailLines({ trails }: { trails: Trail[] }) {
  const [bright, setBright] = useState(true);
  useEffect(() => {
    const t = setInterval(() => setBright((b) => !b), 900);
    return () => clearInterval(t);
  }, []);

  return (
    <>
      {trails.flatMap((t) => {
        const coordinates = t.polyline.map(([latitude, longitude]) => ({ latitude, longitude }));
        const line = (key: string, strokeWidth: number, strokeColor: string, zIndex: number) => (
          <Polyline
            key={`${t.trail_id}-${key}`}
            coordinates={coordinates}
            strokeWidth={strokeWidth}
            strokeColor={strokeColor}
            lineCap="round"
            lineJoin="round"
            zIndex={zIndex}
          />
        );
        return [
          line('glow', bright ? 24 : 17, bright ? 'rgba(255,214,0,0.30)' : 'rgba(255,214,0,0.16)', 1),
          line('halo', 13, bright ? 'rgba(255,221,51,0.60)' : 'rgba(255,221,51,0.40)', 2),
          line('core', 6, '#FFC400', 3),
        ];
      })}
    </>
  );
}
