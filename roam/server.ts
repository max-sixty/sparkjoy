// Keeps each place's mode.

import { defineFacet } from '@earendil-works/pi-roam/v1'
import { thingServer } from '@earendil-works/pi-roam/v1/server'
import { Mode, SettingsKind } from './contract.ts'
import { sparkjoyPlugin } from './plugin.ts'

const Stored = sparkjoyPlugin.thingValue(SettingsKind, 'mode', {
  version: 1,
  schema: Mode,
  empty: 'on' as Mode,
})

export default defineFacet(host => {
  thingServer(host, SettingsKind, {
    values: [Stored],
    implement: ({ thing, self }) => {
      const stored = Stored.at(self, thing)
      return {
        mode: () => stored.value,
        setMode: ({ mode }, ctx) => stored.update(() => mode, ctx),
      }
    },
    making: async ({ thing, input }, ctx) => {
      await Stored.start(thing, input.mode ?? 'on', ctx)
    },
  })
})
