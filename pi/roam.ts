// sparkjoy as a Pi Roam plugin: the Pi Durable extension (`pi/durable.ts`)
// installed in every conversation of a session. Pi Roam runs its agents on
// Durable, so the checks, compactions and idle tasks are the extension's own.
// `roam/build.mjs` bundles this file into the plugin.
//
// It takes no settings yet: it is on wherever the plugin is, and turning the
// plugin off on Pi Roam's Plugins page turns it off.

import { defineFacet } from '@earendil-works/pi-roam/v1'
import { ModelProvider } from '@earendil-works/pi-roam/v1/providers'
import {
  HarnessPlugins,
  type InterfaceHeld,
  thingHarness,
} from '@earendil-works/pi-roam/v1/worker/harness'
import { createSparkjoyDurableExtension } from './durable.js'

export default defineFacet((_host, self) => {
  // The model providers the session's agents hold, each with its prompt cache
  // settings. With "Long" retention the cache outlives the half hour Pi Roam
  // keeps one warm for, so it sends no refresh.
  let providers: readonly InterfaceHeld<typeof ModelProvider>[] = []
  thingHarness(self, ModelProvider, things => {
    providers = things
    return {}
  })
  const keepsWarm = (provider: string) => {
    const held = providers.find(({ thing }) => thing === provider)
    const cache = held?.ref.promptCache.value
    return cache !== undefined && cache.warm && cache.retention === 'short'
  }
  self.contribute(HarnessPlugins, [createSparkjoyDurableExtension({ keepsWarm })])
})
