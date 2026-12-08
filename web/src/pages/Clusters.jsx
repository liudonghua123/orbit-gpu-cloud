import { useEffect, useMemo, useState } from 'react'
import { get, post, del } from '../api'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, Progress, Stat, fmtCards } from '../ui'

const PROVIDERS = ['on-premise', 'bare-metal', 'aliyun-ack', 'tencent-tke', 'huawei-cce', 'k3s', 'kubeadm']
const ROLES = ['workload', 'management']
const statusTone = { healthy: 'green', degraded: 'amber', pending: 'blue', unavailable: 'red', maintenance: 'purple' }
const compTone = { installed: 'green', healthy: 'green', installing: 'amber', uninstalling: 'red', missing: 'gray' }

const blankCluster = {
  name: '', code: '', provider: 'on-premise', region: 'cn-north-1', endpoint: '',
  role: 'workload', kubeconfig: '', kubeconfig_path: '', is_default: false, notes: '',
  replicas: 3, database: 'postgres',
}

const blankNode = {
  name: '', ip: '', role: 'worker', zone: 'zone-a', cpu: 64, memory_gb: 256,
  gpu_vendor: 'NVIDIA', gpu_model: 'A100 80GB', gpu_count: 2,
}

export default function Clusters({ data, refresh, toast }) {
  const { t } = useI18n()
  const { can } = useAuth()
  const manage = can('cluster:manage')
  const canNodes = can('node:manage')
  const clusters = data.clusters || []
  const [detail, setDetail] = useState(null)
  const [tab, setTab] = useState('nodes')
  const [register, setRegister] = useState(false)
  const [form, setForm] = useState(blankCluster)
  const [advanced, setAdvanced] = useState(false)
  const [busy, setBusy] = useState(false)
  const [join, setJoin] = useState(null)
  const [bundle, setBundle] = useState(null)
  const [plane, setPlane] = useState(null)
  const [nodeForm, setNodeForm] = useState(blankNode)
  const [nodeOpen, setNodeOpen] = useState(false)
  const [placement, setPlacement] = useState(null)
  const [placeForm, setPlaceForm] = useState({ gpu_type: 'NVIDIA A100 80GB', gpu_count: 1, cluster: '' })

  const gpuTypes = useMemo(() => [...new Set((data.resources || []).map((row) => row.name))], [data.resources])
  const totals = useMemo(() => ({
    clusters: clusters.length,
    healthy: clusters.filter((c) => c.status === 'healthy').length,
    nodes: clusters.reduce((sum, c) => sum + (c.node_count || 0), 0),
    cards: clusters.reduce((sum, c) => sum + (c.gpu_count || 0), 0),
    allocated: clusters.reduce((sum, c) => sum + (c.gpu_allocated || 0), 0),
    components: clusters.reduce((sum, c) => sum + (c.components_ready || 0), 0),
    componentTotal: clusters.reduce((sum, c) => sum + (c.components_total || 0), 0),
  }), [clusters])

  const set = (key, value) => setForm((prev) => ({ ...prev, [key]: value }))
  const setNode = (key, value) => setNodeForm((prev) => ({ ...prev, [key]: value }))

  async function openDetail(cluster) {
    const id = typeof cluster === 'string' ? cluster : cluster.id
    try {
      const full = await get(`/clusters/${id}`)
      setDetail(full)
      setTab('nodes')
      setJoin(null); setBundle(null)
    } catch (error) { toast(error.message, 'error') }
  }

  async function probe(id) {
    try {
      const result = await post(`/clusters/${id}/probe`)
      if (detail?.id === result.id) setDetail(result)
      toast(`${t('probe')} · ${result.code} · ${result.status} · ${result.latency_ms}ms`)
      await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function sync(id) {
    try {
      const result = await post(`/clusters/${id}/sync`)
      if (detail?.id === result.id) setDetail(result)
      toast(`${t('sync_now')} · ${result.code} · ${result.resources_created ?? 0} ${t('resources_added')}`)
      await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function createCluster() {
    if (!form.name.trim()) return toast(t('required'), 'error')
    setBusy(true)
    try {
      const payload = {
        name: form.name, code: form.code || form.name, provider: form.provider, region: form.region,
        endpoint: form.endpoint, role: form.role, kubeconfig: form.kubeconfig || null,
        kubeconfig_path: form.kubeconfig_path || null, is_default: form.is_default, notes: form.notes,
        control_plane: { replicas: Number(form.replicas), database: form.database, ha: Number(form.replicas) > 1 },
      }
      const created = await post('/clusters', payload)
      toast(`${t('create_done')} · ${created.code}`)
      setRegister(false); setForm(blankCluster)
      await refresh(); await openDetail(created)
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function removeCluster() {
    if (!detail) return
    if (!window.confirm(`${t('delete_cluster')} ${detail.name}?`)) return
    try {
      await del(`/clusters/${detail.id}`)
      toast(t('action_done')); setDetail(null); await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function nodeAction(nodeId, action) {
    try {
      const result = await post(`/clusters/${detail.id}/nodes/${nodeId}/${action}`)
      setDetail(result); toast(`${action} · ${t('action_done')}`); await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function addNode() {
    if (!nodeForm.name.trim()) return toast(t('required'), 'error')
    try {
      const result = await post(`/clusters/${detail.id}/nodes`, {
        ...nodeForm, cpu: Number(nodeForm.cpu), memory_gb: Number(nodeForm.memory_gb),
        gpu_count: Number(nodeForm.gpu_count),
      })
      setDetail(result); setNodeOpen(false); setNodeForm(blankNode)
      toast(`${t('node')} ${nodeForm.name} · ${t('action_done')}`); await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function component(key, action) {
    try {
      const result = await post(`/clusters/${detail.id}/components/${key}/${action}`)
      setDetail((prev) => prev ? { ...prev, components: result.components } : prev)
      toast(`${result.component} · ${result.status}${result.executed ? ' · applied' : ''}`)
      if (['installing', 'uninstalling'].includes(result.status)) {
        setTimeout(async () => {
          try {
            const full = await get(`/clusters/${detail.id}`)
            setDetail(full)
          } catch { /* keep current state */ }
        }, 6800)
      }
      await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function showJoin() {
    try { setJoin(await get(`/clusters/${detail.id}/join-command`)) }
    catch (error) { toast(error.message, 'error') }
  }

  async function showBundle() {
    try { setBundle(await get(`/clusters/${detail.id}/bundle`)) }
    catch (error) { toast(error.message, 'error') }
  }

  async function showPlane() {
    try { setPlane(await get('/clusters/control-plane/manifest')) }
    catch (error) { toast(error.message, 'error') }
  }

  async function testPlacement() {
    try {
      const query = new URLSearchParams({
        gpu_type: placeForm.gpu_type, gpu_count: String(placeForm.gpu_count || 1),
        ...(placeForm.cluster ? { cluster: placeForm.cluster } : {}),
      })
      setPlacement(await get(`/clusters/placement?${query}`))
    } catch (error) { toast(error.message, 'error') }
  }

  useEffect(() => { if (tab === 'join' && detail && !join) showJoin() }, [tab, detail])

  const copy = (text) => navigator.clipboard.writeText(text || '').then(() => toast(t('copied')))
  const tabs = [
    ['overview', t('overview')], ['nodes', t('nodes')], ['components', t('components')],
    ...(manage ? [['join', t('join_command')], ['bundle', t('agent_bundle')]] : []),
  ]

  return <div className="page">
    <div className="page-head">
      <div><h1>{t('clusters')}</h1><p>{t('desc_clusters')}</p></div>
      <div className="page-actions">
        {!manage && <Badge tone="gray">{t('read_only')}</Badge>}
        {manage && <Button variant="soft" icon={<I.cloud size={16} />} onClick={showPlane}>{t('deploy_guide')}</Button>}
        {manage && <Button variant="primary" icon={<I.plus size={16} />} onClick={() => setRegister(true)}>{t('register_cluster')}</Button>}
      </div>
    </div>

    <div className="stat-grid">
      <Stat icon={<I.cluster />} label={t('cluster_fleet')} value={totals.clusters} tone="blue"
        note={`${totals.healthy} ${t('healthy')} · ${totals.clusters - totals.healthy} ${t('need_attention')}`} />
      <Stat icon={<I.server />} label={t('nodes')} value={totals.nodes} tone="teal" note={`${t('ready')} / ${t('registered')}`} />
      <Stat icon={<I.cpu />} label={t('gpu_cards')} value={totals.cards} tone="purple" note={`${totals.allocated} ${t('allocated_cards')}`} />
      <Stat icon={<I.layers />} label={t('components_ready')} value={`${totals.components}/${totals.componentTotal}`} tone="amber" note={t('multi_cluster_stack')} />
    </div>

    <div className="cluster-grid">{clusters.map((cluster) => <Card key={cluster.id} className="cluster-card" pad={false}>
      <div className="cluster-card-head">
        <span className={`cluster-mark ${cluster.role === 'management' ? 'management' : ''}`}><I.cluster size={17} /></span>
        <div className="cluster-title"><h3>{cluster.name}</h3><small><code>{cluster.code}</code> · {cluster.provider}</small></div>
        <Badge tone={cluster.is_default ? 'blue' : cluster.role === 'management' ? 'purple' : 'gray'}>
          {cluster.is_default ? t('default_cluster') : t(cluster.role)}
        </Badge>
        <Badge tone={statusTone[cluster.status] || 'gray'}>{t(cluster.status)}</Badge>
      </div>
      <div className="cluster-meta">
        <span><small>{t('region')}</small><b>{cluster.region}</b></span>
        <span><small>{t('version')}</small><b>{cluster.version || '—'}</b></span>
        <span><small>{t('nodes')}</small><b>{cluster.ready_nodes}/{cluster.node_count}</b></span>
        <span><small>{t('gpu_cards')}</small><b>{cluster.gpu_count}</b></span>
      </div>
      <div className="cluster-capacity">
        <div className="cluster-capacity-line"><span>{t('allocation')}</span><b>{cluster.utilization}%</b>
          <small>{fmtCards(cluster.gpu_allocated)} / {cluster.gpu_count} {t('cards')}</small></div>
        <Progress value={cluster.utilization} tone={cluster.utilization > 80 ? 'amber' : 'blue'} showLabel={false} />
      </div>
      <div className="cluster-foot">
        <span className="cluster-health"><i className={`status-dot status-${cluster.status === 'healthy' ? 'healthy' : cluster.status === 'degraded' ? 'degraded' : 'demo'}`} />
          {cluster.components_ready}/{cluster.components_total} {t('components')} · {cluster.latency_ms || '—'}ms</span>
        <div className="spacer" />
        {manage && <Button size="sm" variant="ghost" onClick={() => probe(cluster.id)}>{t('probe')}</Button>}
        {manage && <Button size="sm" variant="ghost" icon={<I.sync size={13} />} title={t('sync_now')} onClick={() => sync(cluster.id)} />}
        <Button size="sm" variant="soft" onClick={() => openDetail(cluster)}>{t('manage')}</Button>
      </div>
    </Card>)}
      {manage && <button className="cluster-add" onClick={() => setRegister(true)}>
        <span><I.plus size={20} /></span><b>{t('register_cluster')}</b>
        <small>{t('register_hint')}</small>
      </button>}
    </div>

    <Card title={t('placement_preview')} subtitle={t('placement_hint')}>
      <div className="placement-bar">
        <Field label={t('gpu_type')}><select value={placeForm.gpu_type} onChange={(e) => setPlaceForm((p) => ({ ...p, gpu_type: e.target.value }))}>{gpuTypes.map((name) => <option key={name} value={name}>{name}</option>)}</select></Field>
        <Field label={t('gpu_count')}><input type="number" min="1" value={placeForm.gpu_count} onChange={(e) => setPlaceForm((p) => ({ ...p, gpu_count: e.target.value }))} /></Field>
        <Field label={t('cluster')} hint={t('optional')}><select value={placeForm.cluster} onChange={(e) => setPlaceForm((p) => ({ ...p, cluster: e.target.value }))}>
          <option value="">{t('auto_place')}</option>{clusters.map((c) => <option key={c.id} value={c.code}>{c.name}</option>)}
        </select></Field>
        <Button variant="primary" icon={<I.spark size={15} />} onClick={testPlacement}>{t('find_placement')}</Button>
      </div>
      {placement && <div className="placement-result">
        <div className="placement-pick"><span className="quick-icon qi-1"><I.bolt size={17} /></span>
          <div><small>{t('recommended')}</small><b>{placement.recommended.name} <code>{placement.recommended.cluster}</code></b>
            <span>{fmtCards(placement.recommended.free)} {t('free_cards')} · {placement.recommended.region} · {t(placement.recommended.status)}</span></div></div>
        <div className="table-wrap"><table><thead><tr><th>{t('cluster')}</th><th>{t('status')}</th><th>{t('nodes')}</th><th>{t('free_cards')}</th><th>{t('reason')}</th></tr></thead>
          <tbody>{placement.candidates.map((row) => <tr key={row.cluster}>
            <td><b>{row.name}</b><small className="sub">{row.cluster}</small></td>
            <td><Badge tone={statusTone[row.status] || 'gray'}>{t(row.status)}</Badge></td>
            <td>{row.nodes}</td><td>{fmtCards(row.free)} / {row.total}</td>
            <td>{row.eligible ? <span className="ok-text"><I.check size={13} />{row.reason}</span> : <span className="muted-text">{row.reason}</span>}</td>
          </tr>)}</tbody></table></div>
      </div>}
    </Card>

    <Modal open={register} onClose={() => setRegister(false)} title={t('register_cluster')} subtitle={t('register_cluster_hint')} wide>
      <div className="mode-switch">
        <button className={!advanced ? 'active' : ''} onClick={() => setAdvanced(false)}><I.spark size={15} />{t('simple_mode')}</button>
        <button className={advanced ? 'active' : ''} onClick={() => setAdvanced(true)}><I.code size={15} />{t('advanced_mode')}</button>
      </div>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. Shanghai Inference" /></Field>
        <Field label={t('cluster_code')} hint={t('cluster_code_hint')}><input value={form.code} onChange={(e) => set('code', e.target.value)} placeholder="e.g. sha" /></Field>
        <Field label={t('provider')}><select value={form.provider} onChange={(e) => set('provider', e.target.value)}>{PROVIDERS.map((p) => <option key={p}>{p}</option>)}</select></Field>
        <Field label={t('region')}><input value={form.region} onChange={(e) => set('region', e.target.value)} /></Field>
        <Field label={t('api_endpoint')} required><input value={form.endpoint} onChange={(e) => set('endpoint', e.target.value)} placeholder="https://k8s.example.com:6443" /></Field>
        <Field label={t('role')}><select value={form.role} onChange={(e) => set('role', e.target.value)}>{ROLES.map((r) => <option key={r} value={r}>{t(r)}</option>)}</select></Field>
      </div>
      {advanced && <div className="advanced-box">
        <div className="form-grid">
          <Field label={t('control_plane_replicas')} hint={t('ha_hint')}><input type="number" min="1" max="9" value={form.replicas} onChange={(e) => set('replicas', e.target.value)} /></Field>
          <Field label={t('database')}><select value={form.database} onChange={(e) => set('database', e.target.value)}><option value="postgres">PostgreSQL</option><option value="sqlite">SQLite</option></select></Field>
        </div>
        <Field label={t('kubeconfig')} hint={t('kubeconfig_hint')}><textarea value={form.kubeconfig} onChange={(e) => set('kubeconfig', e.target.value)} placeholder="apiVersion: v1&#10;kind: Config&#10;clusters: …" /></Field>
        <Field label={t('kubeconfig_path')} hint={t('optional')}><input value={form.kubeconfig_path} onChange={(e) => set('kubeconfig_path', e.target.value)} placeholder="/etc/orbit/kubeconfigs/sha.yaml" /></Field>
      </div>}
      <div className="form-grid mt">
        <Field label={t('notes')}><input value={form.notes} onChange={(e) => set('notes', e.target.value)} placeholder={t('optional')} /></Field>
        <label className="check-line"><input type="checkbox" checked={form.is_default} onChange={(e) => set('is_default', e.target.checked)} />
          <span>{t('set_default')}</span></label>
      </div>
      <div className="note-inline"><I.shield size={14} /><span>{t('kubeconfig_security')}</span></div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setRegister(false)}>{t('close')}</Button>
        <Button variant="primary" disabled={busy} onClick={createCluster}>{t('register')}</Button></div>
    </Modal>

    <Modal open={!!detail} onClose={() => setDetail(null)} title={detail ? `${detail.name} · ${detail.code}` : ''}
      subtitle={detail?.endpoint} wide>
      {detail && <>
        <div className="detail-toolbar">
          <Badge tone={statusTone[detail.status] || 'gray'}>{t(detail.status)}</Badge>
          <Badge tone="gray">{detail.provider}</Badge>
          <Badge tone="gray">{detail.region}</Badge>
          <span className="detail-latency"><I.activity size={14} />{detail.latency_ms || '—'} ms</span>
          <div className="spacer" />
          {manage && <Button size="sm" variant="soft" onClick={() => probe(detail.id)}>{t('probe')}</Button>}
          {manage && <Button size="sm" variant="soft" icon={<I.sync size={14} />} onClick={() => sync(detail.id)}>{t('sync_now')}</Button>}
          {manage && detail.role !== 'management' && !detail.is_default &&
            <Button size="sm" variant="danger" onClick={removeCluster}>{t('delete_cluster')}</Button>}
        </div>
        <div className="mode-switch detail-tabs">
          {tabs.map(([key, label]) =>
            <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{label}</button>)}
        </div>

        {tab === 'overview' && <div className="detail-grid">
          {[['api_endpoint', detail.endpoint], ['version', detail.version], ['role', t(detail.role)],
            ['region', detail.region], ['last_probe', detail.last_probe], ['latency', `${detail.latency_ms || '—'} ms`],
            ['nodes', `${detail.ready_nodes}/${detail.node_count}`], ['gpu_cards', detail.gpu_count],
            ['control_plane_replicas', detail.control_plane?.replicas ?? 1],
            ['database', detail.control_plane?.database || 'sqlite'],
            ['kubeconfig', detail.kubeconfig_source],
            ['components', `${detail.components_ready}/${detail.components_total}`]].map(([label, value]) =>
            <div key={label}><small>{t(label)}</small><b>{value || '—'}</b></div>)}
        </div>}
        {tab === 'overview' && <div className="detail-block">
          <h4>{t('labels')}</h4>
          <div className="label-cell">{Object.entries(detail.labels || {}).map(([key, value]) =>
            <code key={key}>{key}={String(value)}</code>)}</div>
          <h4>{t('recent_activity')}</h4>
          <div className="timeline">{(detail.recent_events || []).map((event) => <div className="timeline-item" key={event.id}>
            <span className={`dot dot-${event.level === 'warning' ? 'amber' : 'blue'}`} />
            <div><p>{event.message}</p><small>{event.source} · {String(event.ts).slice(5, 16).replace('T', ' ')}</small></div>
          </div>)}{(!detail.recent_events || !detail.recent_events.length) && <p className="muted-text">{t('no_data')}</p>}</div>
        </div>}

        {tab === 'nodes' && <div className="detail-block">
          <div className="detail-block-head"><h4>{t('nodes')} · {detail.node_count}</h4>
            {canNodes && <Button size="sm" variant="soft" icon={<I.plus size={13} />} onClick={() => setNodeOpen(true)}>{t('register_node')}</Button>}</div>
          <div className="table-wrap"><table><thead><tr><th>{t('name')}</th><th>{t('status')}</th><th>{t('role')}</th><th>{t('cpu_memory')}</th><th>{t('accelerator')}</th><th>{t('actions')}</th></tr></thead>
            <tbody>{(detail.nodes || []).map((node) => <tr key={node.id}>
              <td><b>{node.name}</b><small className="sub">{node.ip || '—'} · {node.zone} · {node.kubelet_version}</small></td>
              <td><Badge tone={node.status === 'ready' ? 'green' : node.status === 'notready' ? 'red' : 'amber'}>{t(node.status)}</Badge></td>
              <td><Badge tone="gray">{t(node.role)}</Badge></td>
              <td>{node.cpu} vCPU · {node.memory_gb} GiB</td>
              <td>{(node.cards || []).map((card) => `${card.vendor} ${card.model} ×${card.count}`).join(', ') || '—'}</td>
              <td>{canNodes ? <div className="row-actions">
                {node.unschedulable
                  ? <Button size="sm" variant="ghost" onClick={() => nodeAction(node.id, 'uncordon')}>{t('uncordon')}</Button>
                  : <Button size="sm" variant="ghost" onClick={() => nodeAction(node.id, 'cordon')}>{t('cordon')}</Button>}
                {!node.unschedulable && <Button size="sm" variant="ghost" onClick={() => nodeAction(node.id, 'drain')}>{t('drain')}</Button>}
                <Button size="sm" variant="danger" onClick={() => nodeAction(node.id, 'remove')}>{t('remove')}</Button>
              </div> : '—'}</td>
            </tr>)}</tbody></table></div>
        </div>}

        {tab === 'components' && <div className="detail-block">
          <div className="detail-block-head"><h4>{t('component_matrix')}</h4><span className="muted-text">{detail.components_ready}/{detail.components_total} {t('components_ready')}</span></div>
          <div className="component-grid">{(detail.components || []).map((comp) => <div className="component-row" key={comp.key}>
            <span className={`component-mark layer-${comp.layer}`}><I.box size={15} /></span>
            <div className="component-name"><b>{comp.name}{comp.required && <span className="req-tag">{t('required_short')}</span>}</b><small title={comp.detail}>{comp.detail}</small></div>
            <code>{comp.namespace}</code><span>{comp.version}</span>
            <Badge tone={compTone[comp.status] || 'gray'}>{t(comp.status)}</Badge>
            {manage && <div className="row-actions">
              <Button size="sm" variant={comp.status === 'installed' ? 'ghost' : 'soft'}
                disabled={comp.status === 'installing' || comp.status === 'uninstalling'}
                onClick={() => component(comp.key, 'install')}>{comp.status === 'installed' ? t('reinstall') : t('install')}</Button>
              {!comp.required && comp.status !== 'missing' &&
                <Button size="sm" variant="ghost" onClick={() => component(comp.key, 'uninstall')}>{t('uninstall')}</Button>}
            </div>}
          </div>)}</div>
        </div>}

        {tab === 'join' && <div className="detail-block">
          <div className="detail-block-head"><h4>{t('join_command')}</h4>
            <Button size="sm" variant="soft" icon={<I.copy size={13} />} onClick={() => copy(join?.command)}>{t('copy')}</Button></div>
          <pre className="code-block small">{join?.command || t('loading')}</pre>
          <pre className="code-block small">{join?.label_command || ''}</pre>
          <ol className="step-list">{(join?.steps || []).map((step, index) => <li key={index}>{step}</li>)}</ol>
          <div className="note-inline"><I.warning size={14} /><span>{join?.note || ''}</span></div>
          {canNodes && <div className="detail-block-head mt"><h4>{t('register_node')}</h4>
            <div className="row-actions"><span className="muted-text">{t('demo_node_hint')}</span>
              <Button size="sm" variant="soft" icon={<I.plus size={13} />} onClick={() => setNodeOpen(true)}>{t('register_node')}</Button></div></div>}
        </div>}

        {tab === 'bundle' && <div className="detail-block">
          <div className="detail-block-head"><h4>{t('agent_bundle')}</h4>
            <div className="row-actions"><Button size="sm" variant="soft" icon={<I.copy size={13} />} onClick={() => copy(bundle?.manifest)}>{t('copy')}</Button>
              {!bundle && <Button size="sm" variant="soft" onClick={showBundle}>{t('load')}</Button>}</div></div>
          {bundle?.note && <div className="note-inline"><I.warning size={14} /><span>{bundle.note}</span></div>}
          <pre className="code-block small">{bundle?.manifest || t('loading')}</pre>
          <div className="command-list">{(bundle?.commands || []).map((command, index) => <div key={index}>
            <code>{command}</code><button className="icon-btn" onClick={() => copy(command)}><I.copy size={13} /></button></div>)}</div>
        </div>}
      </>}
    </Modal>

    <Modal open={nodeOpen} onClose={() => setNodeOpen(false)} title={t('register_node')} subtitle={t('register_node_hint')}>
      <div className="form-grid">
        <Field label={t('name')} required><input value={nodeForm.name} onChange={(e) => setNode('name', e.target.value)} placeholder="gpu-node-12" /></Field>
        <Field label="IP"><input value={nodeForm.ip} onChange={(e) => setNode('ip', e.target.value)} placeholder="10.40.0.44" /></Field>
        <Field label={t('role')}><select value={nodeForm.role} onChange={(e) => setNode('role', e.target.value)}><option value="worker">worker</option><option value="control-plane">control-plane</option></select></Field>
        <Field label={t('zone')}><input value={nodeForm.zone} onChange={(e) => setNode('zone', e.target.value)} /></Field>
        <Field label={t('cpu')}><input type="number" value={nodeForm.cpu} onChange={(e) => setNode('cpu', e.target.value)} /></Field>
        <Field label={t('memory_gb')}><input type="number" value={nodeForm.memory_gb} onChange={(e) => setNode('memory_gb', e.target.value)} /></Field>
        <Field label={t('vendor')}><select value={nodeForm.gpu_vendor} onChange={(e) => setNode('gpu_vendor', e.target.value)}>{['NVIDIA', 'AMD', 'Ascend', 'Hygon', 'Cambricon', 'MetaX', 'Moore Threads'].map((v) => <option key={v}>{v}</option>)}</select></Field>
        <Field label={t('gpu_model')}><input value={nodeForm.gpu_model} onChange={(e) => setNode('gpu_model', e.target.value)} /></Field>
        <Field label={t('gpu_count')}><input type="number" min="0" max="16" value={nodeForm.gpu_count} onChange={(e) => setNode('gpu_count', e.target.value)} /></Field>
      </div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setNodeOpen(false)}>{t('close')}</Button>
        <Button variant="primary" onClick={addNode}>{t('register')}</Button></div>
    </Modal>

    <Modal open={!!plane} onClose={() => setPlane(null)} title={t('control_plane_bundle')} subtitle={t('control_plane_hint')} wide>
      <div className="command-list">{(plane?.commands || []).map((command, index) => <div key={index}>
        <code>{command}</code><button className="icon-btn" onClick={() => copy(command)}><I.copy size={13} /></button></div>)}</div>
      <div className="note-inline"><I.shield size={14} /><span>{(plane?.notes || []).join(' · ')}</span></div>
      <pre className="code-block small">{plane?.manifest || ''}</pre>
      <div className="modal-foot"><Button variant="soft" onClick={() => setPlane(null)}>{t('close')}</Button>
        <Button variant="primary" icon={<I.copy size={14} />} onClick={() => copy(plane?.manifest)}>{t('copy')}</Button></div>
    </Modal>
  </div>
}
