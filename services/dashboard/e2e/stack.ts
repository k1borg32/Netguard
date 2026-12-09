/**
 * Helpers for scenarios that change the running stack during a test: import flows, run Python in the API container.
 * Same approach as global-setup.ts: everything goes through `docker compose`, nothing is left on disk afterwards.
 */
import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdirSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'

const ROOT = path.resolve(import.meta.dirname, '../../..')

function compose(args: string[], input?: string): string {
  return execFileSync('docker', ['compose', ...args], { cwd: ROOT, input, encoding: 'utf-8' })
}

function envArgs(env: Record<string, string>): string[] {
  return Object.entries(env).flatMap(([key, value]) => ['-e', `${key}=${value}`])
}

/** Imports `count` ordinary flows from `source` that start now, and returns when the importer has accepted them. */
export function importFlows(source: string, count: number): void {
  const now = Date.now() / 1000
  const rows = ['ts_start,duration_ms,src_ip,dst_ip,src_port,dst_port,protocol,packets,bytes,tcp_flags,label']
  for (let i = 0; i < count; i++) {
    rows.push(`${(now - 5 + i * 0.05).toFixed(3)},20.0,${source},10.0.0.8,${50000 + i},443,TCP,6,900,SA,normal`)
  }
  const folder = `e2e-${randomBytes(4).toString('hex')}`
  mkdirSync(path.join(ROOT, 'data', 'tmp', folder), { recursive: true })
  try {
    writeFileSync(path.join(ROOT, 'data', 'tmp', folder, 'flows.csv'), rows.join('\n') + '\n')
    const env = envArgs({ FLOW_FILE: `/app/data/tmp/${folder}/flows.csv` })
    const out = compose(['--profile', 'import', 'run', '--rm', '-T', ...env, 'importer'])
    if (!out.includes(`accepted=${count} rejected=0`)) throw new Error(`import failed:\n${out}`)
  } finally {
    rmSync(path.join(ROOT, 'data', 'tmp', folder), { recursive: true, force: true })
  }
}

/** Runs a Python script inside the API container, with the API's database settings; values go in as env vars. */
export function runInApi(script: string, env: Record<string, string>): string {
  return compose(['exec', '-T', ...envArgs(env), 'api', 'python', '-'], script)
}
