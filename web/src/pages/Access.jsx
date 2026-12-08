import { useState } from 'react'
import { del, patch, post, put } from '../api'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, Modal, Stat } from '../ui'

const ROLE_TONES = { platform_admin: 'purple', tenant_admin: 'blue', developer: 'teal', viewer: 'gray' }
const roleLabel = (role = '') => role.split('_').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')
const EMPTY_USER = { username: '', display_name: '', email: '', password: 'orbit123', role: 'developer', tenant_id: '', status: 'active' }

export default function Access({ data, refresh, toast }) {
  const { t } = useI18n()
  const { can, isPlatformAdmin, user: me } = useAuth()
  const [tab, setTab] = useState('users')
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(EMPTY_USER)
  const [busy, setBusy] = useState(false)
  const [roleDraft, setRoleDraft] = useState(null)
  const users = data.users || []
  const roles = data.roles || []
  const tenants = data.tenants || []
  const allPermissions = data.permissions?.all || []
  const byRole = data.permissions?.by_role || {}

  function openUser(target) {
    setForm(target ? { ...target } : { ...EMPTY_USER, tenant_id: tenants[0]?.id || '' })
    setEditing(target || {})
  }

  async function saveUser() {
    setBusy(true)
    try {
      if (editing?.id) await patch(`/users/${editing.id}`, form)
      else await post('/users', form)
      toast(t('settings_saved')); setEditing(null); await refresh()
    } catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  async function removeUser(target) {
    if (!window.confirm(`Delete ${target.display_name}?`)) return
    try { await del(`/users/${target.id}`); toast(t('action_done')); await refresh() }
    catch (error) { toast(error.message, 'error') }
  }

  function toggleRolePermission(role, current, permission) {
    const next = current.includes(permission)
      ? current.filter((item) => item !== permission)
      : [...current, permission]
    setRoleDraft({ ...role, permissions: next })
  }

  async function saveRole() {
    setBusy(true)
    try { await put(`/roles/${roleDraft.id}`, { permissions: roleDraft.permissions }); toast(t('settings_saved')); setRoleDraft(null); await refresh() }
    catch (error) { toast(error.message, 'error') } finally { setBusy(false) }
  }

  return <div className="page">
    <div className="page-head"><div><h1>{t('access')}</h1><p>{t('desc_access')}</p></div>
      <div className="page-actions">
        <div className="role-chip"><I.shield size={15} /><span>{me?.role}</span><small>{me?.home_tenant || 'global'}</small></div>
        {can('user:manage') && <Button variant="primary" icon={<I.plus size={16} />} onClick={() => openUser(null)}>{t('invite_user')}</Button>}
      </div></div>

    <div className="stat-grid">
      <Stat icon={<I.users />} label={t('users')} value={users.length} tone="blue" />
      <Stat icon={<I.key />} label={t('roles')} value={roles.length} tone="purple" />
      <Stat icon={<I.shield />} label={t('Permissions')} value={allPermissions.length} tone="teal" />
      <Stat icon={<I.building />} label={t('tenants')} value={tenants.length} tone="amber" />
    </div>

    <div className="mode-switch">
      <button className={tab === 'users' ? 'active' : ''} onClick={() => setTab('users')}><I.users size={15} />{t('users')}</button>
      <button className={tab === 'roles' ? 'active' : ''} onClick={() => setTab('roles')}><I.key size={15} />{t('roles')}</button>
    </div>

    {tab === 'users' ? <Card title={t('users')} subtitle={isPlatformAdmin ? 'All tenant members' : 'Members of your tenant'} pad={false}>
      <div className="table-wrap"><table><thead><tr><th>{t('display_name')}</th><th>{t('username')}</th><th>{t('roles')}</th><th>{t('tenants')}</th><th>{t('status')}</th><th>{t('actions')}</th></tr></thead>
        <tbody>{users.map((u) => <tr key={u.id}>
          <td><b>{u.display_name}</b><br /><small className="cell-sub">{u.email}</small></td>
          <td><code>{u.username}</code></td>
          <td><Badge tone={ROLE_TONES[u.role] || 'gray'}>{roleLabel(u.role)}</Badge></td>
          <td>{u.tenant_id ? <code>{u.tenant_id}</code> : '—'}</td>
          <td><Badge tone={u.status === 'active' ? 'green' : 'gray'}>{t(u.status) || u.status}</Badge></td>
          <td><div className="row-actions">
            {can('user:manage') && <Button size="sm" variant="ghost" onClick={() => openUser(u)}>{t('edit')}</Button>}
            {can('user:manage') && u.id !== me?.id && <Button size="sm" variant="ghost" onClick={() => removeUser(u)} icon={<I.trash size={14} />} />}
          </div></td>
        </tr>)}</tbody></table></div>
    </Card> : <Card title={t('roles')} subtitle={t('role_hint')}>
      <div className="role-grid">{roles.map((role) => {
        const permissions = roleDraft?.id === role.id ? roleDraft.permissions : role.permissions
        return <div className="role-card" key={role.id}>
          <div className="role-card-head"><Badge tone={ROLE_TONES[role.id] || 'gray'}>{role.label}</Badge>
            <small>{role.member_count} {t('users')}</small></div>
          <p>{role.description}</p>
          <div className="permission-grid">{allPermissions.map((permission) => {
            const active = permissions.includes(permission)
            return <button key={permission} disabled={!!role.system || !isPlatformAdmin}
              className={`permission-chip ${active ? 'on' : ''}`} onClick={() => toggleRolePermission(role, permissions, permission)}>
              {active ? <I.check size={11} /> : null}{permission}</button>
          })}</div>
          {roleDraft?.id === role.id && !role.system && <div className="modal-foot">
            <Button size="sm" variant="soft" onClick={() => setRoleDraft(null)}>{t('cancel')}</Button>
            <Button size="sm" variant="primary" onClick={saveRole} disabled={busy}>{t('save')}</Button></div>}
        </div>
      })}</div>
    </Card>}

    <Modal open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? `${t('users')} · ${form.display_name}` : t('users')}>
      <div className="form-grid">
        <Field label={t('username')} required><input value={form.username || ''} onChange={(e) => setForm({ ...form, username: e.target.value })} disabled={!!editing?.id} /></Field>
        <Field label={t('display_name')}><input value={form.display_name || ''} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></Field>
        <Field label={t('email')}><input value={form.email || ''} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label={t('password')}><input type="password" value={form.password || ''} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <Field label={t('roles')}><select value={form.role || 'developer'} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {roles.filter((r) => isPlatformAdmin || r.id !== 'platform_admin').map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
        </select></Field>
        <Field label={t('tenants')}><select value={form.tenant_id || ''} onChange={(e) => setForm({ ...form, tenant_id: e.target.value })}>
          <option value="">—</option>{tenants.map((tenant) => <option key={tenant.id} value={tenant.id}>{tenant.name}</option>)}
        </select></Field>
      </div>
      <div className="modal-foot"><Button variant="soft" onClick={() => setEditing(null)}>{t('cancel')}</Button>
        <Button variant="primary" onClick={saveUser} disabled={busy || !form.username}>{t('save')}</Button></div>
    </Modal>
  </div>
}
