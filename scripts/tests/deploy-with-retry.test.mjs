import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import test from 'node:test'
import {fileURLToPath} from 'node:url'

const wrapper = fileURLToPath(new URL('../deploy-with-retry.mjs', import.meta.url))
// The only executable visible to the wrapper is a local fake pnpm. This
// probes exit/retry contracts, never invokes vinext/Cloudflare or the network.
function run(t, env = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'galaxy-deploy-test-'))
  t.after(() => rmSync(dir, {recursive:true,force:true}))
  const log = join(dir,'calls')
  writeFileSync(join(dir,'pnpm'), `#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
case "$FAKE" in
 error) exit 7 ;;
 limited) echo '[code: 971]' >&2; exit 8 ;;
 recover) if [ ! -f "$CALLS.once" ]; then : > "$CALLS.once"; echo '[code: 971]' >&2; exit 8; fi ;;
esac
exit 0
`, {mode:0o700})
  const result = spawnSync(process.execPath,[wrapper,'--dry-run'], {
    env:{...process.env,PATH:dir,CALLS:log,CF_DEPLOY_MAX_ATTEMPTS:'3',CF_DEPLOY_RETRY_DELAY_MS:'0',...env},
    encoding:'utf8',timeout:10000,
  })
  return {status:result.status,stderr:result.stderr,calls:existsSync(log)?readFileSync(log,'utf8').trim().split('\n'):[]}
}
for (const bad of ['0','-1','NaN','2extra','Infinity','999']) {
  test('invalid attempt limit fails before deploy: '+bad,t=>{
    const r=run(t,{CF_DEPLOY_MAX_ATTEMPTS:bad})
    assert.equal(r.status,2); assert.equal(r.calls.length,0); assert.match(r.stderr,/CF_DEPLOY_MAX_ATTEMPTS/)
  })
}
test('invalid delay is not a silent immediate retry',t=>assert.equal(run(t,{CF_DEPLOY_RETRY_DELAY_MS:'fast'}).status,2))
test('successful command actually runs and preserves flags',t=>{
  assert.deepEqual(run(t),{status:0,stderr:'',calls:['exec vinext deploy --dry-run']})
})
test('non-retryable exit preserved',t=>{
  const r=run(t,{FAKE:'error'}); assert.equal(r.status,7); assert.equal(r.calls.length,1)
})
test('rate limit may recover but stops after the budget',t=>{
  const fixed=run(t,{FAKE:'recover'}); assert.equal(fixed.status,0); assert.equal(fixed.calls.length,2)
  const limited=run(t,{FAKE:'limited'}); assert.equal(limited.status,8); assert.equal(limited.calls.length,3)
})

