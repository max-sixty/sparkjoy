// Keeps each place's mode.

import { defineFacet, obj } from '@earendil-works/pi-roam/v1'
import { thingServer } from '@earendil-works/pi-roam/v1/server'
import { Mode, SettingsKind } from './contract.ts'
import { sparkjoyPlugin } from './plugin.ts'

const Stored = sparkjoyPlugin.thingValue(SettingsKind, 'mode', {
  version: 1,
  schema: obj({ mode: Mode }),
  empty: { mode: 'on' as Mode },
})

export default defineFacet(host => {
  thingServer(host, SettingsKind, {
    values: [Stored],
    implement: ({ thing, self }) => {
      const stored = Stored.at(self, thing)
      return {
        mode: () => self.derive([stored.value], ([{ mode }]) => mode),
        setMode: async (next, ctx) => {
          await stored.update(() => next, ctx)
          return null
        },
      }
    },
    making: async ({ thing, input }, ctx) => {
      await Stored.start(thing, { mode: input.mode ?? 'on' }, ctx)
    },
  })
})
