import type { EntityMemorySnapshot } from '../../pages/data'

type Provenance = { count: number; mean: number; offset: number }

function readProvenance(snapshot?: EntityMemorySnapshot): Provenance | null {
  if (!snapshot || !snapshot.entity_stats || typeof snapshot.entity_stats !== 'object') return null
  const stats = snapshot.entity_stats
  const count = typeof snapshot.entity_count === 'number' && Number.isFinite(snapshot.entity_count)
    ? snapshot.entity_count : stats.count
  const mean = stats.mean
  const offset = snapshot.entity_offset
  if (typeof count !== 'number' || !Number.isFinite(count) || count < 0 ||
      typeof mean !== 'number' || !Number.isFinite(mean) ||
      typeof offset !== 'number' || !Number.isFinite(offset)) return null
  return { count, mean, offset }
}

const signed = (value: number) => (value >= 0 ? '+' : '') + value.toFixed(3)

export function EntityMemoryProvenance({
  snapshot,
  spaceVerified,
}: {
  snapshot?: EntityMemorySnapshot
  spaceVerified?: number | null
}) {
  const provenance = readProvenance(snapshot)
  if (!provenance) return null
  if (provenance.count === 0 && spaceVerified == null) return null
  const hasPriorExpertise = (spaceVerified ?? 0) > 0
  return (
    <aside className="receipt-provenance" aria-label="Entity memory provenance">
      <strong>Entity memory provenance</strong>
      {provenance.count === 0 ? (
        <p>{hasPriorExpertise
          ? "New entity — scoring from your team's accumulated expertise"
          : 'New entity — no prior expertise yet'}</p>
      ) : (
        <>
          <p>
            {provenance.count} quality-bearing observations · mean {provenance.mean.toFixed(3)} · signed offset {signed(provenance.offset)}
          </p>
          {provenance.offset === 0 && <p>No confidence adjustment</p>}
        </>
      )}
    </aside>
  )
}
