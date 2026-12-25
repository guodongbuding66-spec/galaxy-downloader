import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))
const branch = 'main'
const oid = /^[a-f0-9]{40}$/
const workersKeys = ['WORKERS_CI', 'WORKERS_CI_BUILD_UUID', 'WORKERS_CI_COMMIT_SHA', 'WORKERS_CI_BRANCH']
const githubKeys = ['GITHUB_ACTIONS', 'GITHUB_REF', 'GITHUB_SHA', 'GITHUB_EVENT_NAME']
const owns = (env, keys) => keys.some(key => Object.hasOwn(env, key))
const fail = reason => { throw new Error('Galaxy deployment blocked: ' + reason) }

export function snapshot() {
  const git = (...args) => execFileSync('git', args, {cwd:root, encoding:'utf8', stdio:['ignore','pipe','ignore']}).trim()
  const localBranch = git('rev-parse','--abbrev-ref','HEAD')
  return { branch:localBranch, commit:git('rev-parse','--verify','HEAD'), tree:git('rev-parse','--verify','HEAD^{tree}'),
           clean:git('status','--porcelain','--untracked-files=normal') === '' }
}

// Do not trust a stale local origin/main tracking ref for manual promotion.
function canonicalTip() {
  const remote='https://github.com/guodongbuding66-spec/galaxy-downloader.git'
  const line = execFileSync('git',['ls-remote','--exit-code',remote,'refs/heads/main'],{
    cwd:root,encoding:'utf8',stdio:['ignore','pipe','ignore'],timeout:12000,
    env:{...process.env,GIT_TERMINAL_PROMPT:'0'},
  }).trim()
  const [tip,ref] = line.split('\t')
  if (!oid.test(tip || '') || ref !== 'refs/heads/main') fail('cannot verify current published source branch')
  return tip
}

function identity(source) {
  if (!source.clean || !oid.test(source.commit || '') || !oid.test(source.tree || ''))
    fail('expected a clean, identifiable Git checkout')
}
function hostedBranch(env, source) {
  const workers = owns(env, workersKeys), github = owns(env, githubKeys)
  let ref
  if (workers) {
    if (env.WORKERS_CI !== '1' || typeof env.WORKERS_CI_BRANCH !== 'string' || !env.WORKERS_CI_BRANCH ||
        env.WORKERS_CI_COMMIT_SHA !== source.commit) fail('unverified Workers Builds branch or commit')
    ref = env.WORKERS_CI_BRANCH
  }
  if (github) {
    if (env.GITHUB_ACTIONS !== 'true' || !env.GITHUB_REF?.startsWith('refs/heads/') ||
        !['push','workflow_dispatch'].includes(env.GITHUB_EVENT_NAME) || env.GITHUB_SHA !== source.commit)
      fail('unverified GitHub branch, event or commit')
    const gh = env.GITHUB_REF.slice('refs/heads/'.length)
    if (ref && ref !== gh) fail('hosted branch claims disagree')
    ref = gh
  }
  if (!ref && env.CI && !['false','0'].includes(env.CI)) fail('unidentified hosted CI')
  if (ref && source.branch !== 'HEAD' && source.branch !== ref) fail('host branch and local checkout disagree')
  const result = ref || source.branch
  if (!result || result === 'HEAD' || result.startsWith('refs/') || /[\x00-\x20\x7f]/.test(result))
    fail('no unambiguous source branch')
  return result
}
const isolated = name => /^qa\/(native|desktop)(?:[-/]|$)/.test(name)

// These reserved desktop branches must never reach any Worker build/deploy;
// ordinary verified branches may still build a genuine isolated Preview.
export function assertWorkerBuild(env = process.env, get = snapshot) {
  if (env.WORKERS_CI !== '1') return
  const source = get()
  identity(source)
  if (isolated(hostedBranch(env, source))) fail('desktop QA does not build or deploy any Worker')
}

export function assertDeploy(args, env = process.env, get = snapshot,
  readBuilt = () => JSON.parse(readFileSync(join(root,'dist/client/build-info.json'),'utf8')),
  getCanonicalTip = canonicalTip) {
  const flags = new Set(args)
  if (args.some(flag => !['--dry-run','--preview','--skip-build'].includes(flag)) || flags.size !== args.length)
    fail('unexpected deployment arguments')
  if (flags.has('--dry-run')) return ['exec','vinext','deploy',...args]
  const source = get()
  identity(source)
  const ref = hostedBranch(env, source)
  if (isolated(ref)) fail('desktop QA does not build or deploy any Worker')
  if (!flags.has('--preview') && ref !== branch) fail('only main can deploy to the live Worker')
  if (!flags.has('--preview') && !owns(env,workersKeys) && !owns(env,githubKeys) && getCanonicalTip() !== source.commit)
    fail('manual release must match the current canonical main commit')
  if (flags.has('--skip-build') || flags.has('--preview')) {
    const prev = readBuilt()
    if (!prev || prev.commit !== source.commit || prev.tree !== source.tree || prev.trackedChanges !== false)
      fail('prebuilt output does not match the clean checkout commit and tree')
  }
  // vinext --preview expands to wrangler deploy --env preview. Use the
  // dedicated non-promoting API instead, with no deploy fallback on failure.
  return flags.has('--preview') ? ['exec','wrangler','preview','--config','dist/server/wrangler.json','--name',ref] :
    ['exec','vinext','deploy',...args]
}
