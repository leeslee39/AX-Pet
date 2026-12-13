// 아이템 표시 정보 — id는 백엔드 app/game/catalog.py ITEMS 와 같다.
// 효과 수치는 서버가 내려주는 값을 쓰고, 여기서는 아이콘·정렬만 정한다.

export const ITEM_ICONS: Record<string, string> = {
  basic_meal: '🍚',
  diet_salad: '🥗',
  snack_cookie: '🍪',
  snack_berry: '🍓',
  treat_premium: '🍰',
  exp_orb: '🔮',
  toy_ball: '⚾',
};

export const ITEM_ORDER = Object.keys(ITEM_ICONS);

export const itemIcon = (id: string) => ITEM_ICONS[id] ?? '🎁';

export const EFFECT_LABELS: Record<string, string> = {
  satiety: '포만감',
  exp: '경험치',
  affinity: '친밀도',
};
