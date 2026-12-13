import * as Location from 'expo-location';

const RESTART_MS = 1500;
const STALL_MS = 15_000;

// 끊기지 않는 위치 구독. expo-location 은 위치를 잠깐만 못 잡아도(실내·지하) 갱신을 영영 멈추므로
// 오류가 나거나 한동안 소식이 없으면 구독을 새로 만든다.
export function watchLocation(onFix: (loc: Location.LocationObject) => void): () => void {
  let sub: Location.LocationSubscription | null = null;
  let closed = false;
  let lastAt = 0;
  let generation = 0;
  let retry: ReturnType<typeof setTimeout> | undefined;

  const start = async () => {
    const mine = ++generation;
    lastAt = Date.now();
    sub?.remove();
    sub = null;
    const again = () => {
      if (closed || mine !== generation) return;
      clearTimeout(retry);
      retry = setTimeout(() => void start(), RESTART_MS);
    };
    try {
      const next = await Location.watchPositionAsync(
        { accuracy: Location.Accuracy.High, distanceInterval: 5 },
        (loc) => {
          if (closed || mine !== generation) return;
          lastAt = Date.now();
          onFix(loc);
        },
        again,
      );
      if (closed || mine !== generation) next.remove();
      else sub = next;
    } catch {
      again();
    }
  };

  void start();
  // 가만히 서 있으면 새 위치가 오지 않는 것이 정상이지만, 다시 구독해도 현재 위치를 한 번 더 받을 뿐이다.
  const watchdog = setInterval(() => {
    if (Date.now() - lastAt > STALL_MS) void start();
  }, 5000);

  return () => {
    closed = true;
    clearInterval(watchdog);
    clearTimeout(retry);
    sub?.remove();
  };
}
