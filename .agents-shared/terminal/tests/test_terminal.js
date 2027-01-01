/** 실제 Bash의 입력, 한글 출력과 두 CLI의 버전 출력을 검사한다. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const pty = require(path.join(process.argv[2], 'node-pty'));

// 모델에 메시지를 보내지 않고 두 CLI의 실행 경로를 검사한다.
async function check() {
  const root = path.resolve(__dirname, '../../..');
  const windows = process.platform === 'win32';
  const child = pty.spawn(windows ? path.join(process.env.ProgramFiles, 'Git/bin/bash.exe') : 'bash',
    ['--rcfile', root + '/.agents-shared/terminal/start_shell.sh', '-i'], {
      cwd:root, cols:100, rows:24,
      env:{...process.env, ...(windows ? {MSYSTEM:'MINGW64', CHERE_INVOKING:'1'} : {}), TERM:'xterm-256color',
        NESTLAB_START:'bash'}
    });
  let output = '';
  const prompts = [];
  const commands = ['false', 'cd /', "printf '한글:%s\\n' 123; claude --version; codex --version; printf 'END:%s\\n' $?; exit"];
  let start = 0;
  child.onData(chunk => {
    output += chunk;
    if (output.slice(start).includes('› ') && commands.length) {
      prompts.push(output.slice(start));
      start = output.length;
      if (prompts.length === 3) child.resize(112, 28);
      child.write(commands.shift() + '\r');
    }
  });
  const exited = new Promise(resolve => child.onExit(resolve));
  const timer = setTimeout(() => child.kill(), 15000);
  await exited;
  clearTimeout(timer);
  assert.equal(prompts.length, 3);
  assert.ok(prompts[0].includes(root));
  const git = (...args) => execFileSync('git', args, {cwd:root, encoding:'utf8'}).trim();
  const branch = git('branch', '--show-current') || git('rev-parse', '--short', 'HEAD');
  assert.equal(prompts[0].match(/ \x1b\[36m([^\x1b]+)\x1b\[0?m/)?.[1], branch);
  assert.doesNotMatch(prompts[0], /exit:/);
  assert.match(prompts[1], /exit:1/);
  assert.doesNotMatch(prompts[2], /\x1b\[36m|exit:/);
  assert.match(output, /한글:123/);
  assert.match(output, /Claude Code/);
  assert.match(output, /codex-cli/);
  assert.match(output, /END:0/);
}
check().then(() => { console.log('PASS'); process.exit(0); }, error => {
  console.error(error.message.slice(0, 180));
  process.exit(1);
});
