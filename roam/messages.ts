// The text people read on sparkjoy's Settings page.

import { sparkjoyPlugin } from './plugin.ts'

export const messages = sparkjoyPlugin.messages({
  en: {
    title: 'sparkjoy',
    // What disabling sparkjoy from above means at a place.
    hiddenLine: 'Disabled here: sparkjoy runs no checks here or below.',
    tickRead: 'See sparkjoy’s mode',
    tickEdit: 'Change sparkjoy’s mode',
    note: 'When a turn ends, and before an idle session’s prompt cache expires, sparkjoy checks with the model whether to compact. Each verdict shows in the chat with its reason.',
    mode: 'Mode',
    on: 'On',
    onLine: 'Compacts when the model says to.',
    classify: 'Classify',
    classifyLine: 'Shows each verdict without compacting.',
    off: 'Off',
    offLine: 'Runs no checks.',
  },
})
