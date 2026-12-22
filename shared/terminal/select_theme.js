/** 고른 테마 종류를 VS Code와 Cursor 사용자 설정의 라이트 팔레트 적용 조건으로 저장한다. */
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const lightPalette = require('./light_palette.json');

// 테마 종류별로 라이트 팔레트를 적용할 편집기 테마 이름 조건. 다크는 라이트 팔레트를 넣지 않는다.
const LIGHT_THEME_NAMES = {다크: null, 라이트: '[*]', 자동: '[*Light*]'};

// 후행 쉼표를 허용해 설정 JSON 문자열을 읽는다. 주석이 있으면 SyntaxError를 낸다.
function parseSettings(source) {
  return JSON.parse(source.replace(/,(\s*[}\]])/g, '$1'));
}

// 설치된 편집기의 사용자 설정 파일 경로를 반환한다.
function userSettingsFiles() {
  const root = process.platform === 'darwin'
    ? path.join(os.homedir(), 'Library', 'Application Support') : process.env.APPDATA;
  return ['Code', 'Cursor'].map(editor => path.join(root, editor, 'User'))
    .filter(dir => fs.existsSync(dir)).map(dir => path.join(dir, 'settings.json'));
}

// 사용자 설정 문자열의 라이트 팔레트 키를 고른 테마 종류의 조건으로 옮긴 문자열을 반환한다.
function selectTheme(source, mode) {
  if (!Object.hasOwn(LIGHT_THEME_NAMES, mode)) throw Error('지원하지 않는 테마입니다.');
  const settings = parseSettings(source);
  const colors = {...settings['workbench.colorCustomizations']};
  for (const name of Object.values(LIGHT_THEME_NAMES).filter(Boolean)) {
    const others = Object.entries(colors[name] ?? {}).filter(([key]) => !Object.hasOwn(lightPalette, key));
    if (others.length) colors[name] = Object.fromEntries(others);
    else delete colors[name];
  }
  const selected = LIGHT_THEME_NAMES[mode];
  if (selected) colors[selected] = {...colors[selected], ...lightPalette};
  return JSON.stringify({...settings, 'workbench.colorCustomizations': colors}, null, 2) + '\n';
}

if (require.main === module) {
  for (const file of userSettingsFiles()) {
    const source = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '{}';
    fs.writeFileSync(file, selectTheme(source, process.argv[2]));
  }
}
module.exports = {selectTheme, parseSettings, userSettingsFiles};
