/** 저장소 터미널 설정에서 전체 창 터미널에 적용할 다크 또는 라이트 팔레트를 고른다. */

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

// 설정 JSON 문자열과 편집기 테마 이름으로 화면 모드와 xterm 테마를 반환한다.
// 라이트는 모든 편집기 테마, 자동은 이름에 Light가 포함된 편집기 테마에서 라이트 팔레트를 적용한다.
function readPalette(source, editorTheme) {
  const colors = JSON.parse(source)['workbench.colorCustomizations'];
  const light = colors['[*]'] ?? (editorTheme.includes('Light') ? colors['[*Light*]'] : undefined);
  return {mode: light ? 'light' : 'dark', theme: toXtermTheme({...colors, ...light})};
}

module.exports = readPalette;
