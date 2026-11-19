/**
 * The Elasticsearch account an admin typed to apply changes on a cluster, kept in this tab's memory for 30
 * minutes when they ask for it, so several applies in a row need it once. Never written anywhere: not to the
 * server, not to browser storage. Reloading the page, closing the tab or signing out forgets it.
 */
export interface ApplyAccount {
  username: string
  password: string
}

export const KEEP_MINUTES = 30

const kept = new Map<number, { account: ApplyAccount; until: number }>()

/** The account kept for this cluster, if it has not expired. */
export function keptAccount(clusterId: number): { account: ApplyAccount; until: number } | null {
  const entry = kept.get(clusterId)
  if (!entry) return null
  if (entry.until <= Date.now()) {
    kept.delete(clusterId)
    return null
  }
  return entry
}

export function keepAccount(clusterId: number, account: ApplyAccount): void {
  kept.set(clusterId, { account: { ...account }, until: Date.now() + KEEP_MINUTES * 60_000 })
}

export function forgetAccount(clusterId: number): void {
  kept.delete(clusterId)
}

export function forgetAllAccounts(): void {
  kept.clear()
}
