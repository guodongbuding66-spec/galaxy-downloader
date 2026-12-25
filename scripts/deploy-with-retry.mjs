import { spawn } from 'node:child_process'
import { assertDeploy } from './worker-build-policy.mjs'

const retryableError = /\[code:\s*971\]/i
function integerOption(key, fallback, min, max) {
  const value = process.env[key] ?? String(fallback)
  const number = Number(value)
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(number) || number < min || number > max) {
    console.error(`${key} must be an integer between ${min} and ${max}.`)
    process.exit(2)
  }
  return number
}
const maxAttempts = integerOption('CF_DEPLOY_MAX_ATTEMPTS', 4, 1, 10)
const baseDelayMs = integerOption('CF_DEPLOY_RETRY_DELAY_MS', 60000, 0, 600000)
let deployArguments

try { deployArguments = assertDeploy(process.argv.slice(2)) }
catch (error) { console.error(error.message); process.exit(2) }

function runDeploy() {
  return new Promise((resolve) => {
    const child = spawn('pnpm', deployArguments, {
      env: process.env,
      stdio: ['inherit', 'pipe', 'pipe'],
    })
    let retryable = false
    let tail = ''

    for (const stream of [child.stdout, child.stderr]) {
      stream.on('data', (chunk) => {
        const recent = tail + chunk.toString()
        retryable ||= retryableError.test(recent)
        tail = recent.slice(-64)
        process.stdout.write(chunk)
      })
    }

    child.on('close', (code, signal) => resolve({ code, signal, retryable }))
    child.on('error', (error) => { console.error(error.message); resolve({ code: 1, signal: null, retryable: false }) })
  })
}

for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
  const result = await runDeploy()

  if (result.code === 0) {
    process.exit(0)
  }

  const canRetry = !result.signal && result.retryable && attempt < maxAttempts
  if (!canRetry) {
    process.exit(result.code ?? 1)
  }

  const delayMs = baseDelayMs * attempt
  console.error(
    `Cloudflare API rate limit (971); retrying deployment ${attempt + 1}/${maxAttempts} in ${Math.ceil(delayMs / 1000)} seconds.`
  )
  await new Promise((resolve) => setTimeout(resolve, delayMs))
}
