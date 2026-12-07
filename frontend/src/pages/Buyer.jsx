import { useState, useEffect } from 'react'
import { useNavigate, useParams, useLocation, Link } from 'react-router-dom'
import { api, money, when, qs, uploadImage } from '../api'
import { useLoad, Async, useApp, Badge, useAction, Timeline, Pager, Empty, Select, Input } from '../ui'
import OrderChat from './OrderChat'

export function Cart() {
  const { t } = useApp()
  const nav = useNavigate()
  const cart = useLoad(() => api('/cart'), [])
  const me = useLoad(() => api('/me'), [])
  const [aid, setAid] = useState('')
  const [paymentMethod, setPaymentMethod] = useState('online')
  const [act, Box] = useAction()
  const setQty = (id, q) => act(async () => { await api('/cart/items', { method: 'PUT', body: { product_id: id, quantity: q } }); cart.reload() })
  const addrs = me.data?.addresses || []
  const checkout = () => act(async () => {
    const r = await api('/checkout', { method: 'POST', body: { address_id: aid || addrs[0]?.id, payment_method: paymentMethod } })
    nav(`/orders/${r.orders[0].id}`, { state: { autoPay: !!r.payment?.gateway_order_id } })
  })
  return (
    <Async q={cart}>{(c) => !c.items.length ? <Empty>{t('Your cart is empty.')} <Link to="/">{t('Browse products')}</Link></Empty> : (
      <div className="split">
        <div className="stack"><h1>{t('Cart')}</h1>
          {c.items.map((i) => <div key={i.product_id} className="card row">
            <div className="grow"><b>{i.product?.name || 'Unavailable item'}</b><div className="small muted">{i.product && `${money(i.product.retail_price)} / ${i.product.unit} · ${i.product.vendor.name}`}</div>
              {i.issue && <div className="err">{i.issue}. Change the quantity or remove it.</div>}</div>
            <input style={{ width: 90 }} type="number" min="0" aria-label="Quantity" defaultValue={i.quantity} onBlur={(e) => Number(e.target.value) !== i.quantity && setQty(i.product_id, Number(e.target.value))} />
            <b>{money(i.line_total)}</b><button className="btn sm ghost" onClick={() => setQty(i.product_id, 0)}>{t('Remove')}</button></div>)}
        </div>
        <aside className="card stack" style={{ alignSelf: 'start' }}>
          <h2>{t('Total')}: {money(c.total)}</h2><p className="small muted">Delivery fee is added per seller at checkout.</p>
          {addrs.length ? <Select label="Deliver to" value={aid || addrs[0].id} onChange={(e) => setAid(e.target.value)} options={addrs.map((a) => [a.id, `${a.label}: ${a.line1}, ${a.district}`])} />
            : <div className="err">Add a delivery address in <Link to="/account">Account</Link> first.</div>}
          <Select label="Payment method" value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}
            options={[['online', 'Pay online now'], ['cash_on_delivery', 'Cash on delivery']]} />
          <Box /><button className="btn honey" disabled={!addrs.length || c.items.some((i) => i.issue)} onClick={checkout}>{t('Checkout')}</button>
        </aside>
      </div>)}</Async>
  )
}

export function MyOrders({ type = '' }) {
  const { t } = useApp()
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const q = useLoad(() => api('/orders' + qs({ page, status, type })), [page, status, type])
  return <>
    <div className="row"><h1 className="grow">{t(type === 'wholesale' ? 'My bulk purchases' : 'My orders')}</h1>
      <select aria-label="Filter by status" value={status} onChange={(e) => { setPage(1); setStatus(e.target.value) }}>
        <option value="">{t('All')}</option>{['pending_payment', 'confirmed', 'preparing', 'ready_for_pickup', 'in_transit', 'delivered', 'delivery_failed', 'returned', 'cancelled'].map((s) => <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>)}</select></div>
    <Async q={q} empty="No orders yet.">{(d) => <>
      <div className="tablewrap"><table><thead><tr><th>Order</th><th>Items</th><th>Total</th><th>Status</th><th>Payment</th><th>Placed</th></tr></thead><tbody>
        {d.items.map((o) => <tr key={o.id}><td><Link to={`/orders/${o.id}`}>{o.order_no}</Link></td><td>{o.items.map((i) => `${i.name} × ${i.quantity}`).join(', ')}</td>
          <td>{money(o.total)}</td><td><Badge v={o.status} /></td><td><Badge v={o.payment?.status} /></td><td className="small">{when(o.created_at)}</td></tr>)}</tbody></table></div>
      <Pager data={d} page={page} setPage={setPage} /></>}</Async>
  </>
}

