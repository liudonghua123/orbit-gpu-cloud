import { useEffect, useState } from 'react'
import { get, patch, post } from '../api'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, Button, Card, Field, fmtMoney } from '../ui'

export default function Settings({ data, refresh, toast, onMeta }) {
  const { t, language, setLanguage } = useI18n()
  const [simple, setSimple] = useState(null)
  const [advanced, setAdvanced] = useState('')
  const [advancedOpen, setAdvancedOpen] = useState(false)

  useEffect(() => {
    get('/settings').then((result) => {
      setSimple(result.simple)
      setAdvanced(JSON.stringify(result.advanced || {}, null, 2))
    }).catch((error) => toast(error.message, 'error'))
  }, [])

  async function saveSimple() {
    try {
      await patch('/settings/simple', { patch: simple })
      toast(t('settings_saved')); await refresh(); onMeta?.()
    } catch (error) { toast(error.message, 'error') }
  }

  async function saveAdvanced() {
    try {
      await patch('/settings/advanced', { patch: JSON.parse(advanced) })
      toast(t('settings_saved')); await refresh()
    } catch (error) { toast(error.message, 'error') }
  }

  async function switchMode(mode) {
    try { await post(`/settings/mode/${mode}`); toast(t('settings_saved')); await refresh(); onMeta?.() }
    catch (error) { toast(error.message, 'error') }
  }

  const setPath = (path, value) => setSimple((prev) => {
    const next = structuredClone(prev)
    const keys = path.split('.')
    let node = next
    for (const key of keys.slice(0, -1)) node = node[key]
    node[keys.at(-1)] = value
    return next
  })

  return <div className="page">
    <div className="page-head"><div><h1>{t('settings')}</h1><p>{t('desc_settings')}</p></div></div>

    <div className="grid-2">
      <Card title={t('simple_mode')} subtitle={t('config/platform.simple.yaml')}>
        {!simple ? <p>{t('loading')}</p> : <div className="form-grid">
          <Field label={t('Site name')}><input value={simple.site?.name || ''} onChange={(e) => setPath('site.name', e.target.value)} /></Field>
          <Field label={t('language')}><select value={simple.site?.default_language || 'en'} onChange={(e) => setPath('site.default_language', e.target.value)}><option value="en">English</option><option value="zh">简体中文</option></select></Field>
          <Field label={t('theme')}><select value={simple.site?.default_theme || 'system'} onChange={(e) => setPath('site.default_theme', e.target.value)}><option value="system">{t('system')}</option><option value="light">{t('light')}</option><option value="dark">{t('dark')}</option></select></Field>
          <Field label={t('nav_position')}><select value={simple.site?.nav_position || 'left'} onChange={(e) => setPath('site.nav_position', e.target.value)}><option value="left">{t('left')}</option><option value="top">{t('top')}</option></select></Field>
          <Field label={t('mode')}><select value={simple.mode} onChange={(e) => setPath('mode', e.target.value)}><option value="demo">Demo</option><option value="live">Live</option></select></Field>
          <Field label={t('currency_label')}><input value={simple.billing?.currency || ''} onChange={(e) => setPath('billing.currency', e.target.value)} /></Field>
          <Field label={t('Namespace prefix')}><input value={simple.conventions?.namespace_prefix || ''} onChange={(e) => setPath('conventions.namespace_prefix', e.target.value)} /></Field>
          <Field label={t('Idle timeout (h)')}><input type="number" value={simple.conventions?.idle_timeout_hours ?? 2} onChange={(e) => setPath('conventions.idle_timeout_hours', Number(e.target.value))} /></Field>
        </div>}
        <div className="modal-foot"><Button variant="soft" onClick={() => setAdvancedOpen(!advancedOpen)} icon={<I.code size={15} />}>{t('advanced_mode')}</Button><Button variant="primary" onClick={saveSimple}>{t('save')}</Button></div>
      </Card>

      <Card title={t('integrations')} subtitle={t('Adapters switch automatically with runtime mode')}>
        <div className="integration-list">{(data.integrations || []).map((item) => <div className="integration" key={item.key}>
          <span className={`status-dot status-${item.status}`} />
          <div><b>{item.key}</b><small>{item.detail}</small></div>
          <Badge tone={item.status === 'healthy' ? 'green' : item.status === 'demo' ? 'blue' : 'amber'}>{t(item.status) || item.status}</Badge>
        </div>)}</div>
        <div className="mode-buttons">
          <Button size="sm" variant={data.meta?.mode === 'demo' ? 'primary' : 'soft'} onClick={() => switchMode('demo')}>{t('demo')}</Button>
          <Button size="sm" variant={data.meta?.mode === 'live' ? 'primary' : 'soft'} onClick={() => switchMode('live')}>{t('live')}</Button>
        </div>
        <div className="note-inline"><I.shield size={15} /><span>Live mode uses kubectl and adapter endpoints. Enable integrations in advanced config before switching.</span></div>
      </Card>
    </div>

    {advancedOpen && <Card title={t('advanced_mode')} subtitle={t('platform.advanced.yaml · for platform engineers')} className="mt">
      <textarea className="code-editor" value={advanced} onChange={(e) => setAdvanced(e.target.value)} />
      <div className="modal-foot"><Button variant="soft" onClick={() => setAdvancedOpen(false)}>{t('close')}</Button><Button variant="primary" onClick={saveAdvanced}>{t('save_advanced')}</Button></div>
    </Card>}

    <Card title="Convention reference" subtitle={t('Defaults applied when a field is left empty')} className="mt">
      <div className="convention-grid">
        <div><small>Notebook image</small><code>{data.meta?.mode === 'live' ? 'registry.local/ai/notebook:latest' : 'registry.local/ai/notebook:latest'}</code></div>
        <div><small>Training image</small><code>registry.local/ai/trainer:latest</code></div>
        <div><small>Fine-tuning image</small><code>registry.local/ai/llama-factory:latest</code></div>
        <div><small>Inference engine</small><code>vLLM / MindIE auto-selected</code></div>
        <div><small>Queue</small><code>{'team-{project}'}</code></div>
        <div><small>Billing unit</small><code>gpu_hour × per-model rate</code></div>
      </div>
    </Card>
  </div>
}
