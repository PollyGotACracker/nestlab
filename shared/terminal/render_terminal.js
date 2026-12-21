/** 탭별 터미널 출력과 입력을 해당 Git Bash 세션에 전달한다. */
const host = acquireVsCodeApi();
const get = id => document.getElementById(id);
const tabs = new Map();
let active, sequence = 0;
let palette = JSON.parse(document.body.dataset.palette);

// 화면 틀의 다크 또는 라이트 색상과 모든 탭의 터미널 색상을 팔레트로 바꾼다.
function applyPalette(next) {
  palette = next;
  document.body.dataset.theme = palette.mode;
  document.body.style.setProperty('--screen', palette.theme.background);
  for (const tab of tabs.values()) tab.term.options.theme = palette.theme;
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
  get('state').textContent = tab.exited ? '세션 종료' : 'Git Bash';
  tab.buttons[0].scrollIntoView({block:'nearest', inline:'nearest'});
  if (innerWidth <= 660) document.querySelector('aside').hidden = true;
  fit(tab.started ? 'resize' : 'open');
  tab.started = true;
  tab.term.focus();
}

// 새 탭에 독립된 셸을 할당한다.
function create(app) {
  const id = ++sequence;
  const label = {bash:'Git Bash',claude:'Claude Code',codex:'Codex'}[app] + ' · ' + id;
  const pane = get('screen').appendChild(document.createElement('div'));
  pane.className = 'pane';
  const term = new Terminal({theme:palette.theme, fontSize:15, fontFamily:'Consolas, "Malgun Gothic", monospace',
    cursorStyle:'bar', cursorBlink:true, lineHeight:1.2, minimumContrastRatio:4.5});
  term.open(pane);
  term.attachCustomKeyEventHandler(event => {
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
  if (data.palette) return applyPalette(data.palette);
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
applyPalette(palette);
new ResizeObserver(() => fit()).observe(get('screen'));
create('bash');
