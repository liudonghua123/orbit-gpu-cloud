import { useState } from 'react'
import { post } from '../api'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, fmtNumber, fmtCards } from '../ui'
import { cardCost, gpuTypes, shortProfile, sliceOptions } from '../slices'

const blank = { name: '', model: 'Qwen3-8B', engine: 'vLLM', gpu_type: 'NVIDIA L4', replicas: 1, profile: '', project: 'p-001', cluster: '' }
const engines = ['vLLM', 'SGLang', 'TensorRT-LLM', 'MindIE', 'llama.cpp']

export default function Inference({ data, refresh, toast }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(blank)
  const [busy, setBusy] = useState(false)
  const set = (key, value) => setForm((p) => ({ ...p, [key]: value }))

  async function create() {
    if (!form.name.trim()) return toast('Name is required', 'error')
    setBusy(true)
    try {
      await post('/services', { ...form, replicas: Number(form.replicas), profile: form.profile || null })
      toast(t('create_done')); setOpen(false); setForm(blank); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function act(id, action) {
    try { await post(`/services/${id}/${action}`); toast(t('action_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  function confirmDelete(svc) {
    if (!window.confirm(`${t('delete')} ${svc.name}?`)) return
    act(svc.id, 'delete')
  }

  const available = (data.resources || [])
    .filter((row) => row.name === form.gpu_type && (!form.cluster || row.cluster === form.cluster))
    .reduce((total, row) => total + (row.total - Number(row.allocated || 0)), 0)
  const needCards = cardCost(data, form.gpu_type, form.profile, Number(form.replicas || 1))
  const short = available + 1e-6 < needCards

  return <div className="page">
    <div className="page-head"><div><h1>{t('inference')}</h1><p>{t('desc_inference')}</p></div>
      <div className="page-actions"><Button variant="primary" icon={<I.plus size={16} />} onClick={() => setOpen(true)}>{t('new_service')}</Button></div></div>

    <div className="service-grid">{(data.services || []).map((svc) => <Card key={svc.id} className="service-card" pad={false}>
      <div className="service-head"><span className="service-mark"><I.router size={20} /></span>
        <div><h3>{svc.name}</h3><small>{svc.model}</small></div>
        <Badge tone={svc.status === 'healthy' ? 'green' : svc.status === 'degraded' ? 'amber' : 'gray'}>{t(svc.status) || svc.status}</Badge></div>
      <div className="service-meta">
        <span><small>{t('engine')}</small><b>{svc.engine}</b></span>
        <span><small>{t('gpu_type')}</small><b>{svc.gpu_type}</b></span>
        <span><small>{t('cluster')}</small><b>{svc.cluster || '—'}</b></span>
        <span><small>{t('replicas')}</small><b>{svc.replicas}{svc.profile ? ` × ${shortProfile(data, svc.gpu_type, svc.profile)}` : ''}</b></span>
        <span><small>{t('qps')}</small><b>{svc.qps}</b></span>
      </div>
      <div className="service-endpoint"><I.external size={14} /><code>{svc.endpoint}</code></div>
      <div className="service-foot"><span>{t('tokens')} <b>{fmtNumber(svc.tokens_24h)}</b></span><div className="spacer" />
        <Button size="sm" variant="soft" onClick={() => act(svc.id, 'scale-down')}>{t('scale_down')}</Button>
        <Button size="sm" variant="soft" onClick={() => act(svc.id, 'scale-up')}>{t('scale_up')}</Button>
        <Button size="sm" variant="ghost" onClick={() => act(svc.id, 'restart')}>{t('restart')}</Button>
        <Button size="sm" variant="danger" onClick={() => confirmDelete(svc)}>{t('delete')}</Button>
      </div>
    </Card>)}</div>

    <Card title="OpenAI-compatible API" subtitle={t('Drop-in endpoint for existing applications')} className="mt">
      <pre className="code-block small">{'curl https://api.orbit.local/v1/chat/completions \\\n  -H "Authorization: Bearer $API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"qwen3-72b","messages":[{"role":"user","content":"Hello"}]}\''}</pre>
    </Card>

    <Modal open={open} onClose={() => setOpen(false)} title={t('new_service')} subtitle={t('GPUStack auto-selects the best backend version')}>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. qwen3-14b" /></Field>
        <Field label={t('model')}><input value={form.model} onChange={(e) => set('model', e.target.value)} /></Field>
        <Field label={t('engine')}><select value={form.engine} onChange={(e) => set('engine', e.target.value)}>{engines.map((e) => <option key={e}>{e}</option>)}</select></Field>
        <Field label={t('gpu_type')} hint={`${fmtNumber(available)} ${t('free_cards')}`}><select value={form.gpu_type} onChange={(e) => { set('gpu_type', e.target.value); set('profile', '') }}>{gpuTypes(data).map((r) => <option key={r.name} value={r.name}>{r.name}</option>)}</select></Field>
        <Field label={t('gpu_profile')} hint={`${needCards} ${t('cards_equiv')}`}>
          <select value={form.profile || ''} onChange={(e) => set('profile', e.target.value)}>
            {sliceOptions(data, form.gpu_type, t).map((option) => <option key={option.value || 'full'} value={option.value}>{option.label}</option>)}
          </select>
        </Field>
        <Field label={t('replicas')}><input type="number" min="1" max="32" value={form.replicas} onChange={(e) => set('replicas', e.target.value)} /></Field>
        <Field label={t('project')}><select value={form.project} onChange={(e) => set('project', e.target.value)}>{(data.dashboard?.projects || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        <Field label={t('target_cluster')} hint={t('auto_place_hint')}><select value={form.cluster} onChange={(e) => set('cluster', e.target.value)}>
          <option value="">{t('auto_place')}</option>
          {(data.clusters || []).map((c) => <option key={c.id} value={c.code}>{c.name} · {fmtCards(c.gpu_free)} {t('free_cards')}</option>)}
        </select></Field>
      </div>
      {short && <div className="note-inline warn"><I.warning size={14} /><span>{t('capacity_short')}</span></div>}
      <div className="modal-foot"><Button variant="soft" onClick={() => setOpen(false)}>{t('close')}</Button><Button variant="primary" disabled={busy || short} onClick={create}>{t('submit')}</Button></div>
    </Modal>
  </div>
}
