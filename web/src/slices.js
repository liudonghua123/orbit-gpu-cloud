// Helpers for GPU slicing: whole cards plus MIG / vGPU / vNPU profiles.

export function gpuTypes(data) {
  const seen = new Map()
  for (const row of data.resources || []) {
    if (!seen.has(row.name)) {
      seen.set(row.name, { name: row.name, vendor: row.vendor, total: 0, allocated: 0, memory_gb: row.memory_gb })
    }
    const item = seen.get(row.name)
    item.total += row.total
    item.allocated += Number(row.allocated || 0)
  }
  return [...seen.values()].map((item) => ({ ...item, free: Math.max(0, item.total - item.allocated) }))
}

export function profileModels(data) {
  return data.gpuProfiles?.models || []
}

export function profilesFor(data, gpuType) {
  const model = profileModels(data).find((entry) => entry.gpu_type === gpuType)
  return model ? model.profiles : []
}

export function cardMemoryGb(data, gpuType) {
  const model = profileModels(data).find((entry) => entry.gpu_type === gpuType)
  return model ? model.memory_gb : 0
}

export function sliceOptions(data, gpuType, t) {
  const memory = cardMemoryGb(data, gpuType)
  const options = [{
    value: '', fraction: 1, memory_gb: memory, kind: 'full',
    label: memory ? `${t('whole_card')} · ${memory} GB` : t('whole_card'),
  }]
  for (const profile of profilesFor(data, gpuType)) {
    options.push({
      value: profile.key, fraction: Number(profile.fraction), memory_gb: profile.memory_gb,
      kind: profile.kind, label: `${profile.name} · ${profile.memory_gb} GB`,
      per_card: profile.per_card, runtime: profile.runtime,
    })
  }
  return options
}

export function profileLabel(data, gpuType, key) {
  if (!key) return ''
  const profile = profilesFor(data, gpuType).find((entry) => entry.key === key)
  return profile ? `${profile.name} · ${profile.memory_gb} GB` : key
}

export function fractionFor(data, gpuType, key) {
  if (!key) return 1
  const profile = profilesFor(data, gpuType).find((entry) => entry.key === key)
  return profile ? Number(profile.fraction) : 1
}

// Card equivalents a request consumes, e.g. 4 × MIG 1g.10gb ≈ 0.57 cards.
export function cardCost(data, gpuType, key, count = 1) {
  return Math.round(Number(count || 0) * fractionFor(data, gpuType, key) * 1000) / 1000
}

// Compact badge text: "MIG 1g.10gb" instead of the full label.
export function shortProfile(data, gpuType, key) {
  if (!key) return ''
  const profile = profilesFor(data, gpuType).find((entry) => entry.key === key)
  return profile ? profile.name : key
}
