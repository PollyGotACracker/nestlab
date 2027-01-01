/** 탭별 터미널 출력과 입력을 해당 Bash 세션에 전달한다. */
const host = acquireVsCodeApi();
const get = id => document.getElementById(id);
const tabs = new Map();
let active, sequence = 0;

// 편집기 테마의 CSS 변수를 xterm 색상으로 변환한다.
function terminalTheme() {
  const style = getComputedStyle(document.documentElement);
  const color = key => style.getPropertyValue('--vscode-' + key).trim() || undefined;
  const background = color('terminal-background') || color('editor-background');
  const foreground = color('terminal-foreground') || color('editor-foreground');
  const theme = {
    background, foreground,
    cursor: color('terminalCursor-foreground') || foreground,
    cursorAccent: color('terminalCursor-background') || background,
    selectionBackground: color('terminal-selectionBackground') || color('editor-selectionBackground'),
    selectionForeground: color('terminal-selectionForeground'),
    selectionInactiveBackground: color('terminal-inactiveSelectionBackground')
  };
  for (const name of ['Black', 'Red', 'Green', 'Yellow', 'Blue', 'Magenta', 'Cyan', 'White']) {
    theme[name.toLowerCase()] = color('terminal-ansi' + name);
    theme['bright' + name] = color('terminal-ansiBright' + name);
  }
  return theme;
}

// 실제 글꼴의 셀 크기에 맞춰 화면과 가상 터미널의 행과 열을 일치시킨다.
function fit(action = 'resize') {
  if (!active) return;
  const {pane, term, id, app} = active;
  const screen = pane.querySelector('.xterm-screen');
  if (!screen.offsetWidth || !screen.offsetHeight) return;
  const cols = Math.max(2, Math.floor((pane.clientWidth - 16) * term.cols / screen.offsetWidth));
  const rows = Math.max(1, Math.floor(pane.clientHeight * term.rows / screen.offsetHeight));
  term.resize(cols, rows);
  get('size').textContent = cols + ' × ' + rows;
  host.postMessage({action, id, app, cols, rows});
}

// 선택한 탭만 표시하고 키보드 입력을 활성화한다.
function select(tab) {
  get('close').textContent = '×';
  active = tab;
  for (const item of tabs.values()) {
    item.pane.hidden = item !== tab;
    for (const button of item.buttons) button.classList.toggle('selected', item === tab);
  }
  get('title').textContent = tab.label;
  get('state').textContent = tab.exited ? '세션 종료' : 'Bash';
  tab.buttons[0].scrollIntoView({block:'nearest', inline:'nearest'});
  if (innerWidth <= 660) document.querySelector('aside').hidden = true;
  fit(tab.started ? 'resize' : 'open');
  tab.started = true;
  tab.term.focus();
}

// 새 탭에 독립된 셸을 할당한다.
function create(app) {
  const id = ++sequence;
  const label = {bash:'Bash',claude:'Claude Code',codex:'Codex'}[app] + ' · ' + id;
  const pane = get('screen').appendChild(document.createElement('div'));
  pane.className = 'pane';
  const term = new Terminal({theme:terminalTheme(), fontSize:15, fontFamily:'Consolas, "Malgun Gothic", monospace',
    cursorStyle:'bar', cursorBlink:true, lineHeight:1.2, minimumContrastRatio:4.5});
  term.open(pane);
  term.attachCustomKeyEventHandler(event => {
    if (event.ctrlKey && event.altKey && !event.shiftKey && event.code === 'KeyU') {
      if (event.type === 'keydown' && !event.repeat) host.postMessage({action:'toggleTools', id});
      return false;
    }
    if (event.type === 'keydown' && event.ctrlKey && event.key === 'c' && term.hasSelection()) {
      host.postMessage({action:'copy', id, data:term.getSelection()});
      return false;
    }
    return true;
  });
  term.onData(data => host.postMessage({action:'input', id, data}));
  const buttons = [document.querySelector('nav'), get('list')].map(parent => {
    const button = parent.appendChild(document.createElement('button'));
    button.textContent = label;
    button.onclick = () => select(tabs.get(id));
    return button;
  });
  const tab = {id, label, app, pane, term, buttons};
  tabs.set(id, tab);
  select(tab);
}

window.addEventListener('message', ({data}) => {
  const tab = tabs.get(data.id);
  if (!tab) return;
  if (data.data) tab.term.write(data.data);
  if (data.exited) {
    tab.exited = true;
    if (active === tab) get('state').textContent = '세션 종료';
  }
});
for (const button of document.querySelectorAll('[data-app]')) button.onclick = () => create(button.dataset.app);
get('add').onclick = () => create('bash');
get('toggle').onclick = () => {
  const sidebar = document.querySelector('aside');
  sidebar.hidden = !sidebar.hidden;
};
for (const name of ['smaller','larger']) get(name).onclick = () => {
  const options = active.term.options;
  options.fontSize = Math.min(30, Math.max(10, options.fontSize + (name === 'larger' ? 1 : -1)));
  fit();
  active.term.focus();
};
get('close').onclick = () => {
  if (!active.exited && get('close').textContent !== '종료') {
    get('close').textContent = '종료';
    setTimeout(() => get('close').textContent = '×', 2500);
    return;
  }
  get('close').textContent = '×';
  host.postMessage({action:'close', id:active.id});
  active.term.dispose();
  active.pane.remove();
  active.buttons.forEach(button => button.remove());
  tabs.delete(active.id);
  if (tabs.size) select([...tabs.values()].pop());
  else create('bash');
};
new MutationObserver(() => {
  const theme = terminalTheme();
  for (const tab of tabs.values()) tab.term.options.theme = theme;
}).observe(document.documentElement, {attributes:true, attributeFilter:['style']});
new ResizeObserver(() => fit()).observe(get('screen'));
create('bash');
