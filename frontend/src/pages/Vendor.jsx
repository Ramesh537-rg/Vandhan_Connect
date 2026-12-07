import { useState, useEffect } from 'react'
import { api, money, when, qs, uploadImage, uploadDocument, thumb } from '../api'
import { useApp, useLoad, Async, Badge, useAction, Tabs, Input, Select, Timeline, Pager, Empty, Photo, useForm } from '../ui'
import { MyOrders } from './Buyer'
import OrderChat from './OrderChat'

export default function Vendor() {
  const { user, t } = useApp()
  const isDealer = user.role === 'dealer'
  const [tab, setTab] = useState(isDealer ? 'wholesale' : 'listings')
  if (!user.approved) return <Application />
  const tabs = isDealer ? [['wholesale', 'Find wholesale stock'], ['purchases', 'My bulk purchases'], ['inventory', t('Inventory')], ['ledger', 'Stock ledger'], ['listings', 'My resale listings'], ['orders', 'Customer orders'], ['credit', 'Credit account'], ['profile', 'Business profile']]
    : [['listings', t('Listings')], ['ledger', 'Stock history'], ['orders', 'Orders'], ['profile', 'Business profile']]
  return <><h1>{t(isDealer ? 'Dealer workspace' : 'Seller workspace')}</h1><Tabs tabs={tabs} tab={tab} setTab={setTab} />
    {tab === 'listings' && <Listings dealer={isDealer} />}{tab === 'orders' && <VendorOrders />}{tab === 'profile' && <Application />}
    {tab === 'wholesale' && <Wholesale />}{tab === 'credit' && <CreditAccount />}{tab === 'purchases' && <MyOrders type="wholesale" />}{tab === 'inventory' && <Inventory />}{tab === 'ledger' && <Ledger />}</>
}

// ---------- application / profile ----------
function Application() {
  const { user, refresh } = useApp()
  const q = useLoad(() => api('/applications/me'), [])
  const [v, setV] = useState(null)
  const [act, Box] = useAction()
  return <Async q={q}>{(a) => {
    const p = v || { business_name: '', contact_phone: user.phone, address: { line1: '', district: '', state: 'Telangana', pincode: '' }, id_proof_type: 'aadhaar', id_proof_number: '', licence_number: '', gst_number: '', service_area: '', about: '', document_ids: [], ...a.profile }
    const locked = !['draft', 'rejected'].includes(a.status)
    const on = (k) => (e) => setV({ ...p, [k]: e.target.value })
    const onA = (k) => (e) => setV({ ...p, address: { ...p.address, [k]: e.target.value } })
    const save = () => act(async () => { await api('/applications/me', { method: 'PUT', body: p }); setV(null); q.reload() }, 'Draft saved.')
    const submit = () => act(async () => { await api('/applications/me', { method: 'PUT', body: p }); await api('/applications/me/submit', { method: 'POST' }); setV(null); q.reload(); refresh() }, 'Application submitted for review.')
    const doc = (f) => f && act(async () => { const r = await uploadDocument(f); setV({ ...p, document_ids: [...p.document_ids, r.id] }) }, 'Document uploaded.')
    return <div className="stack">
      <div className="card row"><h2 className="grow">{user.role === 'dealer' ? 'Dealer' : 'Seller'} application</h2><Badge v={a.status} /></div>
      {a.status === 'rejected' && <div className="err">Your application was rejected: {a.decision_note}. Update your details and submit again.</div>}
      {['submitted', 'under_review'].includes(a.status) && <div className="ok-msg">Thanks. An admin is reviewing your application. You can start selling once it is approved.</div>}
      {a.status === 'suspended' && <div className="err">Your account is suspended. Contact support from the Account page.</div>}
      <fieldset disabled={locked} style={{ border: 0, padding: 0 }}><div className="card form">
        <Input label="Business or trade name" value={p.business_name} onChange={on('business_name')} /><Input label="Business mobile" value={p.contact_phone} onChange={on('contact_phone')} />
        <Input label="Address" full value={p.address.line1} onChange={onA('line1')} /><Input label="District" value={p.address.district} onChange={onA('district')} />
        <Input label="State" value={p.address.state} onChange={onA('state')} /><Input label="PIN code" value={p.address.pincode} onChange={onA('pincode')} />
        <Select label="ID proof type" value={p.id_proof_type} onChange={on('id_proof_type')} options={[['aadhaar', 'Aadhaar'], ['pan', 'PAN'], ['voter_id', 'Voter ID'], ['driving_licence', 'Driving licence']]} />
        <Input label="ID proof number" value={p.id_proof_number} onChange={on('id_proof_number')} />
        <Input label="Forest produce permit / licence no. (if any)" value={p.licence_number || ''} onChange={on('licence_number')} /><Input label="GST number (if any)" value={p.gst_number || ''} onChange={on('gst_number')} />
        <Input label="Service / delivery area (shown on your listings)" full value={p.service_area || ''} onChange={on('service_area')} placeholder="e.g. Telangana and Andhra Pradesh" />
        <div className="full"><label>About your business (shown publicly)</label><textarea rows="3" maxLength={500} value={p.about || ''} onChange={on('about')} /></div>
        <div className="full"><label>Supporting documents (JPG, PNG or PDF; visible only to you and admins)</label><input type="file" accept="image/*,.pdf" onChange={(e) => doc(e.target.files[0])} /><p className="small muted">{p.document_ids.length} document(s) attached</p></div>
      </div></fieldset>
      <Box />{!locked && <div className="row"><button className="btn ghost" onClick={save}>Save draft</button><button className="btn honey" onClick={submit}>Submit for approval</button></div>}
    </div>
  }}</Async>
}

