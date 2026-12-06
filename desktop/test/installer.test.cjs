const { test } = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {
  buildWindowsUpdateScript,
  validateInstallerRequest,
} = require('../installer.cjs');

function withTempDir(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mpp-installer-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test('validateInstallerRequest accepts a verified Windows Setup.exe matching SHA256SUMS.txt', () => {
  withTempDir((dir) => {
    const content = Buffer.from('fake-nsis-installer-binary');
    const sha256 = crypto.createHash('sha256').update(content).digest('hex');
    const exe = path.join(dir, 'MPP-Desktop-0.8.0-Setup.exe');
    fs.writeFileSync(exe, content);
    fs.writeFileSync(path.join(dir, 'SHA256SUMS.txt'), `${sha256}  MPP-Desktop-0.8.0-Setup.exe\n`, 'utf8');

    const verified = validateInstallerRequest({ filePath: exe, sha256, platform: 'win32' });
    assert.equal(verified.installerPath, path.resolve(exe));
    assert.equal(verified.sha256, sha256);
    assert.equal(verified.name, 'MPP-Desktop-0.8.0-Setup.exe');
  });
});

test('validateInstallerRequest rejects untrusted filenames, tampered files, or missing checksums', () => {
  withTempDir((dir) => {
    const content = Buffer.from('payload');
    const sha256 = crypto.createHash('sha256').update(content).digest('hex');
    const badName = path.join(dir, 'evil.exe');
    fs.writeFileSync(badName, content);
    fs.writeFileSync(path.join(dir, 'SHA256SUMS.txt'), `${sha256}  evil.exe\n`, 'utf8');
    assert.throws(() => validateInstallerRequest({ filePath: badName, sha256, platform: 'win32' }), /官方 MPP-Desktop/);

    const goodName = path.join(dir, 'MPP-Desktop-0.8.0-Setup.exe');
    fs.writeFileSync(goodName, content);
    assert.throws(() => validateInstallerRequest({ filePath: goodName, sha256, platform: 'win32' }), /不一致/);

    fs.writeFileSync(path.join(dir, 'SHA256SUMS.txt'), `${sha256}  MPP-Desktop-0.8.0-Setup.exe\n`, 'utf8');
    fs.writeFileSync(goodName, Buffer.from('tampered'));
    assert.throws(() => validateInstallerRequest({ filePath: goodName, sha256, platform: 'win32' }), /复核失败/);

    fs.unlinkSync(path.join(dir, 'SHA256SUMS.txt'));
    assert.throws(() => validateInstallerRequest({ filePath: goodName, sha256, platform: 'win32' }), /SHA256SUMS/);

    assert.throws(() => validateInstallerRequest({ filePath: 'relative/MPP-Desktop-0.8.0-Setup.exe', sha256, platform: 'win32' }), /绝对路径/);
  });
});

test('buildWindowsUpdateScript waits for parent pid, runs silent NSIS, and relaunches with escaped paths', () => {
  const script = buildWindowsUpdateScript({
    pid: 4321,
    installerPath: "C:\\Users\\o'neil\\tmp\\MPP-Desktop-0.8.0-Setup.exe",
    relaunchExe: 'C:\\Users\\demo\\AppData\\Local\\Programs\\MPP Desktop\\MPP Desktop.exe',
    projectDir: 'C:\\Work\\MediaProcessPipeline',
    silent: true,
  });
  assert.match(script, /\$parentPid = 4321/);
  assert.match(script, /\$installArgs = @\('\/S'\)/);
  assert.match(script, /o''neil/);
  assert.match(script, /--project=\$projectDir/);
});
