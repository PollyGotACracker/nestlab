/** 전체 창 터미널이 테마 종류와 편집기 테마 이름에 맞는 팔레트를 고르는지 검사한다. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const readPalette = require('../read_palette');
const selectTheme = require('../select_theme');
const source = fs.readFileSync(path.resolve(__dirname, '../../../.vscode/settings.json'), 'utf8');
const [dark, light, auto] = ['다크', '라이트', '자동'].map(mode => selectTheme(source, mode));

assert.deepEqual(readPalette(dark, 'Default Light Modern'), readPalette(dark, 'Default Dark Modern'));
assert.equal(readPalette(dark, 'Default Light Modern').mode, 'dark');
assert.equal(readPalette(dark, 'Default Light Modern').theme.background, '#282421');
assert.equal(readPalette(light, 'Default Dark Modern').mode, 'light');
assert.equal(readPalette(light, 'Default Dark Modern').theme.background, '#F2EBE6');
assert.equal(readPalette(auto, 'Default Light Modern').theme.background, '#F2EBE6');
assert.equal(readPalette(auto, 'Default Dark Modern').theme.background, '#282421');
assert.equal(readPalette(dark, '').theme.brightRed, '#FFC2B7');
assert.equal(readPalette(dark, '').theme.cursor, '#FFE7C1');
