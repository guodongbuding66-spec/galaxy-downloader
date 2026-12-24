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
