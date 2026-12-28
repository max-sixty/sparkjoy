// sparkjoy as a Pi Roam plugin: the Pi Durable extension (`pi/durable.ts`)
// installed in every conversation of a session. Pi Roam runs its agents on
// Durable, so the checks, compactions and idle tasks are the extension's own.
// `roam/build.mjs` bundles this file into the plugin.
//
// It takes no settings yet: it is on wherever the plugin is, and turning the
// plugin off on Pi Roam's Plugins page turns it off.

import { defineFacet } from '@earendil-works/pi-roam/v1'
import { HarnessPlugins } from '@earendil-works/pi-roam/v1/worker/harness'
import { createSparkjoyDurableExtension } from './durable.js'

export default defineFacet((_host, self) => {
  self.contribute(HarnessPlugins, [createSparkjoyDurableExtension()])
})
