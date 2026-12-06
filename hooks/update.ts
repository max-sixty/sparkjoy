// Pure path and marketplace-source helpers for sparkjoy's installation and
// update check (`checkForUpdate` in hooks/register.ts).

export const REPOSITORY = 'max-sixty/sparkjoy'

// Where Claude Code installs a plugin from a marketplace:
// <plugins>/cache/<marketplace>/<plugin>/<version>
// (https://code.claude.com/docs/en/plugins/loading.md, "Find plugins on disk").
// Null for a copy loaded from a folder, as with `--plugin-dir`.
const CACHED = /^(.*)[\\/]cache[\\/]([^\\/]+)[\\/]([^\\/]+)[\\/]([^\\/]+)$/

export function cachedPluginOf(root: string) {
  const match = CACHED.exec(root.replace(/[\\/]+$/, ''))
  if (match === null) return null
  // Every group takes part in every match.
  const [, plugins, marketplace, plugin, version] = match as unknown as [
    string,
    string,
    string,
    string,
    string,
  ]
  return { plugins, marketplace, plugin, version }
}

const COMMIT = /^[0-9a-f]{12}$/

// Where Claude Code installed the copy at `root`, when its version is the
// first 12 characters of a commit (sparkjoy's manifest sets no version, so
// Claude Code uses the commit;
// https://code.claude.com/docs/en/plugins/loading.md, "How Claude Code
// computes the version"). Null for a folder load or an installation named by a
// manifest version: setting one turns the check off until it compares versions.
export function installationOf(root: string) {
  const entry = cachedPluginOf(root)
  if (entry === null || !COMMIT.test(entry.version)) return null
  return {
    plugins: entry.plugins,
    marketplace: entry.marketplace,
    commit: entry.version,
  }
}

export type Installation = NonNullable<ReturnType<typeof installationOf>>

// A marketplace's entry in a source of settings' `extraKnownMarketplaces`, or in
// known_marketplaces.json, which records each marketplace Claude Code has
// fetched.
export type MarketplaceEntry = { source?: unknown; autoUpdate?: unknown } | undefined

// Whether a marketplace source, as Claude Code records it, is sparkjoy's
// repository on its default branch: `github` names the repository, `git` its URL,
// and either names a branch or tag as `ref`.
export function isOwnRepository(source: unknown) {
  const { source: kind, repo, url, ref } = (source ?? {}) as Record<string, unknown>
  const isOwn =
    kind === 'github'
      ? typeof repo === 'string' && repo.toLowerCase() === REPOSITORY
      : kind === 'git' && typeof url === 'string' && GIT_URL.test(url)
  return isOwn && ref === undefined
}

const GIT_URL =
  /^(?:https:\/\/github\.com\/|git@github\.com:)max-sixty\/sparkjoy(?:\.git)?\/?$/i