export function OrderPage() {
  const { id } = useParams()
  const { user, t } = useApp()
  const autoPay = !!useLocation().state?.autoPay
  const q = useLoad(() => api(`/orders/${id}`), [id])
  useEffect(() => {
    if (!q.data?.delivery?.partner_id || ['delivered', 'delivery_failed', 'cancelled', 'returned'].includes(q.data.status)) return undefined
    const timer = setInterval(q.reload, 10000)
    return () => clearInterval(timer)
  }, [id, q.data?.status, q.data?.delivery?.partner_id, q.reload])
  const [act, Box] = useAction()
  const [rev, setRev] = useState({})
  const [recv, setRecv] = useState('')
  const [issue, setIssue] = useState('')
  const [note, setNote] = useState('')
  const [proof, setProof] = useState(null)
  return <Async q={q}>{(o) => (
    <div className="split">
      <div className="stack">
        <div className="row"><h1 className="grow">{o.order_no}</h1><Badge v={o.status} /></div>
        <div className="card"><h3>{t('Items from')} {o.vendor.name}</h3>
          {o.items.map((i) => <div key={i.product_id} className="row"><span className="grow">{i.name} × {i.quantity} {i.unit}</span><span>{money(i.line_total)}</span>
            {o.type === 'retail' && o.status === 'delivered' && (rev[i.product_id] === undefined
              ? <button className="btn sm ghost" onClick={() => setRev({ ...rev, [i.product_id]: { rating: 5, comment: '' } })}>Review</button> : null)}</div>)}
          {o.items.filter((i) => rev[i.product_id]).map((i) => <div key={i.product_id} className="stack"><Select label={`Rating for ${i.name}`} value={rev[i.product_id].rating} onChange={(e) => setRev({ ...rev, [i.product_id]: { ...rev[i.product_id], rating: e.target.value } })} options={[5, 4, 3, 2, 1]} />
            <Input label="Comment (optional)" value={rev[i.product_id].comment} onChange={(e) => setRev({ ...rev, [i.product_id]: { ...rev[i.product_id], comment: e.target.value } })} />
            <button className="btn sm" onClick={() => act(async () => { await api(`/products/${i.product_id}/reviews`, { method: 'POST', body: { order_id: o.id, ...rev[i.product_id], rating: Number(rev[i.product_id].rating) } }); setRev({ ...rev, [i.product_id]: undefined }) }, 'Review posted.')}>Post review</button></div>)}
          {o.type === 'wholesale' && o.price_tier && <p className="small muted">Minimum order {o.moq_applied} {o.items[0].unit} · {o.price_tier.label === 'tier' ? `volume price from ${o.price_tier.min_qty} ${o.items[0].unit}` : 'base wholesale price'} · price fixed when the order was placed</p>}
          <hr /><div className="right">Subtotal {money(o.subtotal)}{o.tax > 0 && <> · Tax {o.tax_percent}% {money(o.tax)}</>} · {o.type === 'wholesale' ? 'Shipping' : 'Delivery'} {money(o.delivery_fee)} · <b>{money(o.total)}</b></div></div>
        <div className="card"><h3>{t('Progress')}</h3><OrderTracking o={o} />
          <details><summary className="small">Delivery activity</summary><Timeline items={o.history} /></details></div>
        {(user.role === 'customer' || user.role === 'dealer') && <OrderChat orderId={o.id} />}
        {(user.role === 'customer' || user.role === 'dealer') && o.type === 'retail' && <ReturnRequest o={o} reload={q.reload} />}
        <Box />
      </div>
      <aside className="stack" style={{ alignSelf: 'start' }}>
        <div className="card stack"><h3>{t('Payment')}</h3><Badge v={o.payment?.status} /> <span className="small muted">{o.payment?.method?.replaceAll('_', ' ')}</span>
          {o.status === 'pending_payment' && o.payment.method === 'online' && <PayButton order={o} onDone={q.reload} autoOpen={autoPay} />}
          {o.payment?.status === 'cod_pending' && <p className="small">{t('Pay the delivery partner in cash when your order arrives.')}</p>}
          {o.payment?.status === 'credit_pending' && <p className="small">Waiting for the seller to accept credit terms.</p>}
          {o.payment?.status === 'on_credit' && <p className="small">Credit terms: pay the seller within {o.payment.credit_days} days, by {when(o.payment.due_date)}.</p>}
          {o.payment?.status === 'credit_settled' && <p className="small">Credit settled. Thank you.</p>}
          {o.payment?.status === 'refund_pending' && <p className="small">Your refund is being processed by our team.</p>}</div>
        <div className="card stack"><h3>{t('Delivery tracking')}</h3>
          <div className="row"><span className="small muted">{t('Current status')}</span><Badge v={o.delivery?.status} /></div>
          {o.delivery?.partner_name && <p className="small">{t('Delivery partner')}: {o.delivery.partner_name}{o.delivery.partner_phone && <> · <a href={`tel:${o.delivery.partner_phone}`}>{o.delivery.partner_phone}</a></>}</p>}
          {o.delivery?.expected_delivery_at && <p className="small"><b>Expected delivery:</b> {when(o.delivery.expected_delivery_at)}</p>}
          {o.delivery?.eta_at
            ? <p className="small"><b>{t('Estimated arrival')}:</b> {when(o.delivery.eta_at)}</p>
            : <p className="small muted">{t('Arrival estimate is not available yet.')}</p>}
          {o.delivery?.location
            ? <><p className="small">{t('Last location update')}: {when(o.delivery.location_updated_at)}</p>
              <p className="small"><b>{t('Live coordinates')}:</b> {o.delivery.location.latitude}, {o.delivery.location.longitude}</p>
              {o.delivery.location.accuracy_m != null && <p className="small muted">{t('GPS accuracy')}: ±{o.delivery.location.accuracy_m} m</p>}</>
            : <p className="small muted">{t('The delivery partner has not shared a location yet.')}</p>}
        </div>
        {o.shipping && <div className="card"><h3>{t('Delivery address')}</h3><p className="small">{o.shipping.name}, {o.shipping.phone}<br />{o.shipping.line1}, {o.shipping.district}, {o.shipping.state} {o.shipping.pincode}</p></div>}
        {o.delivery_otp && <div className="card"><h3>{t('Delivery code')}</h3><p className="price">{o.delivery_otp}</p><p className="small muted">Give this code to the delivery partner when you receive the goods.</p></div>}
        {['pending_payment', 'confirmed'].includes(o.status) && <button className="btn danger" onClick={() => act(async () => { await api(`/orders/${o.id}/cancel`, { method: 'POST', body: {} }); q.reload() }, 'Order cancelled.')}>{t('Cancel order')}</button>}
        {user.role === 'dealer' && o.type === 'wholesale' && o.status === 'delivered' && !o.received && <div className="card stack"><h3>Record received stock</h3>
          <Input label={`Quantity received (ordered ${o.items[0].quantity})`} type="number" min="0" max={o.items[0].quantity} value={recv} onChange={(e) => setRecv(e.target.value)} />
          <Input label="Note (optional; explain any shortfall or damage)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div><label>Photo of the goods received (optional)</label><input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => e.target.files[0] && act(async () => { setProof((await uploadImage(e.target.files[0])).url) })} />{proof && <p className="small muted">Photo attached.</p>}</div>
          {recv !== '' && Number(recv) < o.items[0].quantity && <p className="small muted">Receiving less than ordered raises a support ticket for the shortfall automatically.</p>}
          <button className="btn" disabled={recv === ''} onClick={() => act(async () => { await api(`/dealer/orders/${o.id}/receive`, { method: 'POST', body: { received_qty: Number(recv), note: note || undefined, proof_url: proof || undefined } }); q.reload() }, 'Stock added to your inventory.')}>Add to inventory</button></div>}
        {o.received && <div className="ok-msg">Received {o.received.qty}{o.received.ordered ? ` of ${o.received.ordered}` : ''} on {when(o.received.at)}{o.received.note && ` · ${o.received.note}`}{o.received.proof_url && <> · <a href={o.received.proof_url} target="_blank" rel="noreferrer">photo</a></>}</div>}
        <div className="card stack"><h3>{t('Problem with this order?')}</h3><textarea rows="2" value={issue} onChange={(e) => setIssue(e.target.value)} placeholder="Describe the problem" />
          <button className="btn sm ghost" disabled={issue.length < 5} onClick={() => act(async () => { await api('/tickets', { method: 'POST', body: { type: 'dispute', subject: `Problem with ${o.order_no}`, message: issue, order_id: o.id } }); setIssue('') }, 'Support request sent.')}>{t('Raise support request')}</button></div>
      </aside>
    </div>)}</Async>
}

