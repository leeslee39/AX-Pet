export type LatLng = { lat: number; lng: number };

const M_PER_DEG = 111_320;

export const distanceM = (a: LatLng, b: LatLng) => {
  const k = Math.cos((((a.lat + b.lat) / 2) * Math.PI) / 180);
  return Math.hypot((b.lat - a.lat) * M_PER_DEG, (b.lng - a.lng) * M_PER_DEG * k);
};

// 점에서 선([위도, 경도] 목록)까지 가장 가까운 거리
export const distanceToLineM = (p: LatLng, line: [number, number][]) => {
  const k = Math.cos((p.lat * Math.PI) / 180) * M_PER_DEG;
  let best = Infinity;
  for (let i = 0; i + 1 < line.length; i++) {
    const ax = (line[i][1] - p.lng) * k;
    const ay = (line[i][0] - p.lat) * M_PER_DEG;
    const dx = (line[i + 1][1] - p.lng) * k - ax;
    const dy = (line[i + 1][0] - p.lat) * M_PER_DEG - ay;
    const len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len)) : 0;
    best = Math.min(best, Math.hypot(ax + t * dx, ay + t * dy));
  }
  return best;
};
