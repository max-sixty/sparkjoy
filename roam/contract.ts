// What sparkjoy's parts in Pi Roam share: the settings a place holds, and the
// transcript entry a verdict is shown as.

import {
  admin,
  editor,
  method,
  obj,
  oneOf,
  opt,
  viewer,
} from '@earendil-works/pi-roam/v1'
import { messages } from './messages.ts'
import { sparkjoyPlugin } from './plugin.ts'

export { messages } from './messages.ts'

export const MODES = ['on', 'classify', 'off'] as const
export const Mode = oneOf(...MODES)
export type Mode = (typeof MODES)[number]

// sparkjoy's settings at a place. Pi Roam makes one for the whole Pi, on, and
// a workspace can override or disable it for the sessions in it.
export const SettingsKind = sparkjoyPlugin.thing('settings', {
  version: 1,
  make: { atLeast: { people: editor, agents: admin } },
  override: true,
  state: { mode: Mode },
  methods: { setMode: method(obj({ mode: Mode })) },
  ticks: {
    read: { label: messages.message('tickRead'), gives: ['mode'], atLeast: viewer },
    edit: {
      label: messages.message('tickEdit'),
      gives: ['read', 'setMode'],
      atLeast: { people: editor, agents: admin },
    },
  },
  input: obj({ mode: opt(Mode) }),
  seed: { name: 'sparkjoy', input: {} },
})

// A verdict's line in the transcript. It has no model message, so the model
// never sees it.
export const VerdictEntry = sparkjoyPlugin.entry<{ text: string }>('verdict')
