// The text people read on sparkjoy's Settings page.

import { sparkjoyPlugin } from './plugin.ts'

export const messages = sparkjoyPlugin.messages({
  en: {
    title: 'sparkjoy',
    // What disabling sparkjoy from above means at a place.
    hiddenLine: 'Disabled here: sparkjoy runs no checks here or below.',
    tickRead: 'See sparkjoy’s mode',
    tickEdit: 'Change sparkjoy’s mode',
    note: 'sparkjoy checks with the model whether to compact when a turn ends and when a session sits idle. Each verdict appears in the chat with its reason.',
    mode: 'Mode',
    on: 'On',
    classify: 'Classify',
    off: 'Off',
    modes:
      'On compacts when the model says to, Classify only shows the verdicts, and Off runs no checks.',
  },
})
