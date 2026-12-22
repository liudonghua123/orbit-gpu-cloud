import { useCallback, useEffect, useState } from 'react'
import { get, post } from './api'
import { AuthProvider, useAuth } from './auth'
import { I } from './icons'
import { I18nProvider, useI18n } from './i18n'
import { ThemeProvider } from './theme'
import { Button, Toasts } from './ui'
import Background from './components/Background'
import Layout from './components/Layout'
import Access from './pages/Access'
import Billing from './pages/Billing'
import Clusters from './pages/Clusters'
import Dashboard from './pages/Dashboard'
import Environments from './pages/Environments'
import Inference from './pages/Inference'
import Jobs from './pages/Jobs'
import Plans from './pages/Plans'
import Resources from './pages/Resources'
import Settings from './pages/Settings'
import Tenants from './pages/Tenants'

const NAV = [
  { key: 'overview', icon: I.grid, perm: 'resource:view' },
  { key: 'resources', icon: I.cpu, perm: 'resource:view' },
  { key: 'clusters', icon: I.cluster, perm: 'cluster:view' },
  { key: 'environments', icon: I.layers, perm: 'environment:view' },
  { key: 'jobs', icon: I.queue, perm: 'job:view' },
  { key: 'inference', icon: I.router, perm: 'service:view' },
  { key: 'tenants', icon: I.building, perm: 'tenant:view' },
  { key: 'access', icon: I.users, perm: 'user:view' },
  { key: 'billing', icon: I.wallet, perm: 'billing:view' },
  { key: 'plans', icon: I.tag, perm: 'billing:view' },
  { key: 'settings', icon: I.settings, perm: 'settings:manage' },
]

const PATHS = [
  ['/meta', null], ['/dashboard', 'resource:view'], ['/metrics/timeseries', 'resource:view'],
  ['/integrations', 'resource:view'], ['/resources', 'resource:view'], ['/nodes', 'resource:view'],
  ['/gpu/profiles', 'resource:view'], ['/gpu/slices', 'resource:view'],
  ['/clusters', 'cluster:view'],
  ['/environments', 'environment:view'], ['/jobs', 'job:view'], ['/services', 'service:view'],
  ['/billing/summary', 'billing:view'], ['/billing/bills', 'billing:view'], ['/billing/prices', 'billing:view'],
  ['/billing/wallets', 'billing:view'], ['/billing/ledger', 'billing:view'],
  ['/billing/usage', 'billing:view'], ['/billing/invoices', 'billing:view'],
  ['/plans', 'billing:view'], ['/subscriptions', 'billing:view'],
  ['/tenants', 'tenant:view'], ['/users', 'user:view'], ['/roles', 'user:view'],
  ['/iam/permissions', 'user:view'],
]

function Login() {
  const { t } = useI18n()
  const { login, switchUser, demoUsers } = useAuth()
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('orbit123')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('')
    try { await login(username, password) } catch (err) { setError(err.message) } finally { setBusy(false) }
  }

  return <div className="login-page"><div className="login-card">
    <div className="login-brand"><span className="brand-mark"><I.bolt size={22} /></span><div><h1>Orbit GPU Cloud</h1><p>Control plane · sign in</p></div></div>
    <form onSubmit={submit}>
      <label className="field"><span className="field-label">{t('username')}</span><input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
      <label className="field"><span className="field-label">{t('password')}</span><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
      {error && <div className="login-error"><I.warning size={14} />{error}</div>}
      <Button variant="primary" className="login-submit" disabled={busy}>{t('sign_in')}</Button>
    </form>
    {demoUsers.length > 0 && <div className="demo-accounts"><small>{t('demo_accounts')} · password orbit123</small>
      <div>{demoUsers.map((item) => <button key={item.id} onClick={() => switchUser(item.id)}>
        <b>{item.display_name}</b><span>{item.role}</span></button>)}</div></div>}
  </div></div>
}

