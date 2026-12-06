import { createContext, useContext, useEffect, useState, useCallback, useId } from 'react'
import { api, when, thumb } from './api'

export const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)
// Translates a label; falls back to the English text when there is no provider or no translation.
export const useT = () => useContext(Ctx)?.t || ((k) => k)

export function useLoad(fn, deps = []) {
  const [state, set] = useState({ data: null, error: null, loading: true })
  const run = useCallback(async () => {
    set((s) => ({ ...s, loading: true }))
    try { set({ data: await fn(), error: null, loading: false }) }
    catch (e) { set({ data: null, error: e.message, loading: false }) }
  }, deps) // eslint-disable-line
  useEffect(() => { run() }, [run])
  return { ...state, reload: run }
}

// run an action, surface errors/success inline
export function useAction() {
  const [msg, setMsg] = useState(null)
  const act = async (fn, ok) => {
    setMsg(null)
    try { const r = await fn(); if (ok) setMsg({ ok: ok }); return r }
    catch (e) { setMsg({ err: e.message }); return null }
  }
  const Box = () => (msg?.err ? <div className="err" role="alert">{msg.err}</div> : msg?.ok ? <div className="ok-msg" role="status">{msg.ok}</div> : null)
  return [act, Box, setMsg]
}

const TONE = { active: 'ok', approved: 'ok', delivered: 'ok', paid: 'ok', resolved: 'ok', on_credit: 'ok', credit_settled: 'ok', refunded: 'ok', returned: 'warn', requested: 'warn', confirmed: 'ok', verified: 'ok',
  pending_review: 'warn', pending_payment: 'warn', pending_verification: 'warn', submitted: 'warn', under_review: 'warn', open: 'warn', refund_pending: 'warn', credit_pending: 'warn', cod_pending: 'warn',
  suspended: 'bad', rejected: 'bad', cancelled: 'bad', delivery_failed: 'bad', failed: 'bad', closed: 'bad', out_of_stock: 'bad', low: 'warn', in_stock: 'ok', out: 'bad' }
export function Badge({ v }) {
  const t = useT()
  return <span className={'badge ' + (TONE[v] || '')}>{t(String(v ?? '').replaceAll('_', ' '))}</span>
}

export function Loading() {
  const t = useT()
  return <p className="muted" role="status">{t('Loading…')}</p>
}
export const Empty = ({ children }) => <div className="empty">{children}</div>
export const ErrorBox = ({ error, retry }) => error ? <div className="err" role="alert">{error} {retry && <button className="btn sm ghost" onClick={retry}>Try again</button>}</div> : null

export function Async({ q, children, empty }) {
  const t = useT()
  if (q.loading && !q.data) return <Loading />
  if (q.error) return <ErrorBox error={q.error} retry={q.reload} />
  if (empty && q.data?.items && !q.data.items.length) return <Empty>{t(empty)}</Empty>
  return children(q.data)
}

export function Pager({ data, page, setPage }) {
  if (!data || data.pages <= 1) return null
  const t = useT()
  return <div className="pager"><button className="btn sm ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('Previous')}</button>
    <span className="small muted">{t('Page')} {data.page} / {data.pages}</span>
    <button className="btn sm ghost" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>{t('Next')}</button></div>
}

export function Field({ label, children, full }) {
  const t = useT()
  return <div className={full ? 'full' : ''}><label>{t(label)}{children}</label></div>
}
export function Input({ label, full, id, ...p }) {
  const auto = useId(); const iid = id || auto
  const t = useT()
  return <div className={full ? 'full' : ''}><label htmlFor={iid}>{t(label)}</label><input id={iid} {...p} /></div>
}
export function Select({ label, full, options, ...p }) {
  const t = useT()
  return <div className={full ? 'full' : ''}><label>{t(label)}</label><select {...p}>{options.map((o) => Array.isArray(o) ? <option key={o[0]} value={o[0]}>{t(o[1])}</option> : <option key={o}>{t(o)}</option>)}</select></div>
}
export function Tabs({ tabs, tab, setTab }) {
  const t = useT()
  return <div className="tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{t(l)}</button>)}</div>
}
export function Timeline({ items }) {
  const t = useT()
  return <ul className="timeline">{items.map((h, i) => <li key={i}><b>{t(h.status.replaceAll('_', ' '))}</b> <span className="muted small">{when(h.at)}{h.note ? ' · ' + h.note : ''}</span></li>)}</ul>
}

export function Photo({ p }) {
  return <div className="ph">{p.photos?.[0] ? <img src={thumb(p.photos[0])} alt={p.name} loading="lazy" /> : <span aria-hidden="true">{p.name[0]}</span>}</div>
}

export const useForm = (init) => {
  const [v, set] = useState(init)
  return [v, (k) => (e) => set({ ...v, [k]: e.target ? e.target.value : e }), set]
}
