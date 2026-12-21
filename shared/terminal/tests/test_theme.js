/** 하단 터미널 테마 종류 전환 시 라이트 팔레트만 바뀌고 다른 설정을 보존하는지 검사한다. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const selectTheme = require('../select_theme');
const source = fs.readFileSync(path.resolve(__dirname, '../../../.vscode/settings.json'), 'utf8');
const auto = selectTheme(source, '자동');
const light = selectTheme(auto, '라이트');
const dark = selectTheme(light, '다크');
const themeNames = text => Object.keys(JSON.parse(text)['workbench.colorCustomizations']).filter(key => key.startsWith('['));

assert.deepEqual(themeNames(auto), ['[*Light*]']);
assert.deepEqual(themeNames(light), ['[*]']);
assert.deepEqual(themeNames(dark), []);
assert.equal(JSON.parse(light)['workbench.colorCustomizations']['[*]']['terminal.background'], '#F2EBE6');
assert.equal(JSON.parse(dark)['workbench.colorCustomizations']['terminal.background'], '#282421');
assert.equal(JSON.parse(dark)['terminal.integrated.defaultProfile.windows'], 'Nestlab Bash');
assert.equal(selectTheme(dark, '자동'), auto);
assert.throws(() => selectTheme(auto, '기타'));
assert.throws(() => selectTheme(auto, 'toString'));