// ---------- listings ----------
const tiersToText = (t) => (t || []).map((x) => `${x.min_qty}:${x.price}`).join(', ')
const textToTiers = (s) => s.split(',').map((x) => x.trim()).filter(Boolean).map((x) => { const [q, p] = x.split(':'); return { min_qty: Number(q), price: Number(p) } })
const IMG = 'image/jpeg,image/png,image/webp'

function Listings({ dealer }) {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [panel, setPanel] = useState(null) // { mode: 'create' } | { mode: 'edit' | 'stock', id }
  const q = useLoad(() => api('/vendor/products' + qs({ page, status })), [page, status])
  const [act, Box] = useAction()
  const call = (id, path, body, ok) => act(async () => { await api(`/vendor/products/${id}/${path}`, { method: 'POST', body: body || {} }); q.reload() }, ok)
  const close = () => { setPanel(null); q.reload() }
  return <div className="stack">
    <div className="row"><select aria-label="Filter by status" value={status} onChange={(e) => { setPage(1); setStatus(e.target.value) }}><option value="">All statuses</option>
      {['draft', 'pending_review', 'active', 'rejected', 'paused', 'out_of_stock', 'archived'].map((s) => <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>)}</select>
      <span className="grow" /><button className="btn honey" onClick={() => setPanel(panel?.mode === 'create' ? null : { mode: 'create' })}>{panel?.mode === 'create' ? 'Close form' : dealer ? 'Create resale listing' : 'Create listing'}</button></div>
    {panel?.mode === 'create' && <ListingForm dealer={dealer} done={close} cancel={() => setPanel(null)} />}<Box />
    <Async q={q} empty={dealer ? 'No resale listings. Receive a bulk order, then list that stock here.' : 'No listings yet. Create your first listing.'}>{(d) => {
      const target = panel && panel.mode !== 'create' ? d.items.find((p) => p.id === panel.id) : null
      return <>
      {target && panel.mode === 'edit' && <ListingForm key={target.id} dealer={dealer} product={target} done={close} cancel={() => setPanel(null)} />}
      {target && panel.mode === 'stock' && <StockPanel key={target.id} dealer={dealer} p={target} done={close} cancel={() => setPanel(null)} />}
      <div className="tablewrap"><table><thead><tr><th>Product</th><th>Price</th><th>Stock</th><th>Status</th><th>Actions</th></tr></thead><tbody>{d.items.map((p) => <tr key={p.id}>
        <td><b>{p.name}</b><div className="small muted">{p.category.replaceAll('_', ' ')}{p.wholesale_enabled && ` · wholesale ${money(p.wholesale_price)} (min ${p.moq})`}</div>{p.rejection_reason && <div className="small err">Rejected: {p.rejection_reason}</div>}</td>
        <td>{money(p.retail_price)} / {p.unit}</td><td>{p.stock} {p.unit}{p.stock <= d.low_stock_threshold && p.status === 'active' && <span className="badge warn">low</span>}</td><td><Badge v={p.status} /></td>
        <td className="row">                {['draft', 'pending_review', 'rejected'].includes(p.status) && <button className="btn sm" onClick={() => call(p.id, 'submit', null, 'Published and available to buyers.')}>Publish</button>}
          {['active', 'out_of_stock'].includes(p.status) && <button className="btn sm ghost" onClick={() => call(p.id, 'pause', null, 'Paused.')}>Pause</button>}
          {p.status === 'paused' && <button className="btn sm ghost" onClick={() => call(p.id, 'resume', null, 'Resumed.')}>Resume</button>}
          {p.status !== 'archived' && <><button className="btn sm ghost" onClick={() => setPanel({ mode: 'edit', id: p.id })}>Edit</button>
            <button className="btn sm ghost" onClick={() => setPanel({ mode: 'stock', id: p.id })}>Stock</button>
            <button className="btn sm danger" onClick={() => confirm('Archive this listing? This cannot be undone.') && call(p.id, 'archive', null, 'Archived.')}>Archive</button></>}</td></tr>)}</tbody></table></div>
      <Pager data={d} page={page} setPage={setPage} /></>}}</Async></div>
}

