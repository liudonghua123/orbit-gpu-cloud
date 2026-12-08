import { useEffect } from 'react'
import { I } from './icons'

export function Card({ title, subtitle, actions, children, className = '', pad = true }) {
  return <section className={`card ${className}`}>
    {(title || actions) && <header className="card-head">
      <div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>
      {actions && <div className="card-actions">{actions}</div>}
    </header>}
    <div className={pad ? 'card-body' : ''}>{children}</div>
  </section>
}

export function Badge({ tone = 'gray', children }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

export function Button({ variant = 'ghost', size = 'md', icon, children, className = '', ...rest }) {
  return <button className={`btn btn-${variant} btn-${size} ${className}`} {...rest}>
    {icon}{children}
  </button>
}

export function Progress({ value = 0, tone = 'blue', showLabel = true }) {
  return <div className="progress-wrap">
    <div className="progress"><span className={`progress-bar progress-${tone}`} style={{ width: `${Math.min(100, Math.max(0, value))}%` }} /></div>
    {showLabel && <span className="progress-label">{Math.round(value)}%</span>}
  </div>
}

export function Stat({ icon, label, value, suffix, tone = 'blue', note }) {
  return <div className="stat">
    <div className={`stat-icon stat-${tone}`}>{icon}</div>
    <div className="stat-text"><span className="stat-label">{label}</span><strong className="stat-value">{value}<small>{suffix}</small></strong>{note && <span className="stat-note">{note}</span>}</div>
  </div>
}

export function LineChart({ data = [], color = 'var(--accent)', height = 160 }) {
  if (!data.length) return <div className="chart-empty">No data</div>
  const width = 600
  const values = data.map((d) => Number(d.value ?? d.amount ?? 0))
  const max = Math.max(...values, 1) * 1.15
  const points = values.map((v, i) => [12 + (i * (width - 24)) / Math.max(1, values.length - 1), height - 18 - (v / max) * (height - 34)])
  const line = points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const area = `${line} L${points.at(-1)[0].toFixed(1)},${height - 18} L${points[0][0].toFixed(1)},${height - 18} Z`
  return <svg className="line-chart" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
    {[0.25, 0.5, 0.75].map((f) => <line key={f} x1="12" x2={width - 12} y1={height * f} y2={height * f} stroke="var(--border)" strokeWidth="1" strokeDasharray="4 5" />)}
    <path d={area} fill={color} opacity="0.10" />
    <path d={line} fill="none" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    {points.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={i === points.length - 1 ? 4 : 2.6} fill="var(--surface)" stroke={color} strokeWidth="2" />)}
  </svg>
}

export function BarChart({ data = [], valueKey = 'amount', labelKey = 'resource', color = 'var(--accent)' }) {
  if (!data.length) return <div className="chart-empty">No data</div>
  const max = Math.max(...data.map((d) => Number(d[valueKey] || 0)), 1)
  return <div className="bar-chart">{data.map((row) => <div className="bar-row" key={row[labelKey]}>
    <span className="bar-label">{row[labelKey]}</span>
    <div className="bar-track"><span style={{ width: `${(Number(row[valueKey] || 0) / max) * 100}%`, background: color }} /></div>
    <span className="bar-value">{Number(row[valueKey] || 0).toLocaleString()}</span>
  </div>)}</div>
}

export function Modal({ open, onClose, title, subtitle, children, wide = false }) {
  useEffect(() => {
    if (!open) return
    const onKey = (event) => event.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])
  if (!open) return null
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
    <div className={`modal ${wide ? 'modal-wide' : ''}`}>
      <header className="modal-head"><div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>
        <button className="icon-btn" onClick={onClose} aria-label="Close">×</button></header>
      <div className="modal-body">{children}</div>
    </div>
  </div>
}

export function Field({ label, hint, children, required }) {
  return <label className="field"><span className="field-label">{label}{required && <em> *</em>}{hint && <small>{hint}</small>}</span>{children}</label>
}

export function Empty({ icon = I.box, text = 'No data' }) {
  return <div className="empty"><span>{icon()}</span><p>{text}</p></div>
}

export function Toasts({ items }) {
  return <div className="toasts">{items.map((item) => <div key={item.id} className={`toast toast-${item.tone || 'success'}`}>{item.tone === 'error' ? I.warning() : I.check()}<span>{item.text}</span></div>)}</div>
}

export const fmtMoney = (value, currency = 'CNY') => `${currency === 'CNY' ? '¥' : ''}${Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`
export const fmtNumber = (value) => Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })
// Card counts can be fractional once slices are in play: 16, 3.5, 0.14.
export const fmtCards = (value) => {
  const number = Number(value || 0)
  if (!Number.isFinite(number)) return '0'
  if (Number.isInteger(number)) return String(number)
  return number >= 1 ? number.toFixed(1) : number.toFixed(2).replace(/0$/, '')
}
