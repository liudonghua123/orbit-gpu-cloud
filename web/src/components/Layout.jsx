import { useState } from 'react'
import { useAuth } from '../auth'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { useTheme } from '../theme'
import { Badge, Button } from '../ui'

const THEMES = [
  { key: 'system', icon: I.settings }, { key: 'light', icon: I.sun }, { key: 'dark', icon: I.moon },
]

export default function Layout({ nav, current, onNavigate, meta, children, onSync }) {
  const { t, language, setLanguage } = useI18n()
  const { theme, setTheme } = useTheme()
  const { user, demoUsers, switchUser, logout } = useAuth()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [userOpen, setUserOpen] = useState(false)
  const navPosition = meta?.nav_position || 'left'

  const navItems = nav.map((item) => <button key={item.key}
    className={`nav-item ${current === item.key ? 'active' : ''}`}
    onClick={() => { onNavigate(item.key); setMobileOpen(false) }}>
    <span className="nav-icon">{item.icon()}</span><span className="nav-label">{t(item.key)}</span>
    {current === item.key && <span className="nav-marker" />}
  </button>)

  const themeButton = <div className="theme-switch" title={t('theme')}>
    {THEMES.map(({ key, icon: Icon }) => <button key={key} className={theme === key ? 'active' : ''}
      onClick={() => setTheme(key)} title={t(key)} aria-label={t(key)} data-theme-option={key}><Icon size={15} /></button>)}
  </div>

  return <div className={`shell ${navPosition === 'top' ? 'shell-top' : ''} ${collapsed ? 'shell-collapsed' : ''}`}>
    {navPosition === 'left' && <aside className={`sidebar ${mobileOpen ? 'open' : ''}`}>
      <div className="brand"><div className="brand-mark"><I.bolt size={20} /></div>
        <div className="brand-text"><strong>{meta?.name || 'Orbit GPU'}</strong><span>Control plane</span></div>
        <button className="icon-btn collapse-btn" onClick={() => setCollapsed(!collapsed)} title="Collapse"><I.chevron size={16} /></button>
      </div>
      <nav className="nav">{navItems}</nav>
      <div className="sidebar-foot">
        <div className="mode-chip"><Badge tone={meta?.mode === 'live' ? 'green' : 'blue'}>{t(meta?.mode || 'demo')}</Badge><span>{meta?.mode === 'live' ? 'Kubernetes' : t('local_demo')}</span></div>
        <div className="foot-line"><I.shield size={14} /><span>{user?.role || 'viewer'} · {user?.home_tenant || 'global'}</span></div>
      </div>
    </aside>}

    <div className="main-column">
      {navPosition === 'top' && <header className="top-nav">
        <div className="brand compact"><div className="brand-mark"><I.bolt size={18} /></div><strong>{meta?.name || 'Orbit GPU'}</strong></div>
        <nav className="nav horizontal">{navItems}</nav>
      </header>}
      <header className="topbar">
        <button className="icon-btn mobile-menu" onClick={() => setMobileOpen(!mobileOpen)}><I.menu /></button>
        <div className="topbar-title"><span>{t(current)}</span><small>{meta?.name || 'Orbit GPU Cloud'}</small></div>
        <div className="topbar-right">
          <div className="search-box"><I.search size={16} /><input placeholder={t('search')} /></div>
          {themeButton}
          <button className="icon-btn lang-btn" onClick={() => setLanguage(language === 'en' ? 'zh' : 'en')} title={t('language')}><I.globe size={16} /><span>{language === 'en' ? 'EN' : '中'}</span></button>
          <Button variant="soft" size="sm" icon={<I.sync size={15} />} onClick={onSync}>{t('sync')}</Button>
          <button className="icon-btn notify" title={t('notification')}><I.bell size={17} /><i /></button>
          <div className="user-menu-wrap">
            <button className="avatar-btn" onClick={() => setUserOpen(!userOpen)} title={t('switch_user')}>
              <span className="avatar">{(user?.display_name || 'OP').slice(0, 2).toUpperCase()}</span><I.chevron size={13} />
            </button>
            {userOpen && <div className="user-menu">
              <div className="user-menu-head"><b>{user?.display_name}</b><small>{user?.email}</small>
                <Badge tone="purple">{user?.role}</Badge></div>
              {demoUsers.length > 0 && <>
                <small className="user-menu-label">{t('switch_user')}</small>
                {demoUsers.map((item) => <button key={item.id} className={item.id === user?.id ? 'active' : ''}
                  onClick={async () => { await switchUser(item.id); setUserOpen(false); onNavigate('overview') }}>
                  <span>{item.display_name}</span><small>{item.role}</small></button>)}
              </>}
              <button className="user-menu-logout" onClick={() => { logout(); setUserOpen(false) }}>
                <I.logout size={14} />{t('sign_out')}</button>
            </div>}
          </div>
        </div>
      </header>
      <main className="content">{children}</main>
    </div>
    {mobileOpen && navPosition === 'left' && <div className="mobile-scrim" onClick={() => setMobileOpen(false)} />}
  </div>
}
