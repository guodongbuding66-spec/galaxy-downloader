import { execFileSync } from 'node:child_process';
import { assertWorkerBuild } from './worker-build-policy.mjs';

try { assertWorkerBuild() }
catch (error) { console.error(error.message); process.exit(2) }
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const git = (...args) => {
  try {
    return execFileSync('git', args, { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch {
    return null;
  }
};
const commit = git('rev-parse', '--verify', 'HEAD');
const tree = git('rev-parse', '--verify', 'HEAD^{tree}');
const status = git('status', '--porcelain', '--untracked-files=no');
const version = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8')).version;
const info = {
  version,
  commit,
  tree,
  trackedChanges: status === null ? null : status.length > 0,
};
writeFileSync(new URL('../public/build-info.json', import.meta.url), JSON.stringify(info, null, 2) + '\n');
console.log('Galaxy build info:', JSON.stringify(info));
