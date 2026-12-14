import { Canvas, Group, ImageShader, useClock, useImage, Vertices } from '@shopify/react-native-skia';
import { forwardRef, useImperativeHandle, useMemo } from 'react';
import { useDerivedValue, useSharedValue, withSequence, withSpring, withTiming } from 'react-native-reanimated';

import { PET_RIGS } from '../game/petRigs';
import type { PetAction } from '../game/petRive';
import type { PetStage } from '../game/stages';

// PNG 한 장에 메시를 씌우고 자동 뼈대 4개(발·몸통·머리·윗부분)로 움직이는 펫.
// 뼈 구간은 scripts/gen_pet_rigs.py 가 잰 몸 범위로 정한다. 계산은 UI 스레드(worklet)에서 매 프레임 한다.

export const S = 512; // 그림 좌표계
export const PAD = 80; // 점프용 위 여백
const N = 26; // 메시 해상도 (N x N 칸)
const ACTIONS: PetAction[] = ['tap', 'eat', 'happy', 'levelUp', 'talk', 'tickle'];
const ACT_DUR = [0.7, 1.2, 1.3, 1.6, 1.0, 0.9];

export type SkinnedPetHandle = {
  play: (action: PetAction) => void;
  // 터치 놀이: 손가락 위치(펫 중심 기준 -1~1)를 바라보고, 문지르는 세기·꾹 누르기에 반응한다
  look: (x: number, y: number) => void;
  rub: (strength: number) => void;
  squish: (on: boolean) => void;
  release: () => void;
};

// 화면(뷰) 좌표의 몸 범위 [x0, y0, x1, y1] — 터치가 머리인지 몸인지 가르는 데 쓴다
export const bodyBoxInView = (rigKey: string, size: number): [number, number, number, number] => {
  const [x0, y0, x1, y1] = PET_RIGS[rigKey] ?? [0, 0, S, S];
  const k = size / S;
  return [x0 * k, (y0 + PAD) * k, x1 * k, (y1 + PAD) * k];
};

type Props = {
  image: number; // require() 한 PNG
  rigKey: string; // PET_RIGS 키 (<species>_<stage> 또는 egg)
  stage: PetStage;
  size: number;
  hungry?: boolean;
  walking?: boolean;
};

