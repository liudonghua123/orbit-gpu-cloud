import { useMemo } from 'react'
import { I } from '../icons'
import { useI18n } from '../i18n'
import { Badge, BarChart, Button, Card, LineChart, Progress, Stat, fmtMoney, fmtCards } from '../ui'

export default function Dashboard({ data, onNavigate, onQuick }) {
  const { t } = useI18n()
  const k = data.dashboard?.kpis || {}
  const trend = data.trend || []
  const integrations = data.integrations || []
  const events = data.dashboard?.events || []
  const projects = data.dashboard?.projects || []
  const capacity = useMemo(() => {
    const grouped = new Map()
    for (const row of data.resources || []) {
      grouped.set(row.vendor, (grouped.get(row.vendor) || 0) + (row.total || 0))
    }
    return [...grouped.entries()]
      .map(([vendor, cards]) => ({ resource: vendor, cards }))
      .sort((a, b) => b.cards - a.cards)
  }, [data.resources])
  const tones = ['blue', 'teal', 'purple', 'amber']

  return <div className="page">
    <div className="page-head">
      <div><h1>{t('overview')}</h1><p>{t('desc_overview')}</p></div>
      <div className="page-actions">
        <Button variant="soft" icon={<I.terminal size={16} />} onClick={() => onQuick('dev')}>{t('new_environment')}</Button>
        <Button variant="primary" icon={<I.plus size={16} />} onClick={() => onNavigate('jobs')}>{t('new_job')}</Button>
      </div>
    </div>

    <div className="fleet-strip">
      <span className="fleet-label"><I.cluster size={15} />{t('cluster_fleet')}<b>{data.clusters?.length || 0}</b></span>
      {(data.clusters || []).map((cluster) => <button key={cluster.id} className="fleet-chip" onClick={() => onNavigate('clusters')}>
        <i className={`status-dot status-${cluster.status === 'healthy' ? 'healthy' : cluster.status === 'degraded' ? 'degraded' : 'demo'}`} />
        <span><b>{cluster.name}</b><small>{cluster.code} · {cluster.node_count} {t('nodes')} · {cluster.gpu_count} {t('cards')}</small></span>
        <em>{cluster.utilization}%</em>
      </button>)}
      <button className="fleet-chip fleet-more" onClick={() => onNavigate('clusters')}><I.chevron size={14} />{t('manage')}</button>
    </div>

    <div className="stat-grid">
      <Stat icon={<I.cpu />} label={t('gpu_utilization')} value={k.gpu_utilization ?? 0} suffix="%" tone="blue" note={`${fmtCards(k.allocated_cards)} / ${k.total_cards ?? 0} ${t('total_cards')}`} />
      <Stat icon={<I.layers />} label={t('running_envs')} value={k.running_environments ?? 0} tone="teal" note={t('n_total', null, { n: data.envs?.length || 0 })} />
      <Stat icon={<I.queue />} label={t('running_jobs')} value={k.running_jobs ?? 0} tone="purple" note={t('n_queued', null, { n: data.jobs?.length || 0 })} />
      <Stat icon={<I.wallet />} label={t('today_cost')} value={fmtMoney(k.today_cost, k.currency)} tone="amber" note={t('weekly')} />
    </div>

    <div className="grid-2">
      <Card title={t('usage_trend')} subtitle={t('Telemetry from DCGM / vendor SMI')} actions={<Badge tone="green"><I.activity size={12} /> Live</Badge>}>
        <LineChart data={trend} height={180} />
        <div className="chart-foot"><span>00:00</span><span>08:00</span><span>16:00</span><span>23:00</span></div>
      </Card>
      <Card title={t('capacity_by_vendor')} subtitle={`${k.total_cards ?? 0} ${t('cards')} · ${k.vendor_count ?? k.vendors?.length ?? 0} ${t('vendors_label')}`}>
        <BarChart data={capacity} valueKey="cards" color="var(--accent-2)" />
      </Card>
    </div>

    <div className="grid-3">
      <Card title={t('quick_actions')} subtitle={t('Convention first, advanced when needed')}>
        <div className="quick-grid">
          <button onClick={() => onQuick('dev')}><span className="quick-icon qi-1"><I.terminal size={18} /></span><b>{t('dev')}</b><small>Jupyter / VS Code</small></button>
          <button onClick={() => onQuick('training')}><span className="quick-icon qi-2"><I.cpu size={18} /></span><b>{t('training')}</b><small>DeepSpeed / PyTorch</small></button>
          <button onClick={() => onQuick('finetune')}><span className="quick-icon qi-3"><I.spark size={18} /></span><b>{t('finetune')}</b><small>LLaMA-Factory</small></button>
          <button onClick={() => onQuick('inference')}><span className="quick-icon qi-4"><I.router size={18} /></span><b>{t('inferenceKind')}</b><small>vLLM / MindIE</small></button>
        </div>
      </Card>
      <Card title={t('recent_activity')} subtitle={t('Platform events')}>
        <div className="timeline">{events.slice(0, 5).map((event) => <div className="timeline-item" key={event.id}>
          <span className={`dot dot-${event.level === 'warning' ? 'amber' : 'blue'}`} />
          <div><p>{event.message}</p><small>{event.source} · {String(event.ts).slice(5, 16).replace('T', ' ')}</small></div>
        </div>)}</div>
      </Card>
      <Card title={t('integrations')} subtitle={t('Adapter health')}>
        <div className="integration-list">{integrations.map((item) => <div className="integration" key={item.key}>
          <span className={`status-dot status-${item.status}`} />
          <div><b>{item.key}</b><small>{item.detail}</small></div>
          <Badge tone={item.status === 'healthy' ? 'green' : item.status === 'demo' ? 'blue' : 'amber'}>{t(item.status)}</Badge>
        </div>)}</div>
      </Card>
    </div>

    <Card title={t('projects')} subtitle={t('Quota consumption by project')} className="mt">
      <div className="table-wrap"><table><thead><tr><th>{t('name')}</th><th>{t('owner_col')}</th><th>{t('gpu_hours')}</th><th>{t('quota')}</th><th>{t('used')}</th></tr></thead>
        <tbody>{projects.map((project, i) => <tr key={project.id}>
          <td><b>{project.name}</b></td><td>{project.owner}</td><td>{Math.round(project.used_hours)}</td><td>{Math.round(project.quota_hours)}</td>
          <td className="cell-progress"><Progress value={(project.used_hours / project.quota_hours) * 100} tone={tones[i % tones.length]} /></td>
        </tr>)}</tbody></table></div>
    </Card>
  </div>
}
