import { useState } from 'react'
import { del, post, put } from '../api'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, Stat, fmtMoney, fmtNumber } from '../ui'

const EMPTY = { name: '', code: '', description: '', monthly_hours: 1000, price: 1999, features: [] }

export default function Plans({ data, refresh, toast }) {
  const { t } = useI18n()
  const { can, isPlatformAdmin } = useAuth()
  const plans = data.plans || []
  const subs = data.subscriptions || []
  const tenants = data.tenants || []
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY)
  const [subscribing, setSubscribing] = useState(false)
  const [subForm, setSubForm] = useState({ tenant_id: '', plan_id: '' })
  const [busy, setBusy] = useState(false)

  function openPlan(plan) {
    setForm(plan ? { ...plan, features: [...(plan.features || [])] } : { ...EMPTY })
    setEditing(plan || {})
  }

  async function savePlan() {
    setBusy(true)
    try {
      const payload = { ...form, features: typeof form.features === 'string'
        ? form.features.split('\n').map((s) => s.trim()).filter(Boolean) : form.features }
      if (editing?.id) await put(`/plans/${editing.id}`, payload)
      else await post('/plans', payload)
      toast(t('settings_saved')); setEditing(null); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function removePlan(plan) {
    if (!window.confirm(`Delete plan ${plan.name}?`)) return
    try { await del(`/plans/${plan.id}`); toast(t('action_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  async function subscribe() {
    setBusy(true)
    try { await post('/subscriptions', subForm); toast(t('create_done')); setSubscribing(false); await refresh() }
    catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function cancel(subId) {
    try { await del(`/subscriptions/${subId}`); toast(t('action_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  return <div className="page">
    <div className="page-head"><div><h1>{t('plans')}</h1><p>{t('desc_plans')}</p></div>
      <div className="page-actions">
        {can('billing:manage') && <Button variant="soft" icon={<I.coin size={16} />} onClick={() => { setSubForm({ tenant_id: tenants[0]?.id || '', plan_id: plans[0]?.id || '' }); setSubscribing(true) }}>{t('subscription')}</Button>}
        {isPlatformAdmin && <Button variant="primary" icon={<I.plus size={16} />} onClick={() => openPlan(null)}>{t('plans')}</Button>}
      </div></div>

    <div className="stat-grid">
      <Stat icon={<I.tag />} label={t('plans')} value={plans.length} tone="blue" />
      <Stat icon={<I.building />} label={t('subscription')} value={subs.filter((s) => s.status === 'active').length} tone="teal" />
      <Stat icon={<I.coin />} label={t('monthly_hours')} value={fmtNumber(plans.reduce((sum, p) => sum + Math.max(0, p.monthly_hours), 0))} suffix="h" tone="purple" />
      <Stat icon={<I.wallet />} label={t('MRR')} value={fmtMoney(subs.filter((s) => s.status === 'active').reduce((sum, s) => {
        const plan = plans.find((p) => p.id === s.plan_id); return sum + (plan?.price || 0)
      }, 0))} tone="amber" />
    </div>

    <div className="plan-grid">{plans.map((plan, index) => <div className={`plan-card ${index === 1 ? 'featured' : ''}`} key={plan.id}>
      <div className="plan-card-head"><span className="plan-icon"><I.tag size={18} /></span>
        <div><h3>{plan.name}</h3><small>{plan.code}</small></div>
        {index === 1 && <Badge tone="blue">Popular</Badge>}</div>
      <p>{plan.description}</p>
      <div className="plan-price"><b>{fmtMoney(plan.price, plan.currency)}</b><span>/ month</span></div>
      <div className="plan-hours"><I.coin size={15} /><b>{plan.monthly_hours < 0 ? t('unlimited') : `${fmtNumber(plan.monthly_hours)} h`}</b><span>{t('monthly_hours')}</span></div>
      <ul>{(plan.features || []).map((feature) => <li key={feature}><I.check size={13} />{feature}</li>)}</ul>
      {isPlatformAdmin && <div className="plan-actions"><Button size="sm" variant="soft" onClick={() => openPlan(plan)}>{t('settings')}</Button>
        <Button size="sm" variant="ghost" onClick={() => removePlan(plan)} icon={<I.trash size={14} />} /></div>}
    </div>)}</div>

    <Card title={t('subscription')} subtitle={t('Active tenant subscriptions and renewal state')} className="mt" pad={false}>
      <div className="table-wrap"><table><thead><tr><th>{t('tenants')}</th><th>{t('plans')}</th><th>{t('period')}</th><th>{t('auto_renew')}</th><th>{t('status')}</th><th>{t('actions')}</th></tr></thead>
        <tbody>{subs.map((sub) => <tr key={sub.id}>
          <td><b>{sub.tenant_name}</b><br /><small className="cell-sub">{sub.tenant_id}</small></td>
          <td><Badge tone="purple">{sub.plan_name}</Badge></td>
          <td>{String(sub.start_at).slice(0, 10)} → {String(sub.end_at).slice(0, 10)}</td>
          <td>{sub.auto_renew ? <I.check size={15} /> : '—'}</td>
          <td><Badge tone={sub.status === 'active' ? 'green' : 'gray'}>{t(sub.status) || sub.status}</Badge></td>
          <td>{can('billing:manage') && sub.status === 'active' && <Button size="sm" variant="ghost" onClick={() => cancel(sub.id)}>{t('cancel_plan')}</Button>}</td>
        </tr>)}</tbody></table></div>
    </Card>

    <Modal open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? `${t('plans')} · ${form.name}` : t('plans')} wide>
      <div className="form-grid">
        <Field label={t('name')} required><input value={form.name || ''} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label={t('Code')} required><input value={form.code || ''} onChange={(e) => setForm({ ...form, code: e.target.value })} disabled={!!editing?.id} /></Field>
        <Field label={t('description')}><input value={form.description || ''} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
        <Field label={t('monthly_hours')}><input type="number" value={form.monthly_hours ?? 0} onChange={(e) => setForm({ ...form, monthly_hours: Number(e.target.value) })} /></Field>
        <Field label={t('Price (CNY)')}><input type="number" value={form.price ?? 0} onChange={(e) => setForm({ ...form, price: Number(e.target.value) })} /></Field>
        <Field label={t('status')}><select value={form.status || 'active'} onChange={(e) => setForm({ ...form, status: e.target.value })}>
          <option value="active">{t('active')}</option><option value="archived">Archived</option></select></Field>
      </div>
      <Field label={t('Features (one per line)')} hint={t('optional')}><textarea value={Array.isArray(form.features) ? form.features.join('\n') : form.features}
        onChange={(e) => setForm({ ...form, features: e.target.value })} /></Field>
      <div className="modal-foot"><Button variant="soft" onClick={() => setEditing(null)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={savePlan} disabled={busy || !form.name || !form.code}>{t('save')}</Button></div>
    </Modal>

    <Modal open={subscribing} onClose={() => setSubscribing(false)} title={t('subscription')}
      subtitle={t('Assigning a plan credits the tenant wallet with its monthly GPU-hours')}>
      <div className="form-grid">
        <Field label={t('select_tenant')}><select value={subForm.tenant_id} onChange={(e) => setSubForm({ ...subForm, tenant_id: e.target.value })}>
          {tenants.map((tenant) => <option key={tenant.id} value={tenant.id}>{tenant.name}</option>)}</select></Field>
        <Field label={t('plans')}><select value={subForm.plan_id} onChange={(e) => setSubForm({ ...subForm, plan_id: e.target.value })}>
          {plans.map((plan) => <option key={plan.id} value={plan.id}>{plan.name} · {plan.monthly_hours}h</option>)}</select></Field>
      </div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setSubscribing(false)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={subscribe} disabled={busy || !subForm.tenant_id || !subForm.plan_id}>{t('subscription')}</Button></div>
    </Modal>
  </div>
}
