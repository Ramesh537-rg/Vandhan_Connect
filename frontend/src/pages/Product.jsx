import { useState } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { api, money, when, thumb } from '../api'
import { useLoad, Async, useApp, Badge, useAction, Pager, Empty } from '../ui'

export default function Product() {
  const { id } = useParams()
  const { user, t } = useApp()
  const nav = useNavigate()
  const q = useLoad(() => api(`/products/${id}`), [id])
  const [page, setPage] = useState(1)
  const rv = useLoad(() => api(`/products/${id}/reviews?page=${page}&per_page=5`), [id, page])
  const [qty, setQty] = useState(1)
  const [act, Box] = useAction()
  const [report, setReport] = useState(null)
  const [cur, setCur] = useState(0)

  const add = (p) => act(async () => {
    if (!user) return nav('/login')
    await api('/cart/items', { method: 'PUT', body: { product_id: p.id, quantity: Number(qty) } })
  }, 'Added to your cart.')
  const sendReport = (p) => act(async () => {
    await api('/tickets', { method: 'POST', body: { type: 'report', subject: `Report: ${p.name}`, message: report, product_id: p.id } }); setReport(null)
  }, 'Thanks — our team will review this listing.')

  return <Async q={q}>{(p) => (
    <div className="split">
      <div className="stack">
        {p.photos.length ? <>
          <div className="gallery-main"><img src={thumb(p.photos[cur] || p.photos[0], 900)} alt={p.name} /></div>
          {p.photos.length > 1 && <div className="gallery">{p.photos.map((u, i) => <button key={u} type="button" className="thumb" aria-current={i === cur} aria-label={`Show photo ${i + 1}`} onClick={() => setCur(i)}><img src={thumb(u, 160)} alt="" loading="lazy" /></button>)}</div>}</> : <Empty>No photos yet</Empty>}
        <h1>{p.name}</h1>
        <p>{p.description || 'No description provided.'}</p>
        <div className="card">
          <h3>Where it comes from</h3>
          <p className="small">{[p.origin.region, p.origin.district, p.origin.state].filter(Boolean).join(', ') || 'Not stated'}
            {p.origin.harvest_season && <> · Harvest: {p.origin.harvest_season}</>}{p.origin.method && <> · {p.origin.method}</>}</p>
          {p.traceability && <p className="small">Resold by dealer {p.vendor.name}. Originally sourced from {p.traceability.source_seller}.</p>}
          <p className="small">{p.verified ? <><Badge v="verified" /> Checked by Vandhan: {p.verification_evidence.map((e) => e.type.replaceAll('_', ' ')).join(', ')}</> : 'Not independently verified. Origin details are supplied by the seller.'}</p>
        </div>
        <h2>Reviews</h2>
        <Async q={rv} empty="No reviews yet.">{(d) => <>{d.items.map((r) => <div key={r.id} className="card"><b>{'★'.repeat(r.rating)}</b> <span className="small muted">{r.reviewer} · {when(r.created_at)}</span><p>{r.comment}</p></div>)}<Pager data={d} page={page} setPage={setPage} /></>}</Async>
      </div>
      <aside className="card stack" style={{ alignSelf: 'start' }}>
        <div className="price" style={{ fontSize: '1.6rem' }}>{money(p.retail_price)} <span className="small muted">/ {p.unit}</span></div>
        <div><span className="badge">{p.vendor.role === 'dealer' ? 'Dealer' : 'Seller'}</span> Sold by <Link to={`/?vendor=${p.vendor.id}`}>{p.vendor.name}</Link><div className="small muted">{p.vendor.district}{p.vendor.state ? `, ${p.vendor.state}` : ''}</div>
          {p.vendor.service_area && <div className="small muted">Delivery area: {p.vendor.service_area}</div>}</div>
        <div>{p.stock > 0 && p.status === 'active' ? <Badge v={p.stock_level === 'low' ? 'low' : 'active'} /> : <Badge v="out_of_stock" />} <span className="small muted">{p.stock > 0 ? `${t('In stock')}: ${p.stock} ${p.unit}${p.stock_level === 'low' ? ' (running low)' : ''}` : 'Out of stock'}</span></div>
        {(!user || user.role === 'customer') && p.stock > 0 && p.status === 'active' && <>
          <div><label htmlFor="qty">{t('Quantity')} ({p.unit})</label><input id="qty" type="number" min="1" max={p.stock} value={qty} onChange={(e) => setQty(e.target.value)} /></div>
          <button className="btn honey" onClick={() => add(p)}>{t('Add to cart')}</button></>}
        {user && user.role !== 'customer' && <p className="small muted">Log in with a customer account to buy retail.</p>}
        <Box />
        {user && (report === null ? <button className="btn sm ghost" onClick={() => setReport('')}>Report this listing</button> :
          <div className="stack"><textarea rows="3" placeholder="What is wrong with this listing?" value={report} onChange={(e) => setReport(e.target.value)} /><button className="btn sm danger" disabled={report.length < 5} onClick={() => sendReport(p)}>Send report</button></div>)}
      </aside>
    </div>
  )}</Async>
}
