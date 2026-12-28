// sparkjoy on the page: its settings, and each verdict's line in the transcript.

import { Text } from '@earendil-works/elanor-react'
import { defineFacet, Translations } from '@earendil-works/pi-roam/v1'
import { CompressIcon, thingPage } from '@earendil-works/pi-roam/v1/web'
import {
  type EntryRendererProps,
  entryRenderer,
} from '@earendil-works/pi-roam/v1/web/transcript'
import { SettingsKind, VerdictEntry } from './contract.ts'
import { messages } from './messages.ts'
import { Make, Settings, SETTINGS_READ } from './settings.tsx'
import styles from './verdict.module.css'

export default defineFacet((_host, self) => {
  thingPage(self, SettingsKind, {
    title: messages.message('title'),
    icon: CompressIcon,
    views: [],
    configuration: true,
    make: { component: Make },
    settings: { component: Settings, read: SETTINGS_READ },
    hiddenLine: messages.message('hiddenLine'),
  })
  entryRenderer(self, VerdictEntry, Verdict)
  self.contribute(Translations, messages.translations)
})

function Verdict({ entry }: EntryRendererProps<{ text: string }>) {
  return <Text className={styles.verdict}>{`sparkjoy: ${entry.data.text}`}</Text>
}