const smooth = (a: number, b: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

// 단계별 구간 비율 [목, 윗부분, 발] (몸 높이 대비, 위에서부터)
const BANDS: Record<PetStage, [number, number, number]> = {
  egg: [0.5, 0.2, 2],
  hatching: [0.52, 0.22, 0.55],
  baby: [0.56, 0.3, 0.88],
  adult: [0.5, 0.27, 0.9],
};

function buildMesh(rigKey: string, stage: PetStage) {
  const [x0, y0, x1, y1] = PET_RIGS[rigKey] ?? [0, 0, S, S];
  const h = y1 - y0;
  const [nF, tF, fF] = BANDS[stage];
  const rig = { cx: (x0 + x1) / 2, y1, neckY: y0 + nF * h, topY: y0 + tF * h };
  const feetY = y0 + fF * h;

  const rest: number[] = [];
  const weights: number[] = [];
  for (let j = 0; j <= N; j++) {
    for (let i = 0; i <= N; i++) {
      const x = (i / N) * S;
      const y = (j / N) * S;
      rest.push(x, y);
      let root = 0, body = 0, head = 0, top = 0;
      if (stage === 'egg') {
        body = 1;
      } else if (stage === 'hatching') {
        root = smooth(feetY - 0.04 * h, feetY + 0.04 * h, y);
        top = (1 - smooth(rig.topY - 0.04 * h, rig.topY + 0.08 * h, y)) * (1 - root);
        head = 1 - root - top;
      } else {
        root = smooth(feetY - 0.05 * h, feetY + 0.03 * h, y);
        top = 1 - smooth(rig.topY - 0.04 * h, rig.topY + 0.08 * h, y);
        head = Math.max(0, 1 - smooth(rig.neckY - 0.07 * h, rig.neckY + 0.07 * h, y) - top);
        body = Math.max(0, 1 - root - head - top);
      }
      const sum = root + body + head + top || 1;
      weights.push(root / sum, body / sum, head / sum, top / sum);
    }
  }
  const indices: number[] = [];
  for (let j = 0; j < N; j++) {
    for (let i = 0; i < N; i++) {
      const k = j * (N + 1) + i;
      indices.push(k, k + 1, k + N + 1, k + 1, k + N + 2, k + N + 1);
    }
  }
  const textures = [];
  for (let v = 0; v < rest.length; v += 2) textures.push({ x: rest[v], y: rest[v + 1] });
  return { rig, rest, weights, indices, textures };
}

const SkinnedPet = forwardRef<SkinnedPetHandle, Props>(function SkinnedPet(
  { image, rigKey, stage, size, hungry = false, walking = false },
  ref,
) {
  const img = useImage(image);
  const mesh = useMemo(() => buildMesh(rigKey, stage), [rigKey, stage]);
  const clock = useClock();
  const actKind = useSharedValue(-1);
  const actStart = useSharedValue(0);
  const lookX = useSharedValue(0);
  const lookY = useSharedValue(0);
  const rubV = useSharedValue(0);
  const squishV = useSharedValue(0);
  const phase = useMemo(() => Math.random() * 10, []);
  const isEgg = stage === 'egg';
  const isHatching = stage === 'hatching';

  useImperativeHandle(ref, () => ({
    play: (action: PetAction) => {
      actKind.value = ACTIONS.indexOf(action);
      actStart.value = clock.value;
    },
    look: (x: number, y: number) => {
      lookX.value = withSpring(Math.max(-1, Math.min(1, x)), { damping: 14, stiffness: 160 });
      lookY.value = withSpring(Math.max(-1, Math.min(1, y)), { damping: 14, stiffness: 160 });
    },
    rub: (strength: number) => {
      const v = Math.max(rubV.value, Math.min(1, strength));
      rubV.value = withSequence(withTiming(v, { duration: 60 }), withTiming(0, { duration: 900 }));
    },
    squish: (on: boolean) => {
      // 누르는 동안 천천히 눌리고, 놓으면 스프링으로 튕겨 오른다 (음수로 넘어가며 위로 늘어남)
      squishV.value = on ? withTiming(1, { duration: 700 }) : withSpring(0, { damping: 4, stiffness: 180 });
    },
    release: () => {
      lookX.value = withSpring(0, { damping: 10, stiffness: 90 });
      lookY.value = withSpring(0, { damping: 10, stiffness: 90 });
    },
  }));

  const vertices = useDerivedValue(() => {
    const t = clock.value / 1000 + phase;
    const { cx, y1, neckY, topY } = mesh.rig;

    // 뼈별 로컬 포즈: [회전, 가로배율, 세로배율, 이동y]
    let rR = 0, rSx = 1, rSy = 1, rTy = 0;
    let bR = 0, bSx = 1, bSy = 1;
    let hR = 0, hTy = 0;
    let tR = 0;

    const br = Math.sin((t * Math.PI * 2) / (hungry ? 4 : 2.6));
    if (isEgg) {
      const cyc = t % 3.2;
      bR = cyc < 0.6 ? Math.sin((cyc / 0.6) * Math.PI * 3) * 0.09 * (1 - cyc / 0.6) : 0;
    } else {
      bSy = 1 + br * (hungry ? 0.012 : 0.025);
      bSx = 1 - br * 0.01;
      hR = Math.sin(t * 0.9) * 0.025 + (hungry ? 0.07 : 0);
      hTy = hungry ? 5 : 0;
      tR = Math.sin(t * 2.2) * 0.05;
      if (isHatching) hTy += Math.sin(t * 1.6) * 4;
      if (walking) {
        const w = t * 7;
        bSy *= 1 - Math.abs(Math.sin(w)) * 0.03;
        bR = Math.sin(w / 2) * 0.035;
        hTy += Math.abs(Math.sin(w)) * 3;
      }
    }

    const k = actKind.value;
    if (k >= 0) {
      const u = (clock.value - actStart.value) / 1000 / ACT_DUR[k];
      if (u >= 1) {
        actKind.value = -1;
      } else {
        const bump = (a: number, b: number) => (u < a || u > b ? 0 : Math.sin(((u - a) / (b - a)) * Math.PI));
        if (k === 0 || k === 4) {
          hR += 0.2 * bump(0, 1);
          tR += 0.3 * Math.sin(u * 18) * (1 - u);
          if (isEgg) bR += Math.sin(u * 30) * 0.1 * (1 - u);
        } else if (k === 5) {
          // 간지럼: 몸을 빠르게 비틀며 꿈틀
          const fade = 1 - u;
          bR += Math.sin(u * 42) * 0.07 * fade;
          bSx *= 1 + Math.sin(u * 42) * 0.03 * fade;
          hTy += 5 * Math.abs(Math.sin(u * 21)) * fade;
          tR += 0.25 * Math.sin(u * 30) * fade;
        } else if (k === 1) {
          hR += 0.04 * Math.sin(u * 30) * bump(0.05, 0.95);
          hTy += 12 * bump(0, 0.25) + 5 * Math.abs(Math.sin(u * 15)) * bump(0.2, 1);
        } else {
          const big = k === 3 ? 1.6 : 1;
          const hops = k === 3 ? 1 : 2;
          const kk = (u * hops) % 1;
          const b2 = (a: number, b: number) => (kk < a || kk > b ? 0 : Math.sin(((kk - a) / (b - a)) * Math.PI));
          const sq = b2(0, 0.2) + b2(0.8, 1);
          const air = b2(0.2, 0.8);
          rR = k === 3 ? Math.sin(u * Math.PI * 2) * 0.1 : 0;
          rSx = 1 + 0.1 * sq - 0.04 * air;
          rSy = 1 - 0.14 * sq + 0.08 * air;
          rTy = -80 * big * air;
          tR += 0.4 * air * Math.sin(u * 20);
        }
      }
    }

    // 터치 놀이 — 손가락 쪽으로 고개(알은 몸)를 기울이고, 문지르면 윗부분이 흔들리고, 꾹 누르면 눌린다
    const lx = lookX.value, ly = lookY.value, rb = rubV.value, sq = squishV.value;
    if (isEgg) {
      bR += lx * 0.12 + rb * Math.sin(t * 22) * 0.06;
    } else {
      hR += lx * 0.2;
      hTy += ly * 6;
      bR += lx * 0.04;
      tR += rb * Math.sin(t * 24) * 0.22;
      bSx *= 1 + rb * 0.025 * Math.sin(t * 24);
    }
    rSy *= 1 - 0.16 * sq;
    rSx *= 1 + 0.1 * sq;

    // 아핀 행렬 [a,b,c,d,e,f] 합성: 부모 × (피벗 기준 회전·배율·이동)
    const around = (px: number, py: number, rot: number, sx: number, sy: number, ty: number) => {
      const c = Math.cos(rot), s = Math.sin(rot);
      const a = c * sx, b = s * sx, cc = -s * sy, d = c * sy;
      return [a, b, cc, d, px - (a * px + cc * py), py + ty - (b * px + d * py)];
    };
    const mul = (m: number[], n: number[]) => [
      m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
      m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
      m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5],
    ];
    const R = around(cx, y1, rR, rSx, rSy, rTy);
    const B = mul(R, around(cx, y1, bR, bSx, bSy, 0));
    const H = mul(B, around(cx, neckY, hR, 1, 1, hTy));
    const T = mul(H, around(cx, topY, tR, 1, 1, 0));
    const Ms = [R, B, H, T];

    const out = [];
    const rest = mesh.rest;
    const w = mesh.weights;
    for (let v = 0; v < rest.length / 2; v++) {
      const x = rest[v * 2], y = rest[v * 2 + 1];
      let X = 0, Y = 0;
      for (let i = 0; i < 4; i++) {
        const wi = w[v * 4 + i];
        if (wi < 0.0001) continue;
        const m = Ms[i];
        X += wi * (m[0] * x + m[2] * y + m[4]);
        Y += wi * (m[1] * x + m[3] * y + m[5]);
      }
      out.push({ x: X, y: Y });
    }
    return out;
  });

  const scale = size / S;
  if (!img) return null;
  return (
    <Canvas style={{ width: size, height: (size * (S + PAD)) / S }}>
      <Group transform={[{ scale }, { translateY: PAD }]}>
        <Vertices vertices={vertices} textures={mesh.textures} indices={mesh.indices} mode="triangles">
          <ImageShader image={img} fit="none" x={0} y={0} width={S} height={S} />
        </Vertices>
      </Group>
    </Canvas>
  );
});

export default SkinnedPet;
