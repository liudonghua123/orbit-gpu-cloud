import { useMemo, useState } from 'react'
import { patch, post } from '../api'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, Progress, Stat, fmtNumber } from '../ui'

const EMPTY = { name: '', code: '', owner_id: '', plan_id: '', description: '' }

export default function Tenants({ data, refresh, toast }) {
  const { t } = useI18n()
  const { isPlatformAdmin } = useAuth()
  const tenants = data.tenants || []
  const users = data.users || []
  const plans = data.plans || []
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY)
  const [allocating, setAllocating] = useState(null)
  const [hours, setHours] = useState('200')
  const [busy, setBusy] = useState(false)

  const kpis = useMemo(() => ({
    total: tenants.length,
    active: tenants.filter((item) => item.status === 'active').length,
    quota: tenants.reduce((sum, item) => sum + (item.quota_hours || 0), 0),
    balance: tenants.reduce((sum, item) => sum + (item.balance_hours || 0), 0),
  }), [tenants])

  function openEdit(tenant) {
    setForm(tenant ? { ...tenant } : { ...EMPTY, plan_id: plans[0]?.id || '' })
    setEditing(tenant || {})
  }

  async function save() {
    setBusy(true)
    try {
      if (editing?.id) await patch(`/tenants/${editing.id}`, form)
      else await post('/tenants', form)
      toast(t('settings_saved')); setEditing(null); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function allocate() {
    setBusy(true)
    try {
      await post('/billing/allocate', {
        owner_type: 'tenant', owner_id: allocating.id, tenant_id: allocating.id,
        hours: Number(hours), note: 'Platform quota grant',
      })
      toast(t('create_done')); setAllocating(null); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  return <div className="page">
    <div className="page-head"><div><h1>{t('tenants')}</h1><p>{t('desc_tenants')}</p></div>
      <div className="page-actions">{isPlatformAdmin && <Button variant="primary" icon={<I.plus size={16} />} onClick={() => openEdit(null)}>{t('new_tenant')}</Button>}</div></div>

    <div className="stat-grid">
      <Stat icon={<I.building />} label={t('tenants')} value={kpis.total} tone="blue" />
      <Stat icon={<I.check />} label={t('active')} value={kpis.active} tone="green" />
      <Stat icon={<I.coin />} label={t('quota')} value={fmtNumber(kpis.quota)} suffix="h" tone="teal" />
      <Stat icon={<I.wallet />} label={t('balance')} value={fmtNumber(kpis.balance)} suffix="h" tone="amber" />
    </div>

    <Card title={t('tenants')} subtitle={t('Quota is allocated by the platform, then delegated by tenant admins')} pad={false}>
      <div className="table-wrap"><table><thead><tr>
        <th>{t('name')}</th><th>Code</th><th>{t('owner_col')}</th><th>{t('subscription')}</th>
        <th>{t('member_count')}</th><th>{t('quota')} / {t('balance')}</th><th>{t('status')}</th><th>{t('actions')}</th>
      </tr></thead><tbody>{tenants.map((tenant) => <tr key={tenant.id}>
        <td><b>{tenant.name}</b><br /><small className="cell-sub">{tenant.id}</small></td>
        <td><code>{tenant.code}</code></td><td>{tenant.owner_name}</td>
        <td><Badge tone="purple">{tenant.plan_name}</Badge></td><td>{tenant.members}</td>
        <td className="cell-progress"><div className="quota-cell"><span>{fmtNumber(tenant.quota_hours)} / {fmtNumber(tenant.balance_hours)} h</span>
          <Progress value={tenant.quota_hours ? (tenant.spent_hours / tenant.quota_hours) * 100 : 0} tone="teal" /></div></td>
        <td><Badge tone={tenant.status === 'active' ? 'green' : 'gray'}>{t(tenant.status) || tenant.status}</Badge></td>
        <td><div className="row-actions">
          {isPlatformAdmin && <Button size="sm" variant="soft" onClick={() => { setAllocating(tenant); setHours('200') }} icon={<I.coin size={14} />}>{t('allocate')}</Button>}
          <Button size="sm" variant="ghost" onClick={() => openEdit(tenant)}>{t('settings')}</Button>
        </div></td>
      </tr>)}</tbody></table></div>
    </Card>

    <Modal open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? `${t('settings')} · ${editing.name}` : t('tenants')}>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name || ''} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label={t('Code')} required><input value={form.code || ''} onChange={(e) => setForm({ ...form, code: e.target.value })} disabled={!!editing?.id} /></Field>
        <Field label={t('owner_col')}><select value={form.owner_id || ''} onChange={(e) => setForm({ ...form, owner_id: e.target.value })}>
          <option value="">—</option>{users.map((u) => <option key={u.id} value={u.id}>{u.display_name} ({u.id})</option>)}
        </select></Field>
        <Field label={t('subscription')}><select value={form.plan_id || ''} onChange={(e) => setForm({ ...form, plan_id: e.target.value })}>
          <option value="">—</option>{plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></Field>
        <Field label={t('description')}><input value={form.description || ''} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
        <Field label={t('status')}><select value={form.status || 'active'} onChange={(e) => setForm({ ...form, status: e.target.value })}>
          <option value="active">{t('active')}</option><option value="suspended">Suspended</option>
        </select></Field>
      </div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setEditing(null)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={save} disabled={busy || !form.name || !form.code}>{t('save')}</Button></div>
    </Modal>

    <Modal open={!!allocating} onClose={() => setAllocating(null)} title={`${t('allocate')} · ${allocating?.name || ''}`}
      subtitle={t('Platform admin grants additional GPU-hours to the tenant wallet')}>
      <Field label={t('hours_to_allocate')}><input type="number" min="1" value={hours} onChange={(e) => setHours(e.target.value)} /></Field>
      <div className="note-inline"><I.shield size={15} /><span>{t('overwrite_hint')}</span></div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setAllocating(null)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={allocate} disabled={busy || Number(hours) <= 0}>{t('allocate')}</Button></div>
    </Modal>
  </div>
}
