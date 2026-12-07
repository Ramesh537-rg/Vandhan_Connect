import { Link } from 'react-router-dom'
import { Package } from 'lucide-react'
import { money, when } from '../api'
import { Badge, useApp } from '../ui'

export const firstName = (u) => (u?.name || '').trim().split(/\s+/)[0] || 'there'
export const initials = (n = '') => n.trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() || '').join('')
export const humanize = (s = '') => String(s).replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
export const count = (arr, fn) => arr.filter(fn).length
export const sum = (arr, fn) => arr.reduce((s, x) => s + (Number(fn(x)) || 0), 0)

/** Counts items per day for the last n days, using the given timestamp field. */
export function lastDays(items, field = 'created_at', n = 7) {
  const days = []
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(start)
    d.setDate(start.getDate() - i)
    days.push({ key: d.toDateString(), label: d.toLocaleDateString(`${document.documentElement.lang || 'en'}-IN`, { weekday: 'short' }), value: 0 })
  }
  for (const it of items) {
    if (!it[field]) continue
    const day = days.find((d) => d.key === new Date(it[field]).toDateString())
    if (day) day.value++
  }
  return days
}

export function Hero({ eyebrow, title, text, actions }) {
  const { t } = useApp()
  return (
    <section className="dash-hero">
      <div className="dash-hero-copy">
        {eyebrow && <span className="dash-eyebrow">{t(eyebrow)}</span>}
        <h1>{t(title)}</h1>
        {text && <p>{t(text)}</p>}
        {actions && <div className="dash-hero-actions">{actions}</div>}
      </div>
      <figure className="dash-hero-photo">
        <img src="/community-market.jpg" alt={t('A forest produce seller arranging fresh harvest at a local market.')} />
        <figcaption>{t('Fresh from our communities')}</figcaption>
      </figure>
    </section>
  )
}

export function Stat({ label, value, hint, icon: Icon, tone = '', hero = false, to }) {
  const { t } = useApp()
  const inner = (
    <>
      <div className="dash-stat-top">
        <span className="dash-stat-label">{t(label)}</span>
        {Icon && (
          <span className={`dash-chip ${tone}`}>
            <Icon size={18} strokeWidth={2} aria-hidden="true" />
          </span>
        )}
      </div>
      <div className="dash-stat-value">{value}</div>
      {hint && <div className="dash-stat-hint">{t(hint)}</div>}
    </>
  )
  const cls = `dash-stat${hero ? ' hero' : ''}`
  return to ? <Link to={to} className={cls}>{inner}</Link> : <div className={cls}>{inner}</div>
}

export function StatRow({ cards }) {
  return (
    <div className="dash-stats">
      {cards.map((c) => (
        <Stat key={c.label} {...c} />
      ))}
    </div>
  )
}

export function Panel({ title, action, children, className = '' }) {
  const { t } = useApp()
  return (
    <section className={`dash-panel ${className}`}>
      <div className="dash-phead">
        <h2>{t(title)}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}

export function Notice({ title, text, action }) {
  const { t } = useApp()
  return (
    <section className="dash-panel dash-notice">
      <h2>{t(title)}</h2>
      <p>{t(text)}</p>
      {action}
    </section>
  )
}

export function Bars({ data }) {
  const max = Math.max(1, ...data.map((d) => d.value))
  return (
    <div className="dash-bars" role="img" aria-label={data.map((d) => `${d.label} ${d.value}`).join(', ')}>
      {data.map((d, i) => (
        <div key={`${d.label}-${i}`} className={`dash-bar${d.value === max && max > 0 ? ' hi' : ''}`} title={`${d.label}: ${d.value}`}>
          <b>{d.value || ''}</b>
          <i style={{ height: `${Math.max(d.value ? 8 : 4, (d.value / max) * 130)}px`, opacity: d.value ? undefined : 0.18 }} />
          <span>{d.label}</span>
        </div>
      ))}
    </div>
  )
}

export function HBars({ rows, total }) {
  const { t } = useApp()
  if (!rows.length) return <p className="muted">No data yet.</p>
  const base = Math.max(1, total ?? Math.max(...rows.map((r) => r.value), 1))
  return (
    <div>
      {rows.map((r) => (
        <div className="dash-hrow" key={r.label}>
          <span>{t(r.label)}</span>
          <span className="dash-track">
            <i style={{ width: `${Math.min(100, (r.value / base) * 100)}%` }} />
          </span>
          <b>{r.value}</b>
        </div>
      ))}
    </div>
  )
}

export function Gauge({ pct, label }) {
  const { t } = useApp()
  const p = Math.max(0, Math.min(100, Math.round(pct || 0)))
  const D = 'M18 110a92 92 0 0 1 184 0'
  return (
    <div className="dash-gauge">
      <svg viewBox="0 0 220 124" aria-hidden="true">
        <path d={D} pathLength={100} fill="none" strokeWidth={22} strokeLinecap="round" style={{ stroke: 'var(--g100)' }} />
        <path d={D} pathLength={100} fill="none" strokeWidth={22} strokeLinecap="round" style={{ stroke: 'var(--g700)', strokeDasharray: `${p} 100`, transition: 'stroke-dasharray .9s ease' }} />
      </svg>
      <div className="dash-gauge-center">
        <b>{p}%</b>
        <span className="muted small">{t(label)}</span>
      </div>
    </div>
  )
}

export function OrderList({ items, linkable = false, empty = 'No orders yet.' }) {
  const { t } = useApp()
  if (!items.length) return <p className="muted">{t(empty)}</p>
  return (
    <ul className="dash-list">
      {items.map((o) => {
        const body = (
          <>
            <span className="dash-chip">
              <Package size={17} aria-hidden="true" />
            </span>
            <span className="dash-grow">
              <b>{o.order_no}</b>
              <span className="small muted">{when(o.created_at)}</span>
            </span>
            <span className="dash-right">
              <b>{money(o.total)}</b>
              <Badge v={o.status} />
            </span>
          </>
        )
        return <li key={o.id}>{linkable ? <Link className="dash-row" to={`/orders/${o.id}`}>{body}</Link> : <div className="dash-row">{body}</div>}</li>
      })}
    </ul>
  )
}
