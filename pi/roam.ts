// sparkjoy in a Pi Roam session: the Pi Durable extension (`pi/durable.ts`)
// installed in every conversation. Pi Roam runs its agents on Durable, so the
// checks, compactions and idle tasks are the extension's own. This passes it the
// mode set where the session sits and which model providers keep their prompt
// cache warm, and has it add each verdict to the transcript. `roam/build.mjs`
// bundles this file into the plugin.

import { defineFacet, withTicks } from '@earendil-works/pi-roam/v1'
import { ModelProvider } from '@earendil-works/pi-roam/v1/providers'
import {
  HarnessPlugins,
  type HeldThing,
  type InterfaceHeld,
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
  // The model providers the session's agents hold, each with its prompt cache
  // settings. With "Long" retention the cache outlives the half hour Pi Roam
  // keeps one warm for, so it sends no refresh.
  let providers: readonly InterfaceHeld<typeof ModelProvider>[] = []
  thingHarness(self, ModelProvider, things => {
    providers = things
    return {}
  })
  self.contribute(HarnessPlugins, [
    createSparkjoyDurableExtension({
      mode: () => withTicks(nearest?.ref, 'read')?.mode.value ?? 'off',
      keepsWarm: provider => {
        const held = providers.find(({ thing }) => thing === provider)
        const cache = held?.ref.promptCache.value
        return cache !== undefined && cache.warm && cache.retention === 'short'
      },
      verdictEntry: VerdictEntry,
    }),
  ])
})
