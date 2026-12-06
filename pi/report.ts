// Shared Node/Bun runner for `model/report.py` used by Pi (`/sparkjoy report`)
// and programmatic Pi Durable hosts (`sparkjoy/report`). Kept separate from
// `pi/durable.ts` so the durable extension itself stays free of `node:*` imports.

import { spawn } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const REPORT_SCRIPT = fileURLToPath(
  new URL('../model/report.py', import.meta.url),
)

export const UV_INSTALL_URL = 'https://docs.astral.sh/uv/'

export type ReportHarness = 'pi' | 'durable'

export interface ReportOptions {
  harness: ReportHarness
  /** Session directory (Pi) or JSONL store directory (Pi Durable). */
  sourceDir?: string
  /** sparkjoy data directory holding logs and `figures.json`. */
  dataDir?: string
  /** ISO date or timestamp; bounds without offset are local time. */
  since?: string
  /** ISO date or timestamp. */
  until?: string
  /**
   * Save fitted figures: `true` writes the harness default (`figures.json`),
   * a string writes that path, `false`/omitted leaves saved figures untouched.
   */
  figures?: boolean | string
  /** Open the rendered HTML report in the default browser (default: `true`). */
  open?: boolean
  /**
   * Optional map of `'provider/model'` to `[contextWindow, compactsAt | null]` from
   * Pi's active model registry + compaction settings, so unlogged sessions use Pi's
   * exact windows and thresholds without a duplicate model table in Python.
   */
  modelWindows?: Record<string, [number, number | null]>
  /** Extra CLI flags forwarded to `model/report.py` (e.g. from `/sparkjoy report ...`). */
  extraArgs?: readonly string[]
  /** Cancellation signal for the subprocess. */
  signal?: AbortSignal
}

export interface ReportResult {
  summary: string
  htmlPath: string
}

/** Reads a saved `figures.json` file, returning `undefined` when missing or unreadable. */
export function readFiguresFile(path: string): Record<string, unknown> | undefined {
  try {
    const parsed = JSON.parse(readFileSync(path, 'utf8'))
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : undefined
  } catch {
    return undefined
  }
}

/** Builds the `uv` argument list for running `model/report.py`. */
export function reportArgs(
  options: ReportOptions,
  modelWindowsPath?: string,
): string[] {
  const args = [
    'run',
    '--script',
    '--locked',
    REPORT_SCRIPT,
    '--harness',
    options.harness,
  ]
  if (options.sourceDir) args.push('--projects', options.sourceDir)
  if (options.dataDir) args.push('--data', options.dataDir)
  if (options.since) args.push('--since', options.since)
  if (options.until) args.push('--until', options.until)
  if (options.figures === true) {
    args.push('--figures')
  } else if (typeof options.figures === 'string') {
    args.push('--figures', options.figures)
  }
  if (options.open === false) args.push('--no-open')
  if (modelWindowsPath) args.push('--model-windows', modelWindowsPath)
  if (options.extraArgs?.length) args.push(...options.extraArgs)
  return args
}

/** Splits `model/report.py` stdout into its human summary and trailing HTML file path. */
export function parseReportOutput(stdout: string): ReportResult {
  const lines = stdout
    .split(/\r?\n/)
    .map(line => line.trimEnd())
    .filter(line => line.length > 0)
  const htmlPath = lines.at(-1) ?? ''
  const summary = lines.slice(0, -1).join('\n')
  return { summary, htmlPath }
}

/** Runs `model/report.py` via `uv` and resolves with the printed summary and HTML path. */
export async function generateReport(options: ReportOptions): Promise<ReportResult> {
  let tmpDir: string | undefined
  let modelWindowsPath: string | undefined
  if (options.modelWindows && Object.keys(options.modelWindows).length > 0) {
    tmpDir = mkdtempSync(join(tmpdir(), 'sparkjoy-report-'))
    modelWindowsPath = join(tmpDir, 'model-windows.json')
    writeFileSync(modelWindowsPath, JSON.stringify(options.modelWindows))
  }
  const args = reportArgs(options, modelWindowsPath)
  try {
    return await new Promise<ReportResult>((resolve, reject) => {
      const child = spawn('uv', args, {
        stdio: ['ignore', 'pipe', 'pipe'],
        signal: options.signal,
      })
      let stdout = ''
      let stderr = ''
      child.stdout.setEncoding('utf8')
      child.stderr.setEncoding('utf8')
      child.stdout.on('data', chunk => {
        stdout += chunk
      })
      child.stderr.on('data', chunk => {
        stderr += chunk
      })
      child.on('error', err => {
        const code = (err as NodeJS.ErrnoException).code
        if (code === 'ENOENT') {
          reject(new Error(`sparkjoy report needs uv (${UV_INSTALL_URL}).`))
          return
        }
        reject(err)
      })
      child.on('close', code => {
        if (code === 0) {
          resolve(parseReportOutput(stdout))
          return
        }
        const detail = stderr.trim() || stdout.trim() || `exit code ${code}`
        reject(new Error(`sparkjoy report failed: ${detail}`))
      })
    })
  } finally {
    if (tmpDir) rmSync(tmpDir, { recursive: true, force: true })
  }
}