function OrderTracking({ o }) {
  const steps = [
    ['Order placed', ['pending_payment', 'confirmed', 'preparing', 'ready_for_pickup', 'in_transit', 'delivered', 'returned'].includes(o.status), o.created_at],
    ['Confirmed', ['confirmed', 'preparing', 'ready_for_pickup', 'in_transit', 'delivered', 'returned'].includes(o.status),
      o.history.find((h) => h.status === 'confirmed')?.at],
    ['Packed', ['ready_for_pickup', 'in_transit', 'delivered', 'returned'].includes(o.status),
      o.history.find((h) => h.status === 'ready_for_pickup')?.at],
    ['Shipped', ['in_transit', 'delivered', 'returned'].includes(o.status),
      o.history.find((h) => h.status === 'in_transit')?.at],
    ['Delivered', ['delivered', 'returned'].includes(o.status), o.delivery?.delivered_at],
  ]
  return <ol className="timeline">{steps.map(([label, done, at]) => <li key={label}>
    <b>{done ? '✓ ' : ''}{label}</b> {at && <span className="muted small">{when(at)}</span>}
  </li>)}</ol>
}

function ReturnRequest({ o, reload }) {
  const [reason, setReason] = useState('')
  const [photo, setPhoto] = useState(null)
  const [act, Box] = useAction()
  const deliveredAt = o.delivery?.delivered_at ? new Date(o.delivery.delivered_at).getTime() : 0
  const inWindow = deliveredAt > 0 && Date.now() - deliveredAt <= 7 * 24 * 60 * 60 * 1000
  if (o.return_request) return <div className="card stack">
    <div className="row"><h3 className="grow">Return request</h3><Badge v={o.return_request.status} /></div>
    <p className="small">{o.return_request.reason}</p>
    {o.return_request.photo_url && <a className="small" href={o.return_request.photo_url} target="_blank" rel="noreferrer">View attached photo</a>}
    {o.return_request.seller_note && <p className="small muted">Seller note: {o.return_request.seller_note}</p>}
    {o.return_request.status === 'approved' && <p className="small">The seller approved the return. Please contact the seller in the order chat to arrange sending the item back.</p>}
    {o.return_request.status === 'received_support_required' && <p className="small">The seller received the item. Support will contact you about the cash-on-delivery refund.</p>}
    {o.return_request.refund_id && <p className="small">Online refund is being processed; the payment provider must confirm it.</p>}
  </div>
  if (o.status !== 'delivered' || !inWindow) return null
  return <form className="card stack" onSubmit={(e) => {
    e.preventDefault()
    act(async () => {
      await api(`/orders/${o.id}/returns`, { method: 'POST', body: { reason, photo_url: photo || undefined } })
      reload()
    }, 'Return request sent to the seller.')
  }}>
    <h3>Request a return (within 7 days)</h3>
    <label htmlFor={`return-reason-${o.id}`}>Why are you returning this order?</label>
    <textarea id={`return-reason-${o.id}`} required minLength="3" maxLength="500" rows="3" value={reason} onChange={(e) => setReason(e.target.value)} />
    <div><label>Photo evidence (optional)</label><input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => e.target.files[0] && act(async () => { setPhoto((await uploadImage(e.target.files[0])).url) })} />{photo && <p className="small muted">Photo attached.</p>}</div>
    <p className="small muted">The seller reviews this request. Return shipping is arranged with the seller after approval. COD refunds require support assistance.</p>
    <Box /><button className="btn">Send return request</button>
  </form>
}