function ListingForm({ dealer, product, done, cancel }) {
  const { t } = useApp()
  const edit = !!product
  const cats = useLoad(() => api('/categories'), [])
  const inv = useLoad(() => (dealer && !edit ? api('/dealer/inventory?per_page=50') : Promise.resolve({ items: [] })), [dealer, edit])
  const o = product?.origin || {}
  const [v, on, set] = useForm({ name: product?.name || '', description: product?.description || '', category: product?.category || 'honey', unit: product?.unit || 'kg',
    retail_price: product?.retail_price ?? '', stock: product?.stock ?? '', wholesale_enabled: !!product?.wholesale_enabled, wholesale_price: product?.wholesale_price ?? '', moq: product?.moq ?? '',
    tiers: tiersToText(product?.price_tiers), region: o.region || '', district: o.district || '', state: o.state || 'Telangana', season: o.harvest_season || '', inventory_id: '', quantity: '' })
  const [photos, setPhotos] = useState(product?.photos || [])
  const [act, Box] = useAction()
  const addPhoto = (f) => f && act(async () => { const r = await uploadImage(f); setPhotos((ph) => [...ph, r.url]) })
  const cover = (u) => setPhotos([u, ...photos.filter((x) => x !== u)])
  const drop = (u) => setPhotos(photos.filter((x) => x !== u))
  const wholesale = v.wholesale_enabled ? { wholesale_enabled: true, wholesale_price: Number(v.wholesale_price), moq: Number(v.moq), price_tiers: textToTiers(v.tiers) } : { wholesale_enabled: false }
  const save = (e) => { e.preventDefault(); act(async () => {
    if (edit) {
      const body = dealer ? { name: v.name, description: v.description, retail_price: Number(v.retail_price) }
        : { name: v.name, description: v.description, category: v.category, unit: v.unit, retail_price: Number(v.retail_price), photos,
            origin: { region: v.region, district: v.district, state: v.state, harvest_season: v.season }, ...wholesale, ...(product.status === 'draft' ? { stock: Number(v.stock) } : {}) }
      await api(`/vendor/products/${product.id}`, { method: 'PUT', body })
    } else {
      const body = dealer ? { inventory_id: v.inventory_id, quantity: Number(v.quantity), retail_price: Number(v.retail_price), name: v.name || undefined, description: v.description }
        : { name: v.name, description: v.description, category: v.category, unit: v.unit, retail_price: Number(v.retail_price), stock: Number(v.stock), photos,
            origin: { region: v.region, district: v.district, state: v.state, harvest_season: v.season }, ...(v.wholesale_enabled ? wholesale : {}) }
      await api('/vendor/products', { method: 'POST', body })
    }
    done() }) }
  const items = inv.data?.items?.filter((i) => i.available > 0) || []
  const live = edit && product.status !== 'draft'
  return <form className="card" onSubmit={save}><h3>{edit ? `Edit ${product.name}` : dealer ? 'New resale listing' : 'New listing'}</h3>
    {live && <p className="small muted">{t('Changes to your listing are published immediately. Admins may pause listings or record verification separately.')}</p>}
    <div className="form">
    {dealer && !edit ? <><Select label="Stock to resell" required value={v.inventory_id} onChange={on('inventory_id')} options={[['', 'Choose received stock'], ...items.map((i) => [i.id, `${i.name}: ${i.available} ${i.unit} unlisted`])]} />
      <Input label="Quantity to list" type="number" min="1" required value={v.quantity} onChange={on('quantity')} /><Input label="Listing title (optional)" value={v.name} onChange={on('name')} />
      {!items.length && <p className="full small muted">You have no unlisted stock. Record a received bulk order first.</p>}</> :
      dealer ? <Input label="Listing title" required minLength={3} value={v.name} onChange={on('name')} /> :
      <><Input label="Product name" required minLength={3} value={v.name} onChange={on('name')} />
        <Select label="Category" value={v.category} onChange={on('category')} options={(cats.data?.categories || ['honey']).map((c) => [c, c.replaceAll('_', ' ')])} />
        <Select label="Unit of sale" disabled={live} value={v.unit} onChange={on('unit')} options={cats.data?.units || ['kg']} />
        <Input label={`Available quantity (${v.unit})`} type="number" min="0" required disabled={live} value={v.stock} onChange={on('stock')} />
        <Input label="Origin region (forest / area)" required value={v.region} onChange={on('region')} /><Input label="District" value={v.district} onChange={on('district')} />
        <Input label="State" value={v.state} onChange={on('state')} /><Input label="Harvest season" value={v.season} onChange={on('season')} /></>}
    <Input label={`Retail price (₹ per ${dealer ? 'unit' : v.unit})`} type="number" min="0.01" step="0.01" required value={v.retail_price} onChange={on('retail_price')} />
    <div className="full"><label>Description (source, quality, storage)</label><textarea rows="3" value={v.description} onChange={on('description')} /></div>
    {!dealer && <div className="full"><label>Product photos (JPG, PNG or WebP, at least 100 px, up to 8, 5 MB each). The first photo is the cover.</label>
      <input type="file" accept={IMG} disabled={photos.length >= 8} onChange={(e) => { addPhoto(e.target.files[0]); e.target.value = '' }} />
      <div className="gallery">{photos.map((u, i) => <div key={u} className="photo-edit"><img src={thumb(u, 160)} alt={`Photo ${i + 1}`} />{i === 0 && <span className="badge ok">Cover</span>}
        <div className="row">{i > 0 && <button type="button" className="btn sm ghost" onClick={() => cover(u)}>Make cover</button>}<button type="button" className="btn sm ghost" onClick={() => drop(u)}>Remove</button></div></div>)}</div></div>}
    {dealer && photos.length > 0 && <div className="full"><label>Original seller photos</label><div className="gallery">{photos.map((u, i) => <img key={u} src={thumb(u, 160)} alt={`Original product photo ${i + 1}`} />)}</div></div>}
    {!dealer && <><div className="full"><label><input type="checkbox" style={{ width: 'auto' }} checked={v.wholesale_enabled} onChange={(e) => set({ ...v, wholesale_enabled: e.target.checked })} /> {t('Offer wholesale to approved dealers')}</label></div>
      {v.wholesale_enabled && <><Input label="Wholesale price (₹ per unit, not above retail)" type="number" min="0.01" step="0.01" required value={v.wholesale_price} onChange={on('wholesale_price')} /><Input label="Minimum order quantity" type="number" min="1" required value={v.moq} onChange={on('moq')} />
        <Input label="Volume prices (optional): quantity:price, e.g. 50:270, 100:260" full value={v.tiers} onChange={on('tiers')} />
        <p className="full small muted">{t('Dealers see wholesale listings at 50 kg or litres (or equivalent). Sellers set the wholesale price and minimum order.')}</p></>}</>}
  </div><Box /><div className="row"><button className="btn">{edit ? t('Save changes') : t('Publish listing')}</button>{cancel && <button type="button" className="btn ghost" onClick={cancel}>{t('Cancel')}</button>}
    {!edit && <span className="small muted">{t('Listing will be published immediately. Approved dealers can place bulk orders when wholesale is enabled.')}</span>}</div></form>
}

