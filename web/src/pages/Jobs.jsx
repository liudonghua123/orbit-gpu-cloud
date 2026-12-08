import { useState } from 'react'
import { post } from '../api'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, Progress, fmtNumber, fmtCards } from '../ui'
import { cardCost, gpuTypes, shortProfile, sliceOptions } from '../slices'

const statusTone = { running: 'blue', queued: 'amber', succeeded: 'green', failed: 'red', cancelled: 'gray' }
const blank = { name: '', kind: 'training', project: 'p-001', cluster: '', gpu_type: 'NVIDIA A100 80GB', gpu_count: 2, profile: '', framework: 'PyTorch', script: '', advancedText: '' }

export default function Jobs({ data, refresh, toast }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(blank)
  const [advanced, setAdvanced] = useState(false)
  const [busy, setBusy] = useState(false)
  const set = (key, value) => setForm((p) => ({ ...p, [key]: value }))

  async function create() {
    if (!form.name.trim()) return toast('Name is required', 'error')
    setBusy(true)
    try {
      let advancedObj = {}
      if (advanced && form.advancedText.trim()) advancedObj = JSON.parse(form.advancedText)
      await post('/jobs', { ...form, gpu_count: Number(form.gpu_count), profile: form.profile || null, advanced: advancedObj })
      toast(t('create_done')); setOpen(false); setForm(blank); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function act(id, action) {
    try { await post(`/jobs/${id}/${action}`); toast(t('action_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  function remove(job) {
    if (!window.confirm(`${t('delete')} ${job.name}?`)) return
    act(job.id, 'delete')
  }

  return <div className="page">
    <div className="page-head"><div><h1>{t('jobs')}</h1><p>{t('desc_jobs')}</p></div>
      <div className="page-actions"><Button variant="primary" icon={<I.plus size={16} />} onClick={() => setOpen(true)}>{t('new_job')}</Button></div></div>

    <div className="mini-stats">
      {['running', 'queued', 'succeeded', 'failed'].map((status) => <div key={status} className="mini-stat">
        <Badge tone={statusTone[status]}>{t(status)}</Badge><b>{(data.jobs || []).filter((j) => j.status === status).length}</b>
      </div>)}
    </div>

    <Card pad={false} title={t('workload_queue')} subtitle={t('Submit once, the platform selects queue, scheduler and device type')}>
      <div className="table-wrap"><table><thead><tr><th>{t('name')}</th><th>{t('type')}</th><th>{t('cluster')}</th><th>{t('queue')}</th><th>{t('gpu_type')}</th><th>{t('framework')}</th><th>{t('progress')}</th><th>{t('status')}</th><th>{t('actions')}</th></tr></thead>
        <tbody>{(data.jobs || []).map((job) => <tr key={job.id}>
          <td><b>{job.name}</b><small className="sub">{job.id}</small></td>
          <td><Badge tone="purple">{t(job.kind)}</Badge></td>
          <td><Badge tone="blue">{job.detail?.cluster || '—'}</Badge></td><td><code>{job.queue}</code></td>
          <td>{job.gpu_type} ×{job.gpu_count}{job.profile && <> <Badge tone="purple">{shortProfile(data, job.gpu_type, job.profile)}</Badge></>}</td><td>{job.detail?.framework || '—'}</td>
          <td className="cell-progress"><Progress value={job.progress} tone={job.status === 'failed' ? 'red' : job.status === 'succeeded' ? 'green' : 'blue'} /></td>
          <td><Badge tone={statusTone[job.status] || 'gray'}>{t(job.status) || job.status}</Badge></td>
          <td><div className="row-actions">
            {job.status === 'running' || job.status === 'queued'
              ? <Button size="sm" variant="soft" onClick={() => act(job.id, 'cancel')}>{t('cancel')}</Button>
              : <Button size="sm" variant="soft" onClick={() => act(job.id, 'retry')}>{t('retry')}</Button>}
            <Button size="sm" variant="danger" onClick={() => remove(job)}>{t('delete')}</Button>
          </div></td>
        </tr>)}</tbody></table></div>
    </Card>

    <Modal open={open} onClose={() => setOpen(false)} title={t('new_job')} subtitle={t('Volcano Job manifest is generated automatically')}>
      <div className="mode-switch">
        <button className={!advanced ? 'active' : ''} onClick={() => setAdvanced(false)}><I.spark size={15} />{t('simple_mode')}</button>
        <button className={advanced ? 'active' : ''} onClick={() => setAdvanced(true)}><I.code size={15} />{t('advanced_mode')}</button>
      </div>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. sft-qwen3-7b" /></Field>
        <Field label={t('type')}><select value={form.kind} onChange={(e) => set('kind', e.target.value)}><option value="training">Training</option><option value="finetune">Fine-tuning</option></select></Field>
        <Field label={t('project')}><select value={form.project} onChange={(e) => set('project', e.target.value)}>{(data.dashboard?.projects || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        <Field label={t('target_cluster')} hint={t('auto_place_hint')}><select value={form.cluster} onChange={(e) => set('cluster', e.target.value)}>
          <option value="">{t('auto_place')}</option>
          {(data.clusters || []).map((c) => <option key={c.id} value={c.code}>{c.name} · {fmtCards(c.gpu_free)} {t('free_cards')}</option>)}
        </select></Field>
        <Field label={t('gpu_type')}><select value={form.gpu_type} onChange={(e) => { set('gpu_type', e.target.value); set('profile', '') }}>{gpuTypes(data).map((r) => <option key={r.name} value={r.name}>{r.name} · {fmtNumber(r.free)} {t('free_cards')}</option>)}</select></Field>
        <Field label={t('gpu_count')}><input type="number" min="1" value={form.gpu_count} onChange={(e) => set('gpu_count', e.target.value)} /></Field>
        <Field label={t('gpu_profile')} hint={`${cardCost(data, form.gpu_type, form.profile, Number(form.gpu_count || 0))} ${t('cards_equiv')}`}>
          <select value={form.profile || ''} onChange={(e) => set('profile', e.target.value)}>
            {sliceOptions(data, form.gpu_type, t).map((option) => <option key={option.value || 'full'} value={option.value}>{option.label}</option>)}
          </select>
        </Field>
        <Field label={t('framework')}><select value={form.framework} onChange={(e) => set('framework', e.target.value)}>{['PyTorch', 'DeepSpeed', 'Megatron-LM', 'MindSpore', 'Jax'].map((f) => <option key={f}>{f}</option>)}</select></Field>
        <Field label={t('Script')} hint={t('optional')}><input value={form.script} onChange={(e) => set('script', e.target.value)} placeholder="train.py" /></Field>
      </div>
      {advanced && <div className="advanced-box"><p>{t('advanced_hint')}</p>
        <textarea value={form.advancedText} onChange={(e) => set('advancedText', e.target.value)} placeholder={'{\n  "priorityClass": "gpu-high",\n  "nodeSelector": {"accelerator": "ascend"},\n  "backoffLimit": 2\n}'} /></div>}
      <div className="modal-foot"><Button variant="soft" onClick={() => setOpen(false)}>{t('close')}</Button><Button variant="primary" disabled={busy} onClick={create}>{t('submit')}</Button></div>
    </Modal>
  </div>
}