const METHODS = [['upi', 'UPI'], ['card', 'Card'], ['netbanking', 'Net banking']]

function PayButton({ order, onDone, autoOpen = false }) {
  const [open, setOpen] = useState(autoOpen)
  return <>
    <button className="btn honey" onClick={() => setOpen(true)}>Pay {money(order.total)}</button>
    {open && <PaySheet order={order} onClose={() => { setOpen(false); onDone() }} />}
  </>
}

// Demo checkout sheet. The steps mirror a real gateway: the server creates the payment, the gateway
// (simulated here on the server) returns a signed response, the browser hands it back, and the server
// verifies the signature before the order is marked paid. No card, UPI or bank details are collected.
function PaySheet({ order, onClose }) {
  const [method, setMethod] = useState('upi')
  const [busy, setBusy] = useState(false)
  const [ref, setRef] = useState(order.payment.ref)
  const [result, setResult] = useState(null)
  const [err, setErr] = useState('')

  const run = async (outcome) => {
    setBusy(true); setErr('')
    try {
      // A new attempt after a failed one gets a fresh payment, so the old attempt cannot be reused.
      const needNew = result ? !result.ok : order.payment.status === 'failed'
      const useRef = needNew ? (await api(`/orders/${order.id}/pay`, { method: 'POST' })).ref : ref
      setRef(useRef)
      const gw = await api(`/payments/${useRef}/mock-checkout?result=${outcome}`, { method: 'POST' })
      const v = await api(`/payments/${useRef}/verify`, { method: 'POST', body: gw })
      setResult({ ...v, ok: v.status === 'paid' })
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }

  return <div className="sheet-back" role="dialog" aria-modal="true" aria-label="Demo payment">
    <div className="sheet card stack">
      <div className="row"><b className="grow">Vandhan Pay (demo gateway)</b><button className="btn sm ghost" onClick={onClose} aria-label="Close">×</button></div>
      <p className="small muted">Test mode: nothing is charged, and no card, UPI PIN or bank details are collected. The order is marked paid only after the server verifies the gateway signature.</p>
      <div className="small muted">Order {order.order_no}</div>
      <div className="price">{money(order.total)}</div>
      {!result && <>
        <div className="row small" role="radiogroup" aria-label="Payment method">
          {METHODS.map(([k, l]) => <label key={k}><input type="radio" name="pm" checked={method === k} onChange={() => setMethod(k)} /> {l}</label>)}
        </div>
        <button className="btn honey" disabled={busy} onClick={() => run('success')}>{busy ? 'Processing…' : `Pay ${money(order.total)}`}</button>
        <button className="btn sm ghost" disabled={busy} onClick={() => run('failed')}>Simulate a declined payment</button>
      </>}
      {err && <div className="err">{err}</div>}
      {result && (result.ok
        ? <div className="ok-msg">Payment successful. Your order is confirmed.</div>
        : <div className="err">Payment was declined. Your order is still waiting for payment.</div>)}
      {result && <div className="small muted">Payment {result.ref} · gateway ref {result.gateway_payment_id} · {result.status}</div>}
      {result && <div className="row">
        {!result.ok && <button className="btn sm" onClick={() => setResult(null)}>Try again</button>}
        <button className="btn sm ghost grow" onClick={onClose}>{result.ok ? 'Done' : 'Close'}</button></div>}
    </div>
  </div>
}
