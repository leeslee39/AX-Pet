// src/game/petArt/*.ts 의 SVG 문자열을 디자이너용 .svg 파일로 내보낸다 (Rive 가져오기용).
// 사용: npm run export:pet-svg  →  assets/pets/svg/<species_id>_<stage>.svg
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const artDir = path.join(root, 'src/game/petArt');
const outDir = path.join(root, 'assets/pets/svg');
const STAGES = ['hatching', 'baby', 'adult'];

fs.mkdirSync(outDir, { recursive: true });

const withNamespace = (svg) =>
  svg.includes('xmlns=') ? svg : svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"');

let count = 0;
for (const file of fs.readdirSync(artDir)) {
  if (!file.endsWith('.ts') || file === 'index.ts') continue;
  const id = path.basename(file, '.ts');
  const src = fs.readFileSync(path.join(artDir, file), 'utf8');

  if (id === 'egg') {
    const m = src.match(/`(<svg[\s\S]*?<\/svg>)`/);
    if (m) {
      fs.writeFileSync(path.join(outDir, 'egg.svg'), withNamespace(m[1]));
      count++;
    }
    continue;
  }

  for (const stage of STAGES) {
    const m = src.match(new RegExp(`${stage}:\\s*\`(<svg[\\s\\S]*?<\\/svg>)\``));
    if (!m) {
      console.warn(`[skip] ${id}.${stage} 없음`);
      continue;
    }
    fs.writeFileSync(path.join(outDir, `${id}_${stage}.svg`), withNamespace(m[1]));
    count++;
  }
}
console.log(`${count}개 SVG → ${path.relative(root, outDir)}`);
