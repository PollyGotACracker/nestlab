/** 전체 창 터미널이 테마 종류와 편집기 테마 이름에 맞는 팔레트를 고르는지 검사한다. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const readPalette = require('../read_palette');
const {selectTheme} = require('../select_theme');
const source = fs.readFileSync(path.resolve(__dirname, '../../../.vscode/settings.json'), 'utf8');
const [dark, light, auto] = ['다크', '라이트', '자동'].map(mode => selectTheme('{}', mode));
const read = (user, editorTheme) => readPalette(source, editorTheme, user);

assert.deepEqual(read(dark, 'Default Light Modern'), read(dark, 'Default Dark Modern'));
assert.equal(read(dark, 'Default Light Modern').mode, 'dark');
assert.equal(read(dark, 'Default Light Modern').theme.background, '#282421');
assert.equal(read(light, 'Default Dark Modern').mode, 'light');
assert.equal(read(light, 'Default Dark Modern').theme.background, '#F2EBE6');
assert.equal(read(auto, 'Default Light Modern').theme.background, '#F2EBE6');
assert.equal(read(auto, 'Default Dark Modern').theme.background, '#282421');
assert.equal(read(dark, '').theme.brightRed, '#FFC2B7');
assert.equal(read(dark, '').theme.cursor, '#FFE7C1');