import { mkdirSync, copyFileSync, symlinkSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { assertDeploy, assertWorkerBuild } from '../worker-build-policy.mjs'

const sha='1'.repeat(40), tree='2'.repeat(40)
const baseSource={branch:'HEAD',commit:sha,tree,clean:true}
const built={commit:sha,tree,trackedChanges:false}
const cf = {WORKERS_CI:'1',WORKERS_CI_BRANCH:'main',WORKERS_CI_COMMIT_SHA:sha}
const gh = {GITHUB_ACTIONS:'true',GITHUB_REF:'refs/heads/main',GITHUB_SHA:sha,GITHUB_EVENT_NAME:'push'}
const verdict=(args,env,source=baseSource,artifact=built)=>assertDeploy(args,env,()=>source,()=>artifact,()=>sha)
for (const [label,env] of Object.entries({
  'feature':{...cf,WORKERS_CI_BRANCH:'features/new'},'missing Workers ref':{...cf,WORKERS_CI_BRANCH:''},
  'missing Workers SHA':{...cf,WORKERS_CI_COMMIT_SHA:''},'different SHA':{...cf,WORKERS_CI_COMMIT_SHA:tree},
  'marker absent':{WORKERS_CI_BRANCH:'main',WORKERS_CI_COMMIT_SHA:sha},
  'wrong marker':{...cf,WORKERS_CI:'0'},'unknown CI':{CI:'true'},
  'untrusted PR':{...gh,GITHUB_EVENT_NAME:'pull_request_target'},'tag':{...gh,GITHUB_REF:'refs/tags/main'},
  'GitHub SHA mismatch':{...gh,GITHUB_SHA:tree},'providers disagree':{...cf,...gh,GITHUB_REF:'refs/heads/other'},
  'detached local':{},
})) test('real deployment blocked: '+label,()=>assert.throws(()=>verdict([],env),/blocked/))
for(const env of [cf,gh,{...cf,...gh}])
  test('verified production dispatch '+Object.keys(env).join(','),()=>assert.deepEqual(verdict(['--skip-build'],env),['exec','vinext','deploy','--skip-build']))
test('mismatched/dirty/missing prebuilt marker or detached non-verified checkout fails',()=>{
  for (const bad of [null,{...built,tree:sha},{...built,commit:tree},{...built,trackedChanges:true}])
    assert.throws(()=>verdict(['--skip-build'],cf,baseSource,bad),/blocked/)
  assert.throws(()=>verdict([],cf,{...baseSource,branch:'pretend-main'}),/disagree/)
  assert.throws(()=>verdict([],cf,{...baseSource,clean:false}),/clean/)
  assert.deepEqual(verdict([],{},{...baseSource,branch:'main'}),['exec','vinext','deploy'])
})
test('real isolated preview uses Wrangler Preview only with verified source and matched output',()=>{
  const env={...cf,WORKERS_CI_BRANCH:'design/workbench'}
  assert.doesNotThrow(()=>assertWorkerBuild(env,()=>baseSource))
  const cmd=verdict(['--preview','--skip-build'],env)
  assert.deepEqual(cmd,['exec','wrangler','preview','--config','dist/server/wrangler.json','--name','design/workbench'])
  assert.ok(!cmd.includes('deploy'))
  assert.throws(()=>verdict(['--preview'],env,baseSource,{...built,commit:tree}),/blocked/)
  for (const args of [['--preview','--env','production'],['--dry-run','--config','another'],['--preview','--preview']])
    assert.throws(()=>verdict(args,env),/arguments/)
})
test('reserved native QA branches stop before web build or deploy; loose env keys do not identify a Workers build',()=>{
  for(const ref of ['qa/native-r8','qa/native/test','qa/desktop','qa/desktop-new']){
    const env={...cf,WORKERS_CI_BRANCH:ref}
    assert.throws(()=>assertWorkerBuild(env,()=>baseSource),/desktop QA/)
    for (const args of [[],['--preview'],['--skip-build']]) assert.throws(()=>verdict(args,env),/desktop QA/)
  }
  for (const env of [{},{CI:'true'},{WORKERS_CI:'0'},{WORKERS_CI_BRANCH:'qa/native-r8'},gh])
    assert.doesNotThrow(()=>assertWorkerBuild(env,()=>{throw Error('must not inspect git here')}))
  assert.throws(()=>assertWorkerBuild({...cf,WORKERS_CI_COMMIT_SHA:tree},()=>baseSource),/unverified/)
})
test('isolated git checkout: dirty, untracked and foreign branches never spawn deploy; main and preview exact commands',t=>{
  const temp=mkdtempSync(join(tmpdir(),'galaxy-worker-guard-')); t.after(()=>rmSync(temp,{recursive:true,force:true}))
  const repo=join(temp,'fixture'),bin=join(temp,'bin'),log=join(temp,'calls')
  for (const p of [repo,bin,join(repo,'scripts'),join(repo,'public'),join(repo,'dist'),join(repo,'dist/client')]) mkdirSync(p)
  const git=(...args)=>execFileSync('git',['-C',repo,...args],{encoding:'utf8'}).trim()
  const hostGit=execFileSync('which',['git'],{encoding:'utf8'}).trim()
  symlinkSync(hostGit,join(bin,'git'))
  writeFileSync(join(bin,'pnpm'),'#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\nexit 0\n',{mode:0o700})
  for(const f of ['worker-build-policy.mjs','deploy-with-retry.mjs','write-build-info.mjs'])
    copyFileSync(fileURLToPath(new URL('../'+f,import.meta.url)),join(repo,'scripts',f))
  writeFileSync(join(repo,'package.json'),'{"version":"0.1.0"}')
  writeFileSync(join(repo,'.gitignore'),'/dist/\n/public/build-info.json\n')
  git('init','-q','-b','main');git('add','.');git('-c','user.name=QA','-c','user.email=qa@example.invalid','commit','-qm','fixture')
  const remote=join(temp,'fixture.git')
  execFileSync('git',['init','-q','--bare',remote])
  git('push','-q',remote,'HEAD:refs/heads/main')
  git('config','url.'+remote+'.insteadOf','https://github.com/guodongbuding66-spec/galaxy-downloader.git')
  const commit=git('rev-parse','HEAD'), tSha=git('rev-parse','HEAD^{tree}')
  const invoke=(script,args=[],extra={})=>spawnSync(process.execPath,[join(repo,'scripts',script),...args],{
    cwd:repo,env:{PATH:bin,CALLS:log,...extra},encoding:'utf8',timeout:4000})
  const run=(args,env)=>invoke('deploy-with-retry.mjs',args,env)
  assert.equal(run([]).status,0)
  const count=()=>readFileSync(log,'utf8').trim().split('\n').length
  assert.equal(count(),1)
  git('-c','user.name=QA','-c','user.email=qa@example.invalid','commit','--allow-empty','-qm','not published to main')
  assert.equal(run([]).status,2);assert.equal(count(),1)
  git('checkout','-q','-B','main',commit)
  writeFileSync(join(repo,'public','not-in-git.txt'),'not in claimed tree')
  assert.equal(run([]).status,2);assert.equal(count(),1)
  rmSync(join(repo,'public','not-in-git.txt'))
  writeFileSync(join(repo,'package.json'),'{"version":"uncommitted"}')
  assert.equal(run([]).status,2);git('restore','package.json')
  git('checkout','-qb','qa/native-r8')
  const actual={WORKERS_CI:'1',WORKERS_CI_BRANCH:'qa/native-r8',WORKERS_CI_COMMIT_SHA:commit}
  assert.equal(invoke('write-build-info.mjs',[],actual).status,2)
  assert.equal(existsSync(join(repo,'public','build-info.json')),false)
  assert.equal(run(['--preview'],actual).status,2);assert.equal(count(),1)
  git('checkout','-qb','test-preview');actual.WORKERS_CI_BRANCH='test-preview'
  assert.equal(invoke('write-build-info.mjs',[],actual).status,0)
  assert.equal(run(['--skip-build'],actual).status,2)
  writeFileSync(join(repo,'dist/client/build-info.json'),JSON.stringify({commit,tree:tSha,trackedChanges:false}))
  assert.equal(run(['--preview','--skip-build'],actual).status,0)
  assert.deepEqual(readFileSync(log,'utf8').trim().split('\n'),['exec vinext deploy','exec wrangler preview --config dist/server/wrangler.json --name test-preview'])
  git('checkout','-q','--detach',commit);actual.WORKERS_CI_BRANCH='main'
  assert.equal(run(['--skip-build'],actual).status,0)
  assert.equal(count(),3)
})
