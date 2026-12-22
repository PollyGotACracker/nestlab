/** 테마 종류 전환 시 사용자 설정의 라이트 팔레트만 바뀌고 다른 설정을 보존하는지 검사한다. */
const assert = require('node:assert/strict');
const {selectTheme} = require('../select_theme');
const source = '{"editor.fontSize": 14, "workbench.colorCustomizations": {"[*]": {"editor.background": "#111111"},},}';
const auto = selectTheme(source, '자동');
const light = selectTheme(auto, '라이트');
const dark = selectTheme(light, '다크');
const colors = text => JSON.parse(text)['workbench.colorCustomizations'];

assert.equal(colors(auto)['[*Light*]']['terminal.background'], '#F2EBE6');
assert.deepEqual(colors(auto)['[*]'], {'editor.background': '#111111'});
assert.equal(colors(light)['[*]']['terminal.background'], '#F2EBE6');
assert.equal(colors(light)['[*Light*]'], undefined);
assert.deepEqual(colors(dark), {'[*]': {'editor.background': '#111111'}});
assert.equal(JSON.parse(dark)['editor.fontSize'], 14);
assert.equal(selectTheme(dark, '자동'), auto);
assert.throws(() => selectTheme(auto, '기타'));
assert.throws(() => selectTheme(auto, 'toString'));
assert.throws(() => selectTheme('{ // 주석\n}', '다크'));