function StockPanel({ p, dealer, done, cancel }) {
  const [v, on] = useForm({ delta: '', kind: 'adjustment', reason: '' })
  const [ev, setEv] = useState(null)
  const [act, Box] = useAction()
  const evidence = (f) => f && act(async () => { setEv((await uploadImage(f)).url) })
  const damaged = v.kind === 'damaged'
  const submit = (e) => { e.preventDefault(); act(async () => {
    const n = Number(v.delta)
    await api(`/vendor/products/${p.id}/adjust-stock`, { method: 'POST', body: { delta: damaged ? -Math.abs(n) : n, kind: v.kind, reason: v.reason || undefined, evidence_url: ev || undefined } }); done() }) }
  return <form className="card" onSubmit={submit}><h3>Stock: {p.name} <span className="small muted">(now {p.stock} {p.unit})</span></h3><div className="form">
    <Select label="What happened?" value={v.kind} onChange={on('kind')} options={[['adjustment', 'Add or remove stock (recount, restock)'], ['damaged', 'Damaged or lost goods (written off)']]} />
    <Input label={damaged ? `Units damaged (${p.unit})` : `Change in ${p.unit} (+ adds, − removes)`} type="number" required value={v.delta} onChange={on('delta')} />
    <Input label={damaged ? 'Reason' : 'Reason (optional)'} full required={damaged} maxLength={200} value={v.reason} onChange={on('reason')} />
    <div className="full"><label>Photo evidence{dealer && damaged ? ' (required)' : ' (optional)'}</label><input type="file" accept={IMG} onChange={(e) => evidence(e.target.files[0])} />{ev && <p className="small muted">Photo attached.</p>}</div>
    {dealer && !damaged && <p className="full small muted">Adding stock to a resale listing moves it from your unlisted inventory; removing it moves it back.</p>}
  </div><Box /><div className="row"><button className="btn">Save</button><button type="button" className="btn ghost" onClick={cancel}>Cancel</button></div></form>
}

