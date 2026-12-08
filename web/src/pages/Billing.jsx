import { useMemo, useState } from 'react'
import { post, put } from '../api'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, BarChart, Button, Card, Field, LineChart, Modal, Progress, Stat, fmtMoney, fmtNumber } from '../ui'

const KIND_KEY = { job: 'jobKind', environment: 'environment', service: 'service' }

const REASON_TONE = { subscription_grant: 'green', platform_grant: 'blue', tenant_allocation: 'purple', consumption: 'amber' }

export default function Billing({ data, refresh, toast }) {
  const { t } = useI18n()
  const { can, isPlatformAdmin, isTenantAdmin, user: me } = useAuth()
  const summary = data.dashboard?.billing || {}
  const bills = data.bills || []
  const wallets = data.wallets || []
  const ledger = data.ledger || []
  const usage = data.usage || []
  const invoices = data.invoices || []
  const prices = data.prices || []
  const tenants = data.tenants || []
  const users = data.users || []
  const [tab, setTab] = useState('overview')
  const [editing, setEditing] = useState('')
  const [draft, setDraft] = useState('')
  const [weightDraft, setWeightDraft] = useState('')
  const [allocating, setAllocating] = useState(false)
  const [form, setForm] = useState({ owner_type: 'user', owner_id: '', hours: '100', note: '' })
  const [invoicePeriod, setInvoicePeriod] = useState(new Date().toISOString().slice(0, 7))
  const [busy, setBusy] = useState(false)

  const available = useMemo(() => wallets.filter((w) => w.owner_type === (isPlatformAdmin ? 'tenant' : 'user'))
    .reduce((sum, w) => sum + (w.balance_hours || 0), 0), [wallets, isPlatformAdmin])
  const allocationTargets = useMemo(() => form.owner_type === 'user'
    ? users.filter((u) => u.role !== 'platform_admin' && (isPlatformAdmin || u.tenant_id === me?.home_tenant))
    : tenants.filter((tenant) => isPlatformAdmin || tenant.id === me?.home_tenant),
  [users, tenants, form.owner_type, isPlatformAdmin, me])

  async function savePrice(gpuType) {
    try {
      await put(`/billing/prices/${encodeURIComponent(gpuType)}?weight=${Number(weightDraft || 0.6)}`, { unit_price: Number(draft) })
      toast(t('settings_saved')); setEditing(''); await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  function openAllocation() {
    const ownerType = isPlatformAdmin ? 'tenant' : 'user'
    const targets = ownerType === 'tenant'
      ? tenants.filter((tenant) => isPlatformAdmin || tenant.id === me?.home_tenant)
      : users.filter((u) => u.role !== 'platform_admin' && (isPlatformAdmin || u.tenant_id === me?.home_tenant))
    setForm({ owner_type: ownerType, owner_id: targets[0]?.id || '', hours: '100', note: '' })
    setAllocating(true)
  }

  async function allocate() {
    setBusy(true)
    try {
      await post('/billing/allocate', {
        owner_type: form.owner_type, owner_id: form.owner_id,
        tenant_id: form.owner_type === 'tenant' ? form.owner_id : (users.find((u) => u.id === form.owner_id) || {}).tenant_id,
        hours: Number(form.hours), note: form.note,
      })
      toast(t('create_done')); setAllocating(false); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function generateInvoice() {
    try { await post(`/billing/invoices/generate?period=${encodeURIComponent(invoicePeriod)}`); toast(t('create_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  return <div className="page">
    <div className="page-head"><div><h1>{t('billing')}</h1><p>{t('desc_billing')}</p></div>
      <div className="page-actions">
        {can('billing:manage') && <Button variant="primary" icon={<I.plus size={16} />} onClick={openAllocation}>{t('allocate')}</Button>}
      </div></div>

    <div className="stat-grid">
      <Stat icon={<I.wallet />} label={t('today_cost')} value={fmtMoney(summary.today, summary.currency)} tone="amber" />
      <Stat icon={<I.chart />} label={t('month')} value={fmtMoney(summary.month, summary.currency)} tone="blue" note={`${summary.records || 0} ${t('records')}`} />
      <Stat icon={<I.coin />} label={t('gpu_hours')} value={fmtNumber(available)} suffix="h" tone="teal" note={t('remaining')} />
      <Stat icon={<I.activity />} label={t('Weighted hours')} value={fmtNumber(summary.weighted_hours)} suffix="h" tone="purple" />
    </div>

    <div className="mode-switch">
      <button className={tab === 'overview' ? 'active' : ''} onClick={() => setTab('overview')}><I.chart size={15} />{t('overview')}</button>
      <button className={tab === 'quota' ? 'active' : ''} onClick={() => setTab('quota')}><I.coin size={15} />{t('quota_allocation')}</button>
      <button className={tab === 'ledger' ? 'active' : ''} onClick={() => setTab('ledger')}><I.list size={15} />{t('ledger')}</button>
      <button className={tab === 'invoices' ? 'active' : ''} onClick={() => setTab('invoices')}><I.box size={15} />{t('invoices')}</button>
      <button className={tab === 'prices' ? 'active' : ''} onClick={() => setTab('prices')}><I.tag size={15} />{t('price_rules')}</button>
    </div>

    {tab === 'overview' && <>
      <div className="grid-2">
        <Card title={t('cost_trend')} subtitle={t('sub_daily_settled')}><LineChart data={summary.trend || []} color="var(--accent-3)" height={170} /></Card>
        <Card title={t('usage_report')} subtitle={t('sub_usage_member')}>
          <div className="table-wrap compact"><table><thead><tr><th>{t('owner_col')}</th><th>{t('records')}</th><th>{t('gpu_hours')}</th><th>{t('amount')}</th></tr></thead>
            <tbody>{usage.slice(0, 8).map((row) => <tr key={`${row.tenant_id}-${row.owner}`}>
              <td><b>{row.owner}</b><br /><small className="cell-sub">{row.tenant_id}</small></td><td>{row.records}</td>
              <td>{fmtNumber(row.hours)} h</td><td>{fmtMoney(row.amount, summary.currency)}</td></tr>)}</tbody></table></div>
        </Card>
      </div>
      <Card title={t('cost_by_cluster')} subtitle={t('sub_cost_cluster')}>
        <BarChart data={summary.by_cluster || []} labelKey="cluster" valueKey="amount" color="var(--teal)" />
      </Card>
      <Card title={t('bills')} subtitle={t('sub_billing_records')} className="mt" pad={false}>
        <div className="table-wrap"><table><thead><tr><th>ID</th><th>{t('owner_col')}</th><th>{t('cluster')}</th><th>{t('type')}</th><th>{t('resource')}</th><th>{t('gpu_hours')}</th><th>{t('weighted_hours')}</th><th>{t('amount')}</th><th>{t('status')}</th></tr></thead>
          <tbody>{bills.slice(0, 20).map((bill) => <tr key={bill.id}>
            <td><code>{bill.id}</code></td><td>{bill.owner}</td><td><Badge tone="blue">{bill.cluster || '—'}</Badge></td>
            <td><Badge tone="purple">{KIND_KEY[bill.kind] ? t(KIND_KEY[bill.kind]) : bill.kind}</Badge></td>
            <td>{bill.resource}</td><td>{bill.hours} × {bill.gpu_count}</td><td>{bill.weighted_hours}</td>
            <td><b>{fmtMoney(bill.amount, summary.currency)}</b></td>
            <td><Badge tone={bill.status === 'settled' ? 'green' : 'red'}>{t(bill.status) || bill.status}</Badge></td>
          </tr>)}</tbody></table></div>
      </Card>
    </>}

    {tab === 'quota' && <Card title={t('quota_allocation')} subtitle={t('sub_quota_alloc')} pad={false}>
      <div className="table-wrap"><table><thead><tr><th>{t('target')}</th><th>{t('tenants')}</th><th>{t('quota')}</th><th>{t('balance')}</th><th>{t('spent')}</th><th>{t('status')}</th></tr></thead>
        <tbody>{wallets.map((wallet) => <tr key={wallet.id}>
          <td><b>{wallet.owner_id}</b><br /><small className="cell-sub"><Badge tone={wallet.owner_type === 'tenant' ? 'blue' : 'gray'}>{wallet.owner_type}</Badge></small></td>
          <td>{wallet.owner_type === 'tenant' ? '—' : (wallet.tenant_id || '—')}</td><td>{fmtNumber(wallet.total_hours)} h</td>
          <td><b>{fmtNumber(wallet.balance_hours)} h</b></td><td>{fmtNumber(wallet.spent_hours)} h</td>
          <td className="cell-progress"><Progress value={wallet.total_hours ? (wallet.spent_hours / wallet.total_hours) * 100 : 0}
            tone={wallet.total_hours && wallet.spent_hours / wallet.total_hours > 0.85 ? 'red' : wallet.total_hours && wallet.spent_hours / wallet.total_hours > 0.6 ? 'amber' : 'teal'} /></td>
        </tr>)}</tbody></table></div>
    </Card>}

    {tab === 'ledger' && <Card title={t('ledger')} subtitle={t('sub_ledger')} pad={false}>
      <div className="table-wrap"><table><thead><tr><th>ID</th><th>{t('target')}</th><th>{t('reason')}</th><th>Δ {t('gpu_hours')}</th><th>{t('balance')}</th><th>{t('operator')}</th><th>{t('period')}</th></tr></thead>
        <tbody>{ledger.slice(0, 40).map((row) => <tr key={row.id}>
          <td><code>{row.id}</code></td><td>{row.owner_id}<small className="cell-sub">{row.owner_type}</small></td>
          <td><Badge tone={REASON_TONE[row.reason] || 'gray'}>{t(row.reason) || row.reason}</Badge></td>
          <td style={{ color: row.delta_hours >= 0 ? 'var(--green)' : 'var(--red)' }}>{row.delta_hours > 0 ? '+' : ''}{row.delta_hours} h</td>
          <td>{row.balance_after} h</td><td>{row.operator || '—'}</td><td>{String(row.created_at).slice(0, 16).replace('T', ' ')}</td>
        </tr>)}</tbody></table></div>
    </Card>}

    {tab === 'invoices' && <Card title={t('invoices')} subtitle={t('sub_invoices')}
      actions={can('billing:manage') && <div className="inline-form"><input type="month" value={invoicePeriod} onChange={(e) => setInvoicePeriod(e.target.value)} /><Button size="sm" variant="primary" onClick={generateInvoice}>{t('generate')}</Button></div>} pad={false}>
      <div className="table-wrap"><table><thead><tr><th>ID</th><th>{t('tenants')}</th><th>{t('period')}</th><th>{t('gpu_hours')}</th><th>{t('weighted_hours')}</th><th>{t('amount')}</th><th>{t('status')}</th></tr></thead>
        <tbody>{invoices.map((invoice) => <tr key={invoice.id}>
          <td><code>{invoice.id}</code></td><td>{invoice.tenant_id}</td><td>{invoice.period}</td>
          <td>{fmtNumber(invoice.hours)} h</td><td>{fmtNumber(invoice.weighted_hours)} h</td>
          <td><b>{fmtMoney(invoice.amount, summary.currency)}</b></td>
          <td><Badge tone={invoice.status === 'paid' ? 'green' : 'blue'}>{t(invoice.status) || invoice.status}</Badge></td>
        </tr>)}</tbody></table></div>
    </Card>}

    {tab === 'prices' && <Card title={t('price_rules')} subtitle={t('sub_prices')}>
      <div className="price-list">{prices.map((rule) => <div className="price-row wide" key={rule.gpu_type}>
        <span>{rule.gpu_type}</span>
        {editing === rule.gpu_type ? <>
          <input type="number" step="0.1" value={draft} onChange={(e) => setDraft(e.target.value)} title={t('unit_price')} />
          <input type="number" step="0.1" value={weightDraft} onChange={(e) => setWeightDraft(e.target.value)} title={t('weight')} />
          <Button size="sm" variant="primary" onClick={() => savePrice(rule.gpu_type)}>{t('save')}</Button>
        </> : <>
          <b>{fmtMoney(rule.unit_price, rule.currency)}</b>
          <span className="weight-cell">×{rule.weight || 0.6}</span>
          {can('billing:price') && <Button size="sm" variant="soft" onClick={() => { setEditing(rule.gpu_type); setDraft(String(rule.unit_price)); setWeightDraft(String(rule.weight || 0.6)) }}>{t('settings')}</Button>}
        </>}
      </div>)}</div>
      <div className="note-inline"><I.shield size={15} /><span>{t('overwrite_hint')}</span></div>
    </Card>}

    <Modal open={allocating} onClose={() => setAllocating(false)} title={t('quota_allocation')}
      subtitle={isPlatformAdmin ? 'Grant GPU-hours to a tenant or a member' : 'Delegate part of your tenant budget to a member'}>
      <div className="form-grid">
        {isPlatformAdmin && <Field label={t('target')}><select value={form.owner_type} onChange={(e) => setForm({ ...form, owner_type: e.target.value, owner_id: '' })}>
          <option value="tenant">{t('tenants')}</option><option value="user">{t('users')}</option></select></Field>}
        <Field label={form.owner_type === 'user' ? t('select_user') : t('select_tenant')}>
          <select value={form.owner_id} onChange={(e) => setForm({ ...form, owner_id: e.target.value })}>
            {allocationTargets.map((target) => <option key={target.id} value={target.id}>{target.display_name || target.name}</option>)}
          </select></Field>
        <Field label={t('hours_to_allocate')}><input type="number" min="1" value={form.hours} onChange={(e) => setForm({ ...form, hours: e.target.value })} /></Field>
        <Field label={t('description')}><input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
      </div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setAllocating(false)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={allocate} disabled={busy || !form.owner_id || Number(form.hours) <= 0}>{t('allocate')}</Button></div>
    </Modal>
  </div>
}
