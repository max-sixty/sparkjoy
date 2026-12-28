// sparkjoy's settings: its mode, shown to a reader and changed by an editor.

import type { ThingId } from '@earendil-works/pi-roam/v1'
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
  useOverriddenStart,
} from '@earendil-works/pi-roam/v1/web'
import { useState } from 'react'
import { MODES, type Mode, SettingsKind } from './contract.ts'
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

// The form for a workspace's own settings, starting from the mode they override.
export function Make({ overrides, ...props }: MakeProps<{ mode: Mode }>) {
  return overrides === undefined ? (
    <MakeForm {...props} start="on" />
  ) : (
    <Override {...props} thing={overrides} />
  )
}

function Override({
  thing,
  ...props
}: MakeProps<{ mode: Mode }> & { readonly thing: ThingId }) {
  const { start } = useOverriddenStart(
    SettingsKind,
    props.workspace,
    thing,
    SETTINGS_READ,
    ({ mode }) => mode,
    'on',
  )
  return start === undefined ? null : <MakeForm {...props} start={start} />
}

function MakeForm({
  blocked,
  onState,
  prefill,
  start,
}: MakeProps<{ mode: Mode }> & { readonly start: Mode }) {
  const [mode, setMode] = useState<Mode>(prefill?.mode ?? start)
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
          options={MODES.map(value => ({ value, label: t(value) }))}
          value={mode}
          onPick={onPick}
        />
      </RowList>
      <RowNote>{t('modes')}</RowNote>
      <ErrorLine text={error} />
    </>
  )
}
