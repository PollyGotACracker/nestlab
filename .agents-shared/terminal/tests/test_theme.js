/** 편집기 테마 색상을 새 탭과 열려 있는 모든 탭에 반영하는지 검사한다. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const colors = {
  '--vscode-editor-background': '#111111',
  '--vscode-terminal-foreground': '#eeeeee',
  '--vscode-terminal-ansiRed': '#cc0000',
  '--vscode-terminal-ansiBrightBlue': '#00ccee'
};
const terminals = [];
const messages = [];
let update;
const element = {
  appendChild: child => child, querySelector: () => ({}),
  classList: {toggle() {}}, scrollIntoView() {}
};
const add = {};
const document = {
  documentElement: {}, querySelectorAll: () => [], querySelector: () => element,
  getElementById: id => id === 'add' ? add : element, createElement: () => ({...element})
};
vm.runInNewContext(fs.readFileSync(require.resolve('../render_terminal'), 'utf8'), {
  document, window: {addEventListener() {}}, innerWidth: 900, acquireVsCodeApi: () => ({postMessage: m => messages.push(m)}),
  getComputedStyle: () => ({getPropertyValue: key => colors[key] ?? ''}),
  MutationObserver: class {
    constructor(callback) { update = callback; }
    observe(root) { assert.equal(root, document.documentElement); }
  },
  ResizeObserver: class { observe() {} },
  Terminal: class {
    constructor(options) { this.options = options; terminals.push(this); }
    open() {} attachCustomKeyEventHandler(handler) { this.key = handler; } onData() {} focus() {}
  }
});
const initial = terminals[0].options.theme;
const shortcut = {type:'keydown', ctrlKey:true, altKey:true, code:'KeyU'};
assert.equal(terminals[0].key(shortcut), false);
assert.equal(terminals[0].key({...shortcut, repeat:true}), false);
assert.equal(terminals[0].key({...shortcut, altKey:false}), true);
assert.equal(messages.filter(m => m.action === 'toggleTools').length, 1);
assert.equal(initial.background, '#111111');
assert.equal(initial.cursor, '#eeeeee');
assert.equal(initial.red, '#cc0000');
assert.equal(initial.brightBlue, '#00ccee');
colors['--vscode-terminal-background'] = '#223344';
colors['--vscode-terminalCursor-foreground'] = '#ff9900';
add.onclick();
assert.equal(terminals[1].options.theme.background, '#223344');
colors['--vscode-terminal-background'] = '#aabbcc';
update();
assert.equal(terminals[0].options.theme.background, '#aabbcc');
assert.equal(terminals[1].options.theme.background, '#aabbcc');
assert.equal(terminals[0].options.theme.cursor, '#ff9900');
