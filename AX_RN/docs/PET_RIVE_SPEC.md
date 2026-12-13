# 펫 Rive 애니메이션 규격

AX 앱의 펫은 Rive 뼈대(bone) 애니메이션으로 움직입니다. 디자이너가 아래 규격대로 `.riv` 파일을 만들면 앱이 그대로 불러옵니다. 파일이 없는 종은 PNG 원화에 간단한 몸 전체 동작(숨쉬기, 반응 동작)만 붙여서 보여줍니다.

## 1. 원본 그림

- `assets/pets/png/<species_id>_<stage>.png` — 종별·단계별 원화(512×512, 투명 배경)이고, 공용 알은 `assets/pets/png/egg.png`입니다.
- 펫은 4단계로 자랍니다: **알 → 반쯤 부화 → 아기 → 성체** (청소년 단계는 없음).
- PNG 한 장을 Rive로 가져와 **메시(mesh)를 씌우고 뼈에 가중치를 칠해** 움직입니다. 부위별 레이어가 없으므로 눈 깜빡임처럼 그림 일부를 바꾸는 동작은 넣지 않습니다.
- 뼈 위치와 동작 느낌은 시안 페이지(몽실 본 애니메이션)를 참고합니다.
- 다리는 항상 바닥에 붙어 있게 그렸습니다. 걷기 동작도 발을 떼지 않고 몸의 리듬으로 표현합니다.

## 2. 파일 구성

| 파일 | 아트보드 이름 |
|---|---|
| `assets/pets/rive/<species_id>.riv` (16개) | `hatching`, `baby`, `adult` |
| `assets/pets/rive/egg.riv` (공용) | `egg` |

- 아트보드 크기는 512 × 512, 원화 PNG와 같은 좌표계입니다. 발(그림자)이 아래 가운데에 오게 합니다. 앱은 `Fit.Contain`과 `Alignment.BottomCenter`로 그립니다.
- 앱에서 아트보드 이름으로 단계를 고르니, 이름을 정확히 지켜 주세요.

## 3. 뼈대 (권장)

`root` 아래에 `body`를 두고, 나머지 뼈를 부위 이름과 같게 짓습니다.

```
root
└─ body
   ├─ head ─ ear_l, ear_r   (눈·입은 뼈 대신 모양 애니메이션으로)
   ├─ arm_l, arm_r
   ├─ leg_l, leg_r
   └─ tail
prop 은 손에 든 소품이면 arm 뼈에, 아니면 body 에 묶습니다.
```

## 4. 상태 머신

모든 아트보드에 이름이 **`Pet`**인 상태 머신 하나를 둡니다. 입력 이름은 아래와 같아야 앱이 호출할 수 있습니다.

| 입력 | 종류 | 앱이 보내는 때 | 기대 동작 |
|---|---|---|---|
| `tap` | Trigger | 펫을 톡 쳤을 때 | 고개 갸웃·귀 쫑긋 (약 0.6초) |
| `eat` | Trigger | 밥·간식을 먹였을 때 | 오물오물 먹기 (약 1초) |
| `happy` | Trigger | 장난감을 줬을 때 | 제자리 깡충 + 꼬리 흔들기 |
| `levelUp` | Trigger | 레벨이 올랐을 때 | 크게 점프 + 반짝임 |
| `talk` | Trigger | 펫이 말을 걸 때(인카운터) | 입 벙긋 + 손 흔들기 |
| `hungry` | Boolean | 포만감 30 미만 | 기운 없는 대기 동작 (축 처짐, 느린 숨) |
| `walking` | Boolean | 지도 화면에서 | 제자리 걷기 반복 |

- 기본 상태는 **대기(idle)** 반복입니다: 숨쉬기(몸 위아래 1~2px), 3~5초마다 눈 깜빡임, 귀·꼬리 살랑임.
- 트리거 동작이 끝나면 대기(또는 `hungry`/`walking` 상태)로 돌아옵니다.
- 단계별 성격을 살려 주세요: 아기는 뒤뚱거리고 동작이 크게 과장되며, 성체는 차분하고 힘 있게 움직입니다.

### `egg.riv`

| 입력 | 종류 | 기대 동작 |
|---|---|---|
| `tap` | Trigger | 좌우로 흔들림 |

대기 상태에서는 몇 초마다 살짝 흔들립니다.

## 5. 앱에 등록하기

`.riv` 파일을 `assets/pets/rive/`에 넣고 `src/game/petRive.ts`에 한 줄씩 등록합니다.

```ts
export const PET_RIVE: Record<string, number> = {
  cloud_lamb: require('../../assets/pets/rive/cloud_lamb.riv'),
  // ...
};
export const EGG_RIVE: number | null = require('../../assets/pets/rive/egg.riv');
```

등록한 종부터 바로 Rive로 바뀌고, 나머지 종은 SVG 대체 애니메이션을 그대로 씁니다. `.riv`는 네이티브 번들에 들어가므로 등록한 뒤에는 앱을 다시 빌드해야 합니다.
