// Builds the Pi Roam plugin in this folder: its worker, bundled from
// `pi/roam.ts`, and its manifest, at the package's version.
//
// The bundle takes Durable and pi-ai from Pi Roam, whose worker API exports both
// whole. Pi Roam refuses a plugin that imports either package, since the
// plugin's own copy would sit beside the one its harness runs on.

import { readFileSync, writeFileSync } from 'node:fs'
import { build } from 'esbuild'

const HOST = '@earendil-works/pi-roam/v1/worker'

await build({
  entryPoints: ['pi/roam.ts'],
  outfile: 'roam/worker.js',
  bundle: true,
  format: 'esm',
  packages: 'external',
  alias: { '@earendil-works/pi-ai': HOST, '@earendil-works/pi-durable': HOST },
})

const { version } = JSON.parse(readFileSync('package.json', 'utf8'))
const manifest = {
  $schema: 'https://pi.dev/schemas/pi-roam-plugin.schema.json',
  name: 'max-sixty.sparkjoy',
  version,
  title: 'sparkjoy',
  description: 'Lets the model decide when to compact.',
  icon: 'compress',
}
writeFileSync('roam/plugin.json', `${JSON.stringify(manifest, null, 2)}\n`)
