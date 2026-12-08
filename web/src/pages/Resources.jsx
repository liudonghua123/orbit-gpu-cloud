import { useMemo, useState } from 'react'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Progress, fmtNumber, fmtCards } from '../ui'

const vendorTone = { NVIDIA: 'green', AMD: 'red', Ascend: 'blue', Hygon: 'purple', Cambricon: 'teal', MetaX: 'amber', 'Moore Threads': 'blue' }

export default function Resources({ data }) {
  const { t } = useI18n()
  const [vendor, setVendor] = useState('')
  const [cluster, setCluster] = useState('')
  const resources = useMemo(() => (data.resources || []).filter((r) => (!vendor || r.vendor === vendor)
    && (!cluster || r.cluster === cluster)), [data.resources, vendor, cluster])
  const vendors = [...new Set((data.resources || []).map((r) => r.vendor))]
  const clusters = data.clusters || []
  const nodes = (data.nodes || []).filter((n) => !cluster || n.cluster === cluster)
  const summary = data.dashboard?.cluster || {}

  return <div className="page">
    <div className="page-head"><div><h1>{t('resources')}</h1><p>{t('desc_resources')}</p></div>
      <div className="head-stats"><span><b>{fmtNumber(summary.total_cards || 0)}</b> {t('total_cards')}</span><span><b>{summary.partitionable || 0}</b> {t('partitionable')}</span><span><b>{summary.nodes || 0}</b> {t('nodes')}</span><span><b>{clusters.length}</b> {t('clusters')}</span></div>
    </div>

    <div className="filter-bar">
      <Button variant={!cluster ? 'primary' : 'soft'} size="sm" onClick={() => setCluster('')}>{t('all_clusters')}</Button>
      {clusters.map((item) => <Button key={item.id} variant={cluster === item.code ? 'primary' : 'soft'} size="sm" onClick={() => setCluster(item.code)}>
        {item.name} <small>{item.code}</small></Button>)}
      <span className="filter-divider" />
      <Button variant={!vendor ? 'soft' : 'ghost'} size="sm" onClick={() => setVendor('')}>{t('all_vendors')}</Button>
      {vendors.map((name) => <Button key={name} variant={vendor === name ? 'soft' : 'ghost'} size="sm" onClick={() => setVendor(name)}>{name}</Button>)}
    </div>

    <Card title={t('capacity_by_vendor')} pad={false}>
      <div className="table-wrap"><table><thead><tr><th>{t('resource')}</th><th>{t('cluster')}</th><th>{t('vendor')}</th><th>{t('total_cards')}</th><th>{t('allocated_cards')}</th><th>{t('memory')}</th><th>{t('partitionable')}</th><th>{t('allocation')}</th><th>Node</th></tr></thead>
        <tbody>{resources.map((row) => <tr key={row.id}>
          <td><div className="cell-title"><span className={`vendor-mark v-${row.vendor.toLowerCase().replace(/\s/g, '-')}`}><I.cpu size={14} /></span><b>{row.name}</b></div></td>
          <td><Badge tone={row.cluster === 'prod' ? 'blue' : row.cluster === 'edge' ? 'amber' : 'purple'}>{row.cluster || '—'}</Badge><small className="sub">{row.cluster_name || ''}</small></td>
          <td><Badge tone={vendorTone[row.vendor] || 'gray'}>{row.vendor}</Badge></td>
          <td>{row.total}</td><td>{fmtCards(row.allocated)}</td><td>{row.memory_gb} GB</td>
          <td>{row.partitionable ? <Badge tone="teal">Yes</Badge> : <Badge tone="gray">No</Badge>}</td>
          <td className="cell-progress"><Progress value={(Number(row.allocated || 0) / row.total) * 100} tone={Number(row.allocated || 0) / row.total > 0.8 ? 'amber' : 'blue'} /></td>
          <td><code>{row.node}</code></td>
        </tr>)}</tbody></table></div>
    </Card>

    <Card title={t('gpu_slicing')} subtitle={t('slicing_hint')} className="mt" pad={false}>
      <div className="slice-grid">{(data.gpuSlices || []).map((model) => <div className="slice-model" key={model.gpu_type}>
        <div className="slice-model-head">
          <span className="vendor-mark"><I.slice size={14} /></span>
          <div><b>{model.gpu_type}</b><small>{model.kinds.join(' / ')} · {model.memory_gb} GB</small></div>
          <Badge tone="teal" title={t('free_cards')}>{fmtCards(model.cards_free)}/{model.cards}</Badge>
        </div>
        <div className="slice-chips">{model.profiles.map((profile) => <div className="slice-chip" key={profile.key}>
          <div className="slice-chip-head"><b>{profile.name}</b><small>{profile.memory_gb} GB · {Math.round(profile.fraction * 100)}%</small></div>
          <div className="slice-bar"><span style={{ width: `${profile.capacity ? Math.min(100, (profile.in_use / profile.capacity) * 100) : 0}%` }} /></div>
          <div className="slice-chip-foot"><span>{profile.in_use} {t('in_use')}</span><span>{profile.available} {t('available')}</span></div>
        </div>)}</div>
      </div>)}</div>
    </Card>

    <Card title={t('nodes')} subtitle={t('Kubernetes nodes registered in the resource pool')} className="mt" pad={false}>
      <div className="table-wrap"><table><thead><tr><th>{t('name')}</th><th>{t('cluster')}</th><th>{t('status')}</th><th>{t('zone')}</th><th>{t('cpu')}</th><th>{t('memory')}</th><th>Accelerator</th><th>{t('labels')}</th></tr></thead>
        <tbody>{nodes.map((node) => <tr key={node.id}>
          <td><b>{node.name}</b><small className="sub">{node.role}</small></td>
          <td><Badge tone="gray">{node.cluster || '—'}</Badge></td>
          <td><Badge tone={node.status === 'ready' ? 'green' : node.status === 'notready' ? 'red' : 'amber'}>{t(node.status) || node.status}</Badge></td>
          <td>{node.zone}</td><td>{node.cpu} vCPU</td><td>{node.memory_gb} GiB</td>
          <td>{node.cards.map((c) => `${c.vendor} ${c.model} ×${c.count}`).join(', ')}</td>
          <td className="label-cell">{Object.entries(node.labels).filter(([, v]) => v).map(([key]) => <code key={key}>{key}</code>)}</td>
        </tr>)}</tbody></table></div>
    </Card>
  </div>
}
