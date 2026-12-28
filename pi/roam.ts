// sparkjoy in a Pi Roam session: the Pi Durable extension (`pi/durable.ts`)
// installed in every conversation. Pi Roam runs its agents on Durable, so the
// checks, compactions and idle tasks are the extension's own. This passes it the
// mode set where the session sits, and has it add each verdict to the
// transcript. `roam/build.mjs` bundles this file into the plugin.

import { defineFacet, withTicks } from '@earendil-works/pi-roam/v1'
import {
  HarnessPlugins,
  type HeldThing,
  thingHarness,
} from '@earendil-works/pi-roam/v1/worker/harness'
import { SettingsKind, VerdictEntry } from '../roam/contract.ts'
import { createSparkjoyDurableExtension } from './durable.js'

export default defineFacet((_host, self) => {
  // The settings nearest the session, or none where it is disabled.
  let nearest: HeldThing<typeof SettingsKind> | undefined
  thingHarness(self, SettingsKind, things => {
    nearest = things.at(-1)
    return {}
  })
  self.contribute(HarnessPlugins, [
    createSparkjoyDurableExtension({
      mode: () => (nearest && withTicks(nearest.ref, 'read'))?.mode.value ?? 'off',
      verdictEntry: VerdictEntry,
    }),
  ])
})