function Shell() {
  const { user, can, ready } = useAuth()
  // Hash routing: pages are bookmarkable and the browser back button works.
  // The key lives after '#/', falling back to 'overview' for unknown hashes.
  const [current, setCurrentRaw] = useState(() => {
    const key = location.hash.replace(/^#\/?/, '')
    return NAV.some((item) => item.key === key) ? key : 'overview'
  })
  const setCurrent = useCallback((key) => {
    setCurrentRaw(key)
    // pushState (not replace) so the browser back button walks page history
    if (location.hash !== `#/${key}`) history.pushState(null, '', `#/${key}`)
  }, [])
  useEffect(() => {
    const onHash = () => {
      const key = location.hash.replace(/^#\/?/, '')
      setCurrentRaw(NAV.some((item) => item.key === key) ? key : 'overview')
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const [data, setData] = useState({})
  const [meta, setMeta] = useState(null)
  const [toasts, setToasts] = useState([])
  const [initialKind, setInitialKind] = useState('')
  const { t } = useI18n()

  const nav = NAV.filter((item) => can(item.perm))

  const toast = useCallback((text, tone = 'success') => {
    const id = Math.random().toString(36).slice(2)
    setToasts((items) => [...items.filter((item) => item.text !== text), { id, text, tone }].slice(-3))
    setTimeout(() => setToasts((items) => items.filter((item) => item.id !== id)), 3200)
  }, [])

  const refresh = useCallback(async () => {
    try {
      const allowed = PATHS.filter(([, permission]) => !permission || can(permission))
      const results = await Promise.allSettled(allowed.map(([path]) => get(path)))
      const next = {}
      allowed.forEach(([path], index) => { next[path] = results[index].status === 'fulfilled' ? results[index].value : null })
      setData({
        meta: next['/meta'], dashboard: next['/dashboard'], trend: next['/metrics/timeseries'],
        integrations: next['/integrations'], resources: next['/resources'], nodes: next['/nodes'],
        clusters: next['/clusters'], gpuProfiles: next['/gpu/profiles'], gpuSlices: next['/gpu/slices'],
        envs: next['/environments'], jobs: next['/jobs'], services: next['/services'],
        bills: next['/billing/bills'], prices: next['/billing/prices'],
        wallets: next['/billing/wallets'], ledger: next['/billing/ledger'],
        usage: next['/billing/usage'], invoices: next['/billing/invoices'],
        plans: next['/plans'], subscriptions: next['/subscriptions'],
        tenants: next['/tenants'], users: next['/users'], roles: next['/roles'],
        permissions: next['/iam/permissions'],
      })
      setMeta(next['/meta'])
    } catch (error) { toast(error.message, 'error') }
  }, [toast, can])

  useEffect(() => { if (user?.id) refresh() }, [user?.id, refresh])
  useEffect(() => {
    if (nav.length && !nav.some((item) => item.key === current)) setCurrent(nav[0].key)
  }, [user?.id])

  async function sync() {
    try {
      const result = await post('/sync')
      toast(`Sync complete · ${result.length} adapters`, 'success')
      await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  if (!ready) return <div className="boot-screen"><I.bolt size={30} /><p>{t('loading')}</p></div>
  if (!user || user.id === 'anonymous') return <><Login /><Toasts items={toasts} /></>

  const props = { data, refresh, toast }
  const pages = {
    overview: <Dashboard {...props} onNavigate={setCurrent} onQuick={(kind) => { setInitialKind(kind); setCurrent('environments') }} />,
    resources: <Resources {...props} />,
    clusters: <Clusters {...props} />,
    environments: <Environments {...props} initialKind={initialKind} onKindConsumed={() => setInitialKind('')} />,
    jobs: <Jobs {...props} />,
    inference: <Inference {...props} />,
    tenants: <Tenants {...props} />,
    access: <Access {...props} />,
    billing: <Billing {...props} />,
    plans: <Plans {...props} />,
    settings: <Settings {...props} onMeta={refresh} />,
  }

  return <Layout nav={nav} current={current} onNavigate={setCurrent} meta={meta} onSync={sync}>
    {pages[current] || pages.overview}
    <Toasts items={toasts} />
  </Layout>
}

export default function App() {
  return <I18nProvider initial="en"><ThemeProvider initial="system"><AuthProvider>
    <Background /><Shell />
  </AuthProvider></ThemeProvider></I18nProvider>
}
