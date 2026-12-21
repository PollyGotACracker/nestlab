/** 하단 터미널의 라이트 팔레트 적용 조건만 변경한다. */
const fs = require('node:fs');
const path = require('node:path');
const lightPalette = require('./light_palette.json');

// 테마 종류별로 라이트 팔레트를 적용할 편집기 테마 이름 조건. 다크는 라이트 팔레트를 넣지 않는다.
const LIGHT_THEME_NAMES = {다크: null, 라이트: '[*]', 자동: '[*Light*]'};

// 설정 JSON 문자열에서 이전 라이트 팔레트를 지우고 고른 테마 종류의 라이트 팔레트를 넣은 문자열을 반환한다.
function selectTheme(source, mode) {
  if (!Object.hasOwn(LIGHT_THEME_NAMES, mode)) throw Error('지원하지 않는 테마입니다.');
  const settings = JSON.parse(source);
  const colors = Object.fromEntries(Object.entries(settings['workbench.colorCustomizations'] ?? {})
    .filter(([key]) => !key.startsWith('[')));
  if (LIGHT_THEME_NAMES[mode]) colors[LIGHT_THEME_NAMES[mode]] = lightPalette;
  return JSON.stringify({...settings, 'workbench.colorCustomizations': colors}, null, 2) + '\n';
}

if (require.main === module) {
  const file = path.resolve(__dirname, '../../.vscode/settings.json');
  const source = fs.readFileSync(file, 'utf8');
  const updated = selectTheme(source, process.argv[2]);
  if (source !== updated) fs.writeFileSync(file, updated);
}
module.exports = selectTheme;
