import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qs, money } from '../api'
import { useLoad, Async, Pager, Photo, Badge, useApp, Input, Select } from '../ui'

export function ProductCard({ p }) {
  const { t } = useApp()
  return (
    <Link to={`/product/${p.id}`} className="card product">
      <Photo p={p} />
      <div className="body">
        <strong>{p.name}</strong>
        <div className="small muted"><span className="badge">{p.vendor.role === 'dealer' ? t('Dealer') : t('Seller')}</span> {p.vendor.name}{p.vendor.district ? ` · ${p.vendor.district}` : ''}</div>
        <div className="row"><span className="price">{money(p.retail_price)}<span className="small muted"> / {p.unit}</span></span>
          {p.verified && <Badge v="verified" />}</div>
        <div className="small">{p.stock_level === 'out' ? <Badge v="out" /> : p.stock_level === 'low' ? <Badge v="low" /> : <span className="muted">{t('In stock')}</span>}{p.stock_level === 'out' ? ' Out of stock' : p.stock_level === 'low' ? ` Only ${p.stock} ${p.unit} left` : ''}</div>
        {p.rating && <div className="small">★ {p.rating} ({p.rating_count})</div>}
        {p.traceability && <div className="small muted">Resold by dealer · source: {p.traceability.source_seller}</div>}
      </div>
    </Link>
  )
}

export default function Market() {
  const { user } = useApp()
  return user ? <Catalog /> : <WelcomeMarket />
}

function WelcomeMarket() {
  const { t } = useApp()
  return (
    <section className="welcome-market">
      <div className="welcome-copy">
        <span className="welcome-kicker">{t('Forest products, community first')}</span>
        <h1>{t('Forest produce, straight from the source')}</h1>
        <p>{t('Buy honey, tamarind, mahua and more from forest-community sellers, or source in bulk as an approved dealer.')}</p>
        <div className="row">
          <Link className="btn honey" to="/login">{t('Login to explore products')}</Link>
          <Link className="btn ghost" to="/register">{t('Create an account')}</Link>
        </div>
      </div>
      <div className="welcome-photos" aria-label={t('Forest products')}>
        <figure className="welcome-photo welcome-photo-forest">
          <img src="https://images.unsplash.com/photo-1473448912268-2022ce9509d8?auto=format&fit=crop&w=1000&q=85" alt={t('Green forest')} />
          <figcaption>{t('From the forest')}</figcaption>
        </figure>
        <figure className="welcome-photo welcome-photo-honey">
          <img src="https://images.unsplash.com/photo-1587049352851-8d4e89133924?auto=format&fit=crop&w=700&q=85" alt={t('Forest honey')} />
          <figcaption>{t('Wild honey')}</figcaption>
        </figure>
        <figure className="welcome-photo welcome-photo-produce">
          <img src="https://images.unsplash.com/photo-1605000797499-95a51c5269ae?auto=format&fit=crop&w=700&q=85" alt={t('Fresh forest produce')} />
          <figcaption>{t('Community harvest')}</figcaption>
        </figure>
      </div>
    </section>
  )
}

function Catalog() {
  const { t } = useApp()
  const [f, setF] = useState({ q: '', category: '', sort: '', min_price: '', max_price: '', seller_type: '', availability: '' })
  const [sp] = useSearchParams()
  const [applied, setApplied] = useState({ ...f, vendor_id: sp.get('vendor') || '' })
  const [page, setPage] = useState(1)
  const cats = useLoad(() => api('/categories'), [])
  const q = useLoad(() => api('/products' + qs({ ...applied, page, per_page: 12 })), [applied, page])
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  return (
    <>
      <form className="filters" onSubmit={(e) => { e.preventDefault(); setPage(1); setApplied({ ...f, vendor_id: applied.vendor_id }) }}>
        <Input label={t('Search')} value={f.q} onChange={set('q')} placeholder={t('Honey, tamarind…')} />
        <Select label="Category" value={f.category} onChange={set('category')} options={[['', 'All'], ...(cats.data?.categories || []).map((c) => [c, c.replaceAll('_', ' ')])]} />
        <Select label="Sort" value={f.sort} onChange={set('sort')} options={[['', 'Newest'], ['price_asc', 'Price: low to high'], ['price_desc', 'Price: high to low']]} />
        <Select label="Sold by" value={f.seller_type} onChange={set('seller_type')} options={[['', 'Sellers and dealers'], ['seller', 'Sellers only'], ['dealer', 'Dealers only']]} />
        <Select label="Availability" value={f.availability} onChange={set('availability')} options={[['', 'In stock only'], ['all', 'Include sold out']]} />
        <Input label="Min ₹" type="number" min="0" value={f.min_price} onChange={set('min_price')} />
        <div className="row" style={{ alignItems: 'end' }}><Input label="Max ₹" type="number" min="0" value={f.max_price} onChange={set('max_price')} /><button className="btn">{t('Search')}</button></div>
      </form>
      <Async q={q} empty="No products match these filters. Try clearing the search.">
        {(d) => <><div className="grid">{d.items.map((p) => <ProductCard key={p.id} p={p} />)}</div><Pager data={d} page={page} setPage={setPage} /></>}
      </Async>
    </>
  )
}
