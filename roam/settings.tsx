// sparkjoy's settings: its mode, shown to a reader and changed by an editor.

import {
  ErrorLine,
  type MakeProps,
  PickRow,
  RowList,
  RowNote,
  type ThingSettingsProps,
  useAction,
  useMakeState,
  useMessages,
} from '@earendil-works/pi-roam/v1/web'
import { useState } from 'react'
import { MODES, type Mode, type SettingsKind } from './contract.ts'
import { messages } from './messages.ts'

export const SETTINGS_READ = ['mode'] as const

export function Settings({
  held,
  readOnly,
}: ThingSettingsProps<typeof SettingsKind, typeof SETTINGS_READ>) {
  const edit = readOnly ? undefined : held.can.edit
  const action = useAction(held)
  return (
    <ModeRow
      mode={held.data.mode}
      error={action.error}
      onPick={edit && (mode => action.overlap(ctx => edit.setMode({ mode }, ctx)))}
    />
  )
}

// The form for a workspace's own settings, which override those above it.
export function Make({ blocked, onState, prefill }: MakeProps<{ mode: Mode }>) {
  const [mode, setMode] = useState<Mode>(prefill?.mode ?? 'on')
  useMakeState(onState, () => ({ kind: 'ready', input: { mode } }), [mode])
  return <ModeRow mode={mode} onPick={blocked ? undefined : setMode} />
}

function ModeRow({
  mode,
  error,
  onPick,
}: {
  mode: Mode
  error?: string | undefined
  onPick: ((mode: Mode) => void) | undefined
}) {
  const { t } = useMessages(messages)
  return (
    <>
      <RowNote>{t('note')}</RowNote>
      <RowList>
        <PickRow
          label={t('mode')}
          description={t(`${mode}Line`)}
          options={MODES.map(value => ({ value, label: t(value) }))}
          value={mode}
          onPick={onPick}
        />
      </RowList>
      <ErrorLine text={error} />
    </>
  )
}
