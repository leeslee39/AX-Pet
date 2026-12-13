// assets/pets/png/<species>_<stage>.png, egg.png 를 읽어 src/game/petImages.ts 를 생성한다.
// 사용: node scripts/gen_pet_images.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dir = path.join(root, 'assets/pets/png');
const STAGES = ['hatching', 'baby', 'adult'];
const files = fs.existsSync(dir) ? fs.readdirSync(dir).filter((f) => f.endsWith('.png')).sort() : [];

const bySpecies = {};
for (const f of files) {
  const m = f.match(/^(.+)_(hatching|baby|adult)\.png$/);
  if (m) (bySpecies[m[1]] ??= {})[m[2]] = f;
}
const req = (f) => `require('../../assets/pets/png/${f}')`;
const lines = Object.keys(bySpecies).sort().map((id) => {
  const entries = STAGES.filter((s) => bySpecies[id][s]).map((s) => `${s}: ${req(bySpecies[id][s])}`);
  return `  ${id}: { ${entries.join(', ')} },`;
});
const egg = files.includes('egg.png') ? req('egg.png') : 'null';

const out = `// 펫 PNG 레지스트리 — scripts/gen_pet_images.mjs 가 assets/pets/png 를 읽어 자동 생성한다. 직접 수정하지 말 것.
import type { PetStage } from './stages';

export const PET_IMAGES: Record<string, Partial<Record<Exclude<PetStage, 'egg'>, number>>> = {
${lines.join('\n')}
};

export const EGG_IMAGE: number | null = ${egg};
`;
fs.writeFileSync(path.join(root, 'src/game/petImages.ts'), out);
console.log(`${Object.keys(bySpecies).length}종, 알 ${egg === 'null' ? '없음' : '있음'} → src/game/petImages.ts`);