// ---------- orders for this vendor ----------
function VendorOrders() {
  const [page, setPage] = useState(1)
  const [type, setType] = useState('')
  const q = useLoad(() => api('/vendor/orders' + qs({ page, type })), [page, type])
  const [act, Box] = useAction()
  const go = (id, path, body, ok) => act(async () => { await api(`/vendor/orders/${id}/${path}`, { method: 'POST', body }); q.reload() }, ok)
  return <div className="stack"><div><h2>Customer orders and chat</h2><p className="small muted">Open an order chat to read and reply to the buyer. Chats are private to the buyer and seller.</p></div>
    <div className="row"><select aria-label="Order type" value={type} onChange={(e) => { setPage(1); setType(e.target.value) }}><option value="">All orders</option><option value="retail">Retail</option><option value="wholesale">Wholesale</option></select></div><Box />
    <Async q={q} empty="No customer orders yet. Chats appear here with each order after a customer buys from your listings.">{(d) => <>{d.items.map((o) => <div key={o.id} className="card stack">
      <div className="row"><b className="grow">{o.order_no} <span className="small muted">· {o.type} · {when(o.created_at)}</span></b><Badge v={o.status} /><Badge v={o.payment?.status} /></div>
      <OrderChat orderId={o.id} />
      <div>{o.items.map((i) => `${i.name} × ${i.quantity} ${i.unit} @ ${money(i.unit_price)}`).join(', ')} — <b>{money(o.total)}</b></div>
      {o.shipping && <p className="small muted">Buyer: {o.shipping.name}, {o.shipping.phone} · {o.shipping.district}</p>}
      {o.return_request && <div className="stack">
        <div className="row"><b className="grow">Return request</b><Badge v={o.return_request.status} /></div>
        <p className="small">{o.return_request.reason}</p>
        {o.return_request.photo_url && <a className="small" href={o.return_request.photo_url} target="_blank" rel="noreferrer">View buyer's photo evidence</a>}
        {o.return_request.status === 'requested' && <div className="row">
          <button className="btn sm" onClick={() => go(o.id, 'return', { decision: 'approve' }, 'Return approved. Coordinate return shipping with the buyer in chat.')}>Approve return</button>
          <button className="btn sm danger" onClick={() => go(o.id, 'return', { decision: 'reject' }, 'Return request rejected.')}>Reject return</button>
        </div>}
        {o.return_request.status === 'approved' && <button className="btn sm" onClick={() => confirm('Confirm that you have physically received the returned goods?') && go(o.id, 'return/receive', {}, 'Return received and stock/refund workflow updated.')}>Mark returned goods received</button>}
        {o.return_request.seller_note && <p className="small muted">Your note: {o.return_request.seller_note}</p>}
      </div>}
      <div className="row">
        {o.payment?.status === 'credit_pending' && <><button className="btn sm" onClick={() => { const n = prompt('Credit period in days (1 to 90):', '30'); n && go(o.id, 'credit', { decision: 'accept', credit_days: Number(n) }, 'Credit terms accepted.') }}>Accept credit terms</button><button className="btn sm ghost" onClick={() => go(o.id, 'credit', { decision: 'reject' }, 'Declined.')}>Decline</button></>}
        {o.payment?.status === 'on_credit' && <button className="btn sm" onClick={() => go(o.id, 'credit-paid', {}, 'Recorded as received.')}>Mark credit payment received</button>}
        {o.payment?.due_date && <span className="small muted">Due {when(o.payment.due_date)}</span>}
        {o.status === 'confirmed' && <button className="btn sm" onClick={() => go(o.id, 'status', { status: 'preparing' }, 'Marked preparing.')}>Start preparing</button>}
        {o.status === 'preparing' && <button className="btn sm" onClick={() => go(o.id, 'status', { status: 'ready_for_pickup' }, 'Ready for pickup. Delivery partners can now accept it.')}>Ready for pickup</button>}
        {['confirmed', 'preparing'].includes(o.status) && <button className="btn sm danger" onClick={() => { const r = prompt('Reason for cancelling:'); r && go(o.id, 'cancel', { reason: r }, 'Order cancelled.') }}>Cancel</button>}
        {o.status === 'ready_for_pickup' && <span className="small muted">Delivery: {o.delivery.status}</span>}</div>
    </div>)}<Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}

// ---------- dealer: wholesale browse + inventory ----------
function Wholesale() {
  const [q0, setQ0] = useState('')
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/wholesale/products' + qs({ q: q0, page })), [q0, page])
  const me = useLoad(() => api('/me'), [])
  const [sel, setSel] = useState(null)
  const [qty, setQty] = useState('')
  const [method, setMethod] = useState('online')
  const [addr, setAddr] = useState('')
  const [quote, setQuote] = useState(null)
  const [qerr, setQerr] = useState('')
  const [act, Box] = useAction()
  // The server works out price tier, tax, shipping and total; the browser only displays them.
  useEffect(() => {
    setQuote(null); setQerr('')
    if (!sel || !qty) return undefined
    const t = setTimeout(() => api('/wholesale/quote' + qs({ product_id: sel.id, quantity: qty })).then(setQuote).catch((e) => setQerr(e.message)), 300)
    return () => clearTimeout(t)
  }, [sel, qty])
  const order = () => act(async () => { const r = await api('/wholesale/orders', { method: 'POST', body: { product_id: sel.id, quantity: Number(qty), payment_method: method, address_id: addr || undefined } }); setSel(null); window.location.assign(`/orders/${r.order.id}`) })
  return <div className="stack"><Input label="Search wholesale stock" value={q0} onChange={(e) => { setPage(1); setQ0(e.target.value) }} />
    <Async q={q} empty="No wholesale stock available right now.">{(d) => <><div className="grid">{d.items.map((p) => <div key={p.id} className="card product"><Photo p={p} /><div className="body"><b>{p.name}</b><div className="small muted">{p.vendor.name} · {p.vendor.district}</div>
      <div className="price">{money(p.wholesale_price)}<span className="small muted"> / {p.unit}</span></div><div className="small">Minimum {p.moq} {p.unit} · {p.stock} available</div>
      {p.price_tiers?.length > 0 && <div className="small muted">Volume prices: {p.price_tiers.map((t) => `${t.min_qty}+ ${p.unit} at ${money(t.price)}`).join(' · ')}</div>}
      <button className="btn sm honey" onClick={() => { setSel(p); setQty(String(p.moq)) }}>Place bulk order</button></div></div>)}</div><Pager data={d} page={page} setPage={setPage} /></>}</Async>
    {sel && <div className="card stack" role="dialog" aria-label="Bulk order"><h3>Bulk order: {sel.name}</h3><div className="form">
      <Input label={`Quantity (${sel.unit}, min ${sel.moq}, max ${sel.stock})`} type="number" min={sel.moq} max={sel.stock} value={qty} onChange={(e) => setQty(e.target.value)} />
      <Select label="Payment" value={method} onChange={(e) => setMethod(e.target.value)} options={[['online', 'Pay online now'], ['cash_on_delivery', 'Cash on delivery'], ['credit_terms', 'Request credit terms (seller must accept)']]} />
      <Select label="Ship to" full value={addr} onChange={(e) => setAddr(e.target.value)} options={[['', 'My approved business address'], ...(me.data?.addresses || []).map((a) => [a.id, `${a.label}: ${a.line1}, ${a.district}`])]} /></div>
      {qerr ? <div className="err" role="alert">{qerr}</div> : quote && <div className="small stack">
        <div>{qty} {sel.unit} × {money(quote.unit_price)}{quote.price_tier.label === 'tier' ? ` (volume price from ${quote.price_tier.min_qty} ${sel.unit})` : ''} = <b>{money(quote.subtotal)}</b></div>
        <div>Tax {quote.tax_percent}%: {money(quote.tax)} · Shipping: {money(quote.shipping)}</div><div>Total: <b>{money(quote.total)}</b></div></div>}
      <Box /><div className="row"><button className="btn honey" disabled={!quote} onClick={order}>Confirm order</button><button className="btn ghost" onClick={() => setSel(null)}>Cancel</button></div></div>}</div>
}

function Inventory() {
  const [page, setPage] = useState(1)
  const [adj, setAdj] = useState(null)
  const q = useLoad(() => api('/dealer/inventory?page=' + page), [page])
  return <div className="stack">{adj && <InventoryAdjust key={adj.id} lot={adj} done={() => { setAdj(null); q.reload() }} cancel={() => setAdj(null)} />}
    <Async q={q} empty="No inventory yet. Place a bulk order and record it as received when it arrives.">{(d) => <><div className="tablewrap"><table><thead><tr><th>Item</th><th>Received</th><th>Unlisted</th><th>In listings</th><th>Reserved</th><th>Sold</th><th>Returned</th><th>Damaged / lost</th><th>Unit cost</th><th>Received on</th><th /></tr></thead><tbody>
      {d.items.map((i) => <tr key={i.id}><td><b>{i.name}</b><div className="small muted">from order {i.order_id.slice(0, 6)}</div></td><td>{i.received_qty} {i.unit}</td><td>{i.available}</td><td>{i.listed}</td><td>{i.reserved}</td><td>{i.sold}</td><td>{i.returned}</td><td>{i.damaged + i.written_off}</td><td>{money(i.unit_cost)}</td><td className="small">{when(i.created_at)}</td>
        <td><button className="btn sm ghost" onClick={() => setAdj(i)}>Report damage / return</button></td></tr>)}</tbody></table></div><Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}

function InventoryAdjust({ lot, done, cancel }) {
  const [v, on] = useForm({ kind: 'damaged', quantity: '', reason: '' })
  const [ev, setEv] = useState(null)
  const [act, Box] = useAction()
  const evidence = (f) => f && act(async () => { setEv((await uploadImage(f)).url) })
  const need = v.kind !== 'adjustment'
  const submit = (e) => { e.preventDefault(); act(async () => { await api(`/dealer/inventory/${lot.id}/adjust`, { method: 'POST', body: { kind: v.kind, quantity: Number(v.quantity), reason: v.reason, evidence_url: ev || undefined } }); done() }) }
  return <form className="card" onSubmit={submit}><h3>{lot.name}: damage, returns and write-offs</h3><div className="form">
    <Select label="Type" value={v.kind} onChange={on('kind')} options={[['damaged', `Damaged goods (up to ${lot.available} unlisted)`], ['return', `Customer return (up to ${lot.returnable} from delivered orders)`], ['adjustment', 'Write-off for loss or shrinkage']]} />
    <Input label={`Quantity (${lot.unit})`} type="number" min="1" required value={v.quantity} onChange={on('quantity')} />
    <Input label="Reason" full required minLength={5} maxLength={200} value={v.reason} onChange={on('reason')} />
    <div className="full"><label>Photo evidence{need ? ' (required)' : ' (optional)'}</label><input type="file" accept={IMG} required={need && !ev} onChange={(e) => evidence(e.target.files[0])} />{ev && <p className="small muted">Photo attached.</p>}</div>
    <p className="full small muted">Stock can only enter your inventory by confirming a received bulk order, so adjustments here can only remove units, or restore units that customers returned.</p>
  </div><Box /><div className="row"><button className="btn">Record</button><button type="button" className="btn ghost" onClick={cancel}>Cancel</button></div></form>
}

const MOVES = ['opening', 'sale', 'dealer_bulk_sale', 'return', 'adjustment', 'damaged', 'received', 'listed', 'unlisted']

function Ledger() {
  const [page, setPage] = useState(1)
  const [type, setType] = useState('')
  const q = useLoad(() => api('/vendor/stock-movements' + qs({ page, type, per_page: 25 })), [page, type])
  return <div className="stack"><div className="row"><select aria-label="Filter by movement type" value={type} onChange={(e) => { setPage(1); setType(e.target.value) }}><option value="">All movements</option>
    {MOVES.map((m) => <option key={m} value={m}>{m.replaceAll('_', ' ')}</option>)}</select></div>
    <Async q={q} empty="No stock movements yet.">{(d) => <><div className="tablewrap"><table><thead><tr><th>When</th><th>Item</th><th>Movement</th><th>Change</th><th>Balance after</th><th>Reason</th><th>Evidence</th></tr></thead><tbody>
      {d.items.map((m) => <tr key={m.id}><td className="small">{when(m.at)}</td><td><b>{m.name || 'Removed item'}</b><div className="small muted">{m.scope}</div></td><td>{m.type.replaceAll('_', ' ')}</td>
        <td><b>{m.qty > 0 ? '+' : ''}{m.qty}</b></td><td>{m.balance_after ?? '—'}</td><td className="small">{m.reason}{m.order_id && <span className="muted"> · order {m.order_id.slice(0, 6)}</span>}</td>
        <td>{m.evidence_url ? <a href={m.evidence_url} target="_blank" rel="noreferrer">Photo</a> : ''}</td></tr>)}</tbody></table></div><Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}

function CreditAccount() {
  const { t } = useApp()
  const q = useLoad(() => api('/dealer/credit'), [])
  return <Async q={q}>{(c) => <div className="stack">
    <div className="grid"><div className="card"><div className="price">{money(c.limit)}</div><div className="small muted">{t('Credit limit')}</div></div>
      <div className="card"><div className="price">{money(c.outstanding)}</div><div className="small muted">{t('Owed to sellers')}</div></div>
      <div className="card"><div className="price">{money(c.available)}</div><div className="small muted">{t('Available to use')}</div></div></div>
    {c.orders.length ? <div className="tablewrap"><table><thead><tr><th>Order</th><th>Amount</th><th>Due</th><th>Status</th></tr></thead><tbody>
      {c.orders.map((o) => <tr key={o.id}><td>{o.order_no}</td><td>{money(o.total)}</td><td className="small">{o.due_date ? when(o.due_date) : 'Set when the seller accepts'}{o.overdue && <span className="err"> overdue</span>}</td><td><Badge v={o.payment_status} /></td></tr>)}</tbody></table></div>
      : <Empty>{t('No open credit orders.')}</Empty>}
  </div>}</Async>
}
