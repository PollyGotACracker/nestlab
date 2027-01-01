/** Bash 세션을 전용 터미널 패널에 표시한다. */
const vscode = require('vscode');
const path = require('node:path');
const fs = require('node:fs');
const crypto = require('node:crypto');
const os = require('node:os');

// 편집기 내장 모듈로 터미널 패널을 열고 패널마다 세션을 관리한다.
function openTerminal() {
  const unpacked = path.join(vscode.env.appRoot, 'node_modules');
  const modules = fs.existsSync(path.join(unpacked, 'node-pty')) ? unpacked : unpacked + '.asar';
  const pty = require(path.join(modules, 'node-pty'));
  const renderer = path.join(modules, '@xterm', 'xterm');
  const panel = vscode.window.createWebviewPanel('nestlab', 'Nestlab Terminal', vscode.ViewColumn.One, {
    enableScripts: true, retainContextWhenHidden: true,
    localResourceRoots: [renderer, __dirname].map(dir => vscode.Uri.file(dir))
  });
  const view = panel.webview;
  const sessions = new Map();
  const viewDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nestlab-view-'));
  const cwd = path.resolve(__dirname, '../..');
  const windows = process.platform === 'win32';
  const bash = windows ? path.join(process.env.ProgramFiles, 'Git', 'bin', 'bash.exe') : 'bash';

  view.onDidReceiveMessage(({id, action, data, cols, rows, app}) => {
    if (!Number.isSafeInteger(id)) return;
    const term = sessions.get(id);
    const flag = path.join(viewDir, String(id));
    if (term && action === 'toggleTools') {
      if (fs.existsSync(flag)) fs.unlinkSync(flag);
      else fs.writeFileSync(flag, '', {flag:'wx'});
      return;
    }
    if (action === 'copy' && typeof data === 'string') vscode.env.clipboard.writeText(data);
    if (term && action === 'input' && typeof data === 'string') term.write(data);
    if (term && action === 'close') term.kill();
    if (![cols, rows].every(n => Number.isInteger(n) && n > 0 && n <= 1000)) return;
    if (term && action === 'resize') term.resize(cols, rows);
    if (term || action !== 'open' || !['bash', 'claude', 'codex'].includes(app)) return;
    try {
      const child = pty.spawn(bash, ['--rcfile', '.agents-shared/terminal/start_shell.sh', '-i'], {
        cwd, cols, rows,
        env: {...process.env, TERM: 'xterm-256color', COLORTERM: 'truecolor', NESTLAB_TOOL_VIEW: flag,
          ...(windows ? {MSYSTEM: 'MINGW64', CHERE_INVOKING: '1'} : {}), NESTLAB_START: app}
      });
      sessions.set(id, child);
      child.onData(data => view.postMessage({id, data}));
      child.onExit(() => {
        sessions.delete(id);
        fs.rmSync(flag, {force:true});
        view.postMessage({id, exited: true});
      });
    } catch (error) {
      view.postMessage({id, data: error.message, exited: true});
    }
  });
  panel.onDidDispose(() => {
    for (const child of sessions.values()) child.kill();
    fs.rmSync(viewDir, {recursive:true, force:true});
  });
  const nonce = crypto.randomBytes(16).toString('hex');
  view.html = fs.readFileSync(path.join(__dirname, 'terminal.html'), 'utf8')
    .replaceAll('@source', view.cspSource).replaceAll('@nonce', nonce)
    .replaceAll('@renderer', view.asWebviewUri(vscode.Uri.file(renderer)).toString())
    .replaceAll('@local', view.asWebviewUri(vscode.Uri.file(__dirname)).toString());
}

// 개발 창에서만 자동으로 시작한다.
exports.activate = context => {
  context.subscriptions.push(vscode.commands.registerCommand('nestlab.openTerminal', openTerminal));
  if (context.extensionMode === vscode.ExtensionMode.Development) openTerminal();
};
