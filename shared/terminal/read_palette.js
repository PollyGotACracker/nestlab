/** 저장소 색상과 사용자 설정의 테마 선택으로 전체 창 터미널의 다크 또는 라이트 팔레트를 고른다. */
const {parseSettings} = require('./select_theme');

// VS Code 터미널 색상 키를 xterm 테마 키로 바꾼다. e.g. terminal.ansiBrightRed → brightRed
function toXtermTheme(colors) {
  const theme = {
    background: colors['terminal.background'], foreground: colors['terminal.foreground'],
    cursor: colors['terminalCursor.foreground'], selectionBackground: colors['terminal.selectionBackground']
  };
  for (const [key, value] of Object.entries(colors)) {
    const name = key.match(/^terminal\.ansi(\w+)$/)?.[1];
    if (name) theme[name[0].toLowerCase() + name.slice(1)] = value;
  }
  return theme;
}

// 저장소 설정, 편집기 테마 이름, 사용자 설정 문자열로 화면 모드와 xterm 테마를 반환한다.
// 라이트는 모든 편집기 테마, 자동은 이름에 Light가 포함된 편집기 테마에서 라이트 팔레트를 적용한다.
function readPalette(source, editorTheme, userSource = '{}') {
  const colors = parseSettings(source)['workbench.colorCustomizations'];
  const user = parseSettings(userSource)['workbench.colorCustomizations'] ?? {};
  const light = user['[*]'] ?? (editorTheme.includes('Light') ? user['[*Light*]'] : undefined);
  return {mode: light ? 'light' : 'dark', theme: toXtermTheme({...colors, ...light})};
}

module.exports = readPalette;
