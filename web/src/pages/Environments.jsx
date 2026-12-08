import { useEffect, useState } from 'react'
import { api, get, post } from '../api'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, fmtMoney, fmtNumber, fmtCards } from '../ui'
import { cardCost, gpuTypes, profileLabel, shortProfile, sliceOptions } from '../slices'

const KINDS = [
  { key: 'dev', icon: I.terminal, tone: 'blue' },
  { key: 'training', icon: I.cpu, tone: 'teal' },
  { key: 'finetune', icon: I.spark, tone: 'purple' },
  { key: 'inference', icon: I.router, tone: 'amber' },
]

// "NVIDIA A100 80GB" -> "NVIDIA A100" so the model stays visible next to the card count.
const shortGpu = (name = '') => name.replace(/\s*\d+\s?(GB|MB)$/i, '').trim() || name

const defaultForm = (kind) => ({
  name: '', kind, project: 'p-001', cluster: '', gpu_type: 'NVIDIA A100 80GB', gpu_count: 1,
  gpu_memory_mb: 8192, profile: '', image: '', command: '', advancedText: '',
})

export default function Environments({ data, refresh, toast, initialKind, onKindConsumed }) {
  const { t } = useI18n()
  const [kind, setKind] = useState('')
  const [modal, setModal] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  const [form, setForm] = useState(defaultForm('dev'))
  const [busy, setBusy] = useState(false)
  const [manifest, setManifest] = useState(null)

  useEffect(() => {
    if (initialKind) { setModal(true); setForm(defaultForm(initialKind)); onKindConsumed?.() }
  }, [initialKind])

  const rows = (data.envs || []).filter((row) => !kind || row.kind === kind)
  const set = (key, value) => setForm((prev) => ({ ...prev, [key]: value }))
  const price = data.prices || []

  async function create() {
    if (!form.name.trim()) { toast('Name is required', 'error'); return }
    setBusy(true)
    try {
      let advancedObj = {}
      if (advanced && form.advancedText.trim()) advancedObj = JSON.parse(form.advancedText)
      await post('/environments', {
        ...form, gpu_count: Number(form.gpu_count), gpu_memory_mb: Number(form.gpu_memory_mb || 0),
        profile: form.profile || null, advanced: advancedObj,
      })
      toast(t('create_done')); setModal(false); setForm(defaultForm(form.kind)); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function act(id, action) {
    try { await post(`/environments/${id}/${action}`); toast(`${action} ${t('action_done')}`); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  function remove(env) {
    if (!window.confirm(`${t('delete')} ${env.name}?`)) return
    act(env.id, 'delete')
  }

  async function showManifest(id) {
    try { const result = await get(`/environments/${id}/manifest`); setManifest(result.yaml) }
    catch (error) { toast(error.message, 'error') }
  }

  const projected = price.find((p) => p.gpu_type === form.gpu_type)?.unit_price || 5
  const sliceChoices = sliceOptions(data, form.gpu_type, t)
  const selectedSlice = sliceChoices.find((option) => option.value === (form.profile || ''))
  const cardEquivalents = cardCost(data, form.gpu_type, form.profile, Number(form.gpu_count || 0))

  return <div className="page">
    <div className="page-head"><div><h1>{t('environments')}</h1><p>{t('desc_environments')}</p></div>
      <div className="page-actions"><Button variant="primary" icon={<I.plus size={16} />} onClick={() => { setForm(defaultForm('dev')); setModal(true) }}>{t('new_environment')}</Button></div></div>

    <div className="kind-tabs">
      <button className={!kind ? 'active' : ''} onClick={() => setKind('')}>{t('all')} <span>{data.envs?.length || 0}</span></button>
      {KINDS.map(({ key, icon: Icon, tone }) => <button key={key} className={kind === key ? 'active' : ''} onClick={() => setKind(key)}>
        <Icon size={15} /> {t(key)} <span>{(data.envs || []).filter((e) => e.kind === key).length}</span>
      </button>)}
    </div>

    <div className="env-grid">{rows.map((env) => {
      const meta = KINDS.find((k) => k.key === env.kind) || KINDS[0]
      const Icon = meta.icon
      return <Card key={env.id} className="env-card" pad={false}>
        <div className="env-card-head"><span className={`kind-icon k-${meta.tone}`}><Icon size={18} /></span>
          <div><h3>{env.name}</h3><small>{env.project} · {env.gpu_type}</small></div>
          <Badge tone={env.status === 'running' ? 'green' : env.status === 'stopped' ? 'gray' : 'amber'}>{t(env.status) || env.status}</Badge></div>
        <div className="env-card-body">
          <div className="env-line"><span>{t('gpu_count')}</span><b>{env.gpu_count} × {shortGpu(env.gpu_type)}
            {env.profile && <Badge tone="purple">{shortProfile(data, env.gpu_type, env.profile)}</Badge>}</b></div>
          <div className="env-line"><span>{t('cluster')}</span><b><Badge tone="blue">{env.config?.cluster || env.cluster_id || '—'}</Badge></b></div>
          {env.gpu_memory_mb > 0 && <div className="env-line"><span>{t('gpu_memory_mb')}</span><b>{fmtMoney(env.gpu_memory_mb, '')} MB</b></div>}
          <div className="env-line"><span>{t('image')}</span><code title={env.image}>{env.image.split('/').pop()}</code></div>
          <div className="env-line"><span>{t('endpoint')}</span>{env.endpoint ? <a href={env.endpoint} target="_blank" rel="noreferrer">{env.endpoint.replace('https://', '')} <I.external size={12} /></a> : <b>—</b>}</div>
        </div>
        <div className="env-card-foot">
          <Button size="sm" variant="soft" icon={<I.code size={14} />} onClick={() => showManifest(env.id)}>{t('view_manifest')}</Button>
          <div className="spacer" />
          {env.status === 'running'
            ? <Button size="sm" variant="soft" icon={<I.stop size={14} />} onClick={() => act(env.id, 'stop')}>{t('stop')}</Button>
            : <Button size="sm" variant="primary" icon={<I.play size={14} />} onClick={() => act(env.id, 'start')}>{t('start')}</Button>}
          <Button size="sm" variant="danger" icon={<I.trash size={14} />} onClick={() => remove(env)} title={t('delete')} />
        </div>
      </Card>
    })}</div>

    <Modal open={modal} onClose={() => setModal(false)} title={t('new_environment')} subtitle={t('Defaults are applied from platform conventions')} wide>
      <div className="mode-switch">
        <button className={!advanced ? 'active' : ''} onClick={() => setAdvanced(false)}><I.spark size={15} />{t('simple_mode')}</button>
        <button className={advanced ? 'active' : ''} onClick={() => setAdvanced(true)}><I.code size={15} />{t('advanced_mode')}</button>
      </div>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. qwen-sft-dev" /></Field>
        <Field label={t('type')}><select value={form.kind} onChange={(e) => set('kind', e.target.value)}>{KINDS.map((k) => <option key={k.key} value={k.key}>{t(k.key)}</option>)}</select></Field>
        <Field label={t('project')}><select value={form.project} onChange={(e) => set('project', e.target.value)}>{(data.dashboard?.projects || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        <Field label={t('target_cluster')} hint={t('auto_place_hint')}><select value={form.cluster} onChange={(e) => set('cluster', e.target.value)}>
          <option value="">{t('auto_place')}</option>
          {(data.clusters || []).map((c) => <option key={c.id} value={c.code}>{c.name} · {fmtCards(c.gpu_free)} {t('free_cards')}</option>)}
        </select></Field>
        <Field label={t('gpu_type')}><select value={form.gpu_type} onChange={(e) => { set('gpu_type', e.target.value); set('profile', ''); set('gpu_memory_mb', e.target.value ? 8192 : 0) }}>{gpuTypes(data).map((r) => <option key={r.name} value={r.name}>{r.name} · {fmtNumber(r.free)} {t('free_cards')}</option>)}</select></Field>
        <Field label={t('gpu_count')}><input type="number" min="0" max="64" value={form.gpu_count} onChange={(e) => set('gpu_count', e.target.value)} /></Field>
        <Field label={t('gpu_profile')} hint={selectedSlice && selectedSlice.value ? `${Math.round(selectedSlice.fraction * 100)}% · ${selectedSlice.memory_gb} GB` : t('whole_card_hint')}>
          <select value={form.profile || ''} onChange={(e) => { set('profile', e.target.value); const choice = sliceChoices.find((o) => o.value === e.target.value); if (choice && choice.memory_gb) set('gpu_memory_mb', Math.round(choice.memory_gb * 1024)) }}>
            {sliceChoices.map((option) => <option key={option.value || 'full'} value={option.value}>{option.label}</option>)}
          </select>
        </Field>
        <Field label={t('image')} hint={t('optional')}><input value={form.image} onChange={(e) => set('image', e.target.value)} placeholder="auto from convention" /></Field>
        <Field label={t('command')} hint={t('optional')}><input value={form.command} onChange={(e) => set('command', e.target.value)} placeholder="python train.py" /></Field>
      </div>
      {advanced && <div className="advanced-box">
        <p>{t('advanced_hint')}</p>
        <textarea value={form.advancedText} onChange={(e) => set('advancedText', e.target.value)}
          placeholder={'{\n  "schedulerName": "volcano",\n  "nodeSelector": {"accelerator": "nvidia"},\n  "priorityClass": "gpu-high"\n}'} />
      </div>}
      <div className="estimate-line"><I.wallet size={16} /><span>{t('estimated_cost')}</span>
        <b>{fmtMoney(projected * cardEquivalents, 'CNY')} / h</b>
        {form.profile ? <small>{cardEquivalents} {t('cards_equiv')} · {profileLabel(data, form.gpu_type, form.profile)}</small> : null}</div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setModal(false)}>{t('close')}</Button><Button variant="primary" disabled={busy} onClick={create}>{t('submit')}</Button></div>
    </Modal>

    <Modal open={!!manifest} onClose={() => setManifest(null)} title={`${t('manifest')} · YAML`} wide>
      <pre className="code-block">{manifest}</pre>
      <div className="modal-foot"><Button variant="soft" icon={<I.copy size={14} />} onClick={() => navigator.clipboard.writeText(manifest || '').then(() => toast(t('copied')))}>{t('copy')}</Button><Button variant="primary" onClick={() => setManifest(null)}>{t('close')}</Button></div>
    </Modal>
  </div>
}
