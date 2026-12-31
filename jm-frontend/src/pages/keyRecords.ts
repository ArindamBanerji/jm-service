// Only descriptive metadata is retained. Issued secrets live in the page until navigation.
export type KeyRecord = {
  fingerprint: string
  id?: string
  label: string
  suffix: string
  created?: string
  issuedHere?: boolean
  revoked?: boolean
}

export function recordPrefix(tenant: string) {
  return 'jm.brain.key-record.' + tenant + '.'
}

export async function fingerprint(key: string) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(key))
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('')
}

export function saveRecord(tenant: string, record: KeyRecord) {
  try {
    localStorage.setItem(recordPrefix(tenant) + record.fingerprint, JSON.stringify(record))
    return true
  } catch { return false }
}

export function loadRecords(tenant: string): KeyRecord[] {
  const records: KeyRecord[] = []
  const prefix = recordPrefix(tenant)
  try {
    for (const slot of Object.keys(localStorage)) {
      if (!slot.startsWith(prefix)) continue
      try {
        const record = JSON.parse(localStorage.getItem(slot) || 'null')
        if (record && typeof record.label === 'string' && typeof record.suffix === 'string' &&
          prefix + record.fingerprint === slot) records.push(record)
      } catch { /* Ignore an incomplete local record. */ }
    }
  } catch { /* The current key remains usable without browser storage. */ }
  return records
}
