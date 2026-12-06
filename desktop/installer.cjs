const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');

const INSTALLER_NAME = /^MPP-Desktop-[0-9A-Za-z._+-]+(?:-Setup\.exe|\.dmg)$/;
const SHA256_HEX = /^[0-9a-f]{64}$/i;

function parseChecksums(content) {
  const checksums = new Map();
  for (const line of String(content || '').split(/\r?\n/)) {
    if (!line.trim()) continue;
    const match = line.match(/^([0-9a-fA-F]{64}) [ *](.+)$/);
    if (!match) throw new Error('SHA256SUMS.txt 格式无效');
    const name = match[2];
    if (checksums.has(name)) throw new Error('SHA256SUMS.txt 包含重复文件名');
    checksums.set(name, match[1].toLowerCase());
  }
  return checksums;
}

function fileSha256(filePath) {
  const hash = crypto.createHash('sha256');
  const fd = fs.openSync(filePath, 'r');
  try {
    const buffer = Buffer.allocUnsafe(1024 * 1024);
    while (true) {
      const bytesRead = fs.readSync(fd, buffer, 0, buffer.length, null);
      if (bytesRead <= 0) break;
      hash.update(buffer.subarray(0, bytesRead));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest('hex');
}

function validateInstallerRequest({ filePath, sha256, platform = process.platform }) {
  if (typeof filePath !== 'string' || !filePath.trim() || !path.isAbsolute(filePath)) {
    throw new Error('更新包路径必须是绝对路径');
  }
  if (typeof sha256 !== 'string' || !SHA256_HEX.test(sha256)) {
    throw new Error('更新包 SHA-256 校验值无效');
  }
  const resolved = path.resolve(filePath);
  const name = path.basename(resolved);
  if (!INSTALLER_NAME.test(name)) {
    throw new Error('不支持安装该文件类型，仅允许官方 MPP-Desktop 安装包');
  }
  if (platform === 'win32' && !name.endsWith('-Setup.exe')) {
    throw new Error('Windows 仅支持安装 -Setup.exe 安装包');
  }
  if (platform === 'darwin' && !name.endsWith('.dmg')) {
    throw new Error('macOS 仅支持打开 .dmg 安装镜像');
  }
  let stat;
  try {
    stat = fs.lstatSync(resolved);
  } catch {
    throw new Error('找不到已下载的更新安装包');
  }
  if (stat.isSymbolicLink() || !stat.isFile()) {
    throw new Error('更新包必须是普通文件，不能是符号链接或目录');
  }

  const checksumsPath = path.join(path.dirname(resolved), 'SHA256SUMS.txt');
  let checksumsText;
  try {
    const sumStat = fs.lstatSync(checksumsPath);
    if (sumStat.isSymbolicLink() || !sumStat.isFile()) {
      throw new Error('invalid checksums file');
    }
    checksumsText = fs.readFileSync(checksumsPath, 'utf8');
  } catch {
    throw new Error('缺少同目录的 SHA256SUMS.txt，无法复核更新包');
  }
  const expected = sha256.toLowerCase();
  const listed = parseChecksums(checksumsText).get(name);
  if (!listed || listed !== expected) {
    throw new Error('更新包与 SHA256SUMS.txt 校验记录不一致');
  }
  const actual = fileSha256(resolved);
  if (actual !== expected) {
    throw new Error('更新包文件 SHA-256 复核失败，已中止安装');
  }
  return { installerPath: resolved, sha256: expected, name };
}

function psSingleQuote(value) {
  return `'${String(value || '').replace(/'/g, "''")}'`;
}

function buildWindowsUpdateScript({ pid, installerPath, relaunchExe = '', projectDir = '', silent = true }) {
  const safePid = Number.isInteger(pid) && pid > 0 ? pid : 0;
  const installArgs = silent ? "@('/S')" : '@()';
  return [
    "$ErrorActionPreference = 'SilentlyContinue'",
    `$parentPid = ${safePid}`,
    '$deadline = (Get-Date).AddSeconds(30)',
    'while ($parentPid -gt 0 -and (Get-Date) -lt $deadline) {',
    '  if (-not (Get-Process -Id $parentPid -ErrorAction SilentlyContinue)) { break }',
    '  Start-Sleep -Milliseconds 250',
    '}',
    `$installer = ${psSingleQuote(installerPath)}`,
    `$installArgs = ${installArgs}`,
    '$proc = Start-Process -FilePath $installer -ArgumentList $installArgs -PassThru -Wait',
    'if ($null -eq $proc -or $proc.ExitCode -ne 0) { exit 1 }',
    `$relaunch = ${psSingleQuote(relaunchExe)}`,
    'if (-not $relaunch -or -not (Test-Path -LiteralPath $relaunch -PathType Leaf)) {',
    "  $reg = Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*', 'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*' -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like 'MPP Desktop*' -and $_.InstallLocation } | Select-Object -First 1",
    '  if ($reg) {',
    "    $candidate = Join-Path $reg.InstallLocation 'MPP Desktop.exe'",
    '    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $relaunch = $candidate }',
    '  }',
    '}',
    'if (-not $relaunch -or -not (Test-Path -LiteralPath $relaunch -PathType Leaf)) {',
    "  $fallback = Join-Path $env:LOCALAPPDATA 'Programs\\MPP Desktop\\MPP Desktop.exe'",
    '  if (Test-Path -LiteralPath $fallback -PathType Leaf) { $relaunch = $fallback }',
    '}',
    `$projectDir = ${psSingleQuote(projectDir)}`,
    'if ($relaunch -and (Test-Path -LiteralPath $relaunch -PathType Leaf)) {',
    '  if ($projectDir) {',
    '    Start-Process -FilePath $relaunch -ArgumentList @("--project=$projectDir")',
    '  } else {',
    '    Start-Process -FilePath $relaunch',
    '  }',
    '}',
  ].join('\n');
}

function launchVerifiedInstaller({
  installerPath,
  relaunchExe = '',
  projectDir = '',
  pid = process.pid,
  platform = process.platform,
  silent = true,
}) {
  if (platform === 'win32') {
    const script = buildWindowsUpdateScript({ pid, installerPath, relaunchExe, projectDir, silent });
    const encoded = Buffer.from(script, 'utf16le').toString('base64');
    const child = spawn(
      'powershell.exe',
      ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-EncodedCommand', encoded],
      { detached: true, stdio: 'ignore', windowsHide: true },
    );
    child.unref();
    return { launched: true, mode: silent ? 'nsis-silent' : 'nsis-interactive' };
  }
  if (platform === 'darwin') {
    const child = spawn('open', [installerPath], { detached: true, stdio: 'ignore' });
    child.unref();
    return { launched: true, mode: 'dmg-open' };
  }
  throw new Error(`当前平台 ${platform} 不支持直接拉起桌面安装包`);
}

module.exports = {
  buildWindowsUpdateScript,
  launchVerifiedInstaller,
  parseChecksums,
  validateInstallerRequest,
};
