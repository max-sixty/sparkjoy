import { expect, test } from 'claude-code/testing'
import { installationOf } from '../hooks/update'

// The plugin under test runs from its folder rather than from an installation, so
// in every test the check stops at its first step, which this test covers.
test('an installation is read from the path Claude Code gives it, on Windows too', () => {
  expect(
    installationOf('/home/u/.claude/plugins/cache/sparkjoy/sparkjoy/55178b59fec8'),
  ).toEqual({
    plugins: '/home/u/.claude/plugins',
    marketplace: 'sparkjoy',
    commit: '55178b59fec8',
  })
  expect(
    installationOf(
      'C:\\Users\\u\\.claude\\plugins\\cache\\mine\\sparkjoy\\55178b59fec8',
    ),
  ).toEqual({
    plugins: 'C:\\Users\\u\\.claude\\plugins',
    marketplace: 'mine',
    commit: '55178b59fec8',
  })
  // A folder loaded with --plugin-dir, and an installation whose manifest sets a
  // version.
  expect(installationOf('/home/u/workspace/sparkjoy')).toBeNull()
  expect(
    installationOf('/home/u/.claude/plugins/cache/sparkjoy/sparkjoy/1.2.0'),
  ).toBeNull()
})
