/** Git Bash 세션을 전용 터미널 패널에 표시한다. */
const vscode = require('vscode');
const path = require('node:path');
const fs = require('node:fs');
const crypto = require('node:crypto');
const readPalette = require('./read_palette');
const {userSettingsFiles} = require('./select_theme');

const settingsFile = path.resolve(__dirname, '../../.vscode/settings.json');

// 저장소 색상, 사용자의 테마 선택과 이 창의 편집기 테마 이름으로 현재 팔레트를 읽는다.
// 이 창은 별도 프로필을 쓰므로 기본 프로필의 사용자 설정 파일을 직접 읽는다.
function currentPalette() {
  const editorTheme = vscode.workspace.getConfiguration('workbench').get('colorTheme', '');
  const userFile = userSettingsFiles().find(file => fs.existsSync(file));
  const userSource = userFile ? fs.readFileSync(userFile, 'utf8') : '{}';
  return readPalette(fs.readFileSync(settingsFile, 'utf8'), editorTheme, userSource);
}

// 편집기 내장 모듈로 터미널 패널을 열고 패널마다 세션을 관리한다.
function openTerminal() {
  const modules = path.join(vscode.env.appRoot, 'node_modules');
  const pty = require(path.join(modules, 'node-pty'));
  const renderer = path.join(modules, '@xterm', 'xterm');
  const panel = vscode.window.createWebviewPanel('nestlab', 'Nestlab Terminal', vscode.ViewColumn.One, {
    enableScripts: true, retainContextWhenHidden: true,
    localResourceRoots: [renderer, __dirname].map(dir => vscode.Uri.file(dir))
  });
  const view = panel.webview;
  const sessions = new Map();
  const cwd = path.resolve(__dirname, '../..');
  const bash = path.join(process.env.ProgramFiles, 'Git', 'bin', 'bash.exe');

  view.onDidReceiveMessage(({id, action, data, cols, rows, app}) => {
    if (!Number.isSafeInteger(id)) return;
    const term = sessions.get(id);
    if (action === 'copy' && typeof data === 'string') vscode.env.clipboard.writeText(data);
    if (term && action === 'input' && typeof data === 'string') term.write(data);
    if (term && action === 'close') term.kill();
    if (![cols, rows].every(n => Number.isInteger(n) && n > 0 && n <= 1000)) return;
    if (term && action === 'resize') term.resize(cols, rows);
    if (term || action !== 'open' || !['bash', 'claude', 'codex'].includes(app)) return;
    try {
      const child = pty.spawn(bash, ['--rcfile', '.agents-shared/terminal/start_shell.sh', '-i'], {
        cwd, cols, rows,
        env: {...process.env, TERM: 'xterm-256color', COLORTERM: 'truecolor',
          MSYSTEM: 'MINGW64', CHERE_INVOKING: '1', NESTLAB_START: app}
      });
      sessions.set(id, child);
      child.onData(data => view.postMessage({id, data}));
      child.onExit(() => {
        sessions.delete(id);
        view.postMessage({id, exited: true});
      });
    } catch (error) {
      view.postMessage({id, data: error.message, exited: true});
    }
  });
  // 테마 종류나 편집기 테마가 바뀌면 화면과 모든 탭에 새 팔레트를 보낸다.
  const sendPalette = () => view.postMessage({palette: currentPalette()});
  const watched = [settingsFile, ...userSettingsFiles()];
  for (const file of watched) fs.watchFile(file, {interval: 1000}, sendPalette);
  const themeWatcher = vscode.workspace.onDidChangeConfiguration(event => {
    if (event.affectsConfiguration('workbench.colorTheme')) sendPalette();
  });
  panel.onDidDispose(() => {
    for (const file of watched) fs.unwatchFile(file, sendPalette);
    themeWatcher.dispose();
    for (const child of sessions.values()) child.kill();
  });
  const nonce = crypto.randomBytes(16).toString('hex');
  view.html = fs.readFileSync(path.join(__dirname, 'terminal.html'), 'utf8')
    .replaceAll('@source', view.cspSource).replaceAll('@nonce', nonce)
    .replaceAll('@palette', JSON.stringify(currentPalette()))
    .replaceAll('@renderer', view.asWebviewUri(vscode.Uri.file(renderer)).toString())
    .replaceAll('@local', view.asWebviewUri(vscode.Uri.file(__dirname)).toString());
}

// 개발 창에서만 자동으로 시작한다.
exports.activate = context => {
  context.subscriptions.push(vscode.commands.registerCommand('nestlab.openTerminal', openTerminal));
  if (context.extensionMode === vscode.ExtensionMode.Development) openTerminal();
};
