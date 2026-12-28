// Builds what the plugin's folder doesn't keep in git: its manifest, at the
// package's version, and `dist`, the built Pi Durable extension.
//
// The extension is copied with Durable and pi-ai taken from Pi Roam. Pi Roam
// bundles a plugin from its own folder alone and refuses an import of either
// package, since a plugin's own copy would sit beside the one its harness runs
// on; its worker API exports both whole.

import { cpSync, readFileSync, writeFileSync } from 'node:fs'

const HOST = '@earendil-works/pi-roam/v1/worker'

for (const file of ['hooks/decision', 'pi/shared', 'pi/durable']) {
  cpSync(`dist/${file}.d.ts`, `roam/dist/${file}.d.ts`)
  const code = readFileSync(`dist/${file}.js`, 'utf8')
  writeFileSync(
    `roam/dist/${file}.js`,
    code.replaceAll(/'@earendil-works\/(pi-ai|pi-durable)'/g, `'${HOST}'`),
  )
}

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
