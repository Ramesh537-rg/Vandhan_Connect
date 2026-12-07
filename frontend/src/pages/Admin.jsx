import { Fragment, useState } from 'react'
import { api, money, when, qs } from '../api'
import { useApp, useLoad, Async, Badge, useAction, Tabs, Input, Select, Pager, Empty, Timeline, useT } from '../ui'

export default function Admin() {
  const [tab, setTab] = useState('dashboard')
  const tabs = [['dashboard', 'Overview'], ['applications', 'Applications'], ['listings', 'Product oversight'], ['orders', 'Orders'], ['users', 'Users'], ['partners', 'Delivery partners'], ['tickets', 'Support & reports'], ['reports', 'Reports']]
  return <><h1>Admin</h1><Tabs tabs={tabs} tab={tab} setTab={setTab} />
    {tab === 'dashboard' && <Dashboard go={setTab} />}{tab === 'applications' && <Applications />}{tab === 'listings' && <Listings />}
    {tab === 'orders' && <Orders />}{tab === 'users' && <Users />}{tab === 'partners' && <Partners />}{tab === 'tickets' && <Tickets />}{tab === 'reports' && <Reports />}</>
}

const Stat = ({ label, value, onClick }) => <StatBox value={value} onClick={onClick} label={useT()(label)} />
const StatBox = ({ label, value, onClick }) => <button className="card" style={{ textAlign: 'left', cursor: onClick ? 'pointer' : 'default' }} onClick={onClick}><div className="price" style={{ fontSize: '1.7rem' }}>{value}</div><div className="small muted">{label}</div></button>

function Dashboard({ go }) {
  const t = useT()
  const q = useLoad(() => api('/admin/dashboard'), [])
  return <Async q={q}>{(d) => <div className="stack"><div className="grid">
    <Stat label="Accounts to review" value={d.pending_applications} onClick={() => go('applications')} />
    <Stat label="Orders awaiting a delivery partner" value={d.unassigned_deliveries} onClick={() => go('orders')} /><Stat label="Refunds to process" value={d.refunds_pending} onClick={() => go('orders')} />
    <Stat label="Open support requests" value={d.open_tickets} onClick={() => go('tickets')} /><Stat label="Paid volume" value={money(d.paid_volume)} /><Stat label="Credit overdue" value={d.credit_overdue} /></div>
    <div className="grid"><div className="card"><h3>{t('Users by role')}</h3>{Object.entries(d.users_by_role).map(([k, v]) => <div key={k} className="row"><span className="grow">{k.replaceAll('_', ' ')}</span><b>{v}</b></div>)}</div>
      <div className="card"><h3>{t('Orders by status')}</h3>{Object.keys(d.orders_by_status).length ? Object.entries(d.orders_by_status).map(([k, v]) => <div key={k} className="row"><span className="grow">{k.replaceAll('_', ' ')}</span><b>{v}</b></div>) : <p className="muted small">No orders yet.</p>}</div></div></div>}</Async>
}

function Applications() {
  const [status, setStatus] = useState('submitted')
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/admin/applications' + qs({ status, page })), [status, page])
  const [act, Box] = useAction()
  const go = (a, path, body, ok) => act(async () => {
    if (a.legacy && path === 'approve') await api(`/admin/users/${a.id}/approve`, { method: 'POST' })
    else if (a.legacy && path === 'reject') await api(`/admin/users/${a.id}/status`, { method: 'POST', body: { status: 'rejected', reason: body.reason } })
    else await api(`/admin/applications/${a.id}/${path}`, { method: 'POST', body: body || {} })
    q.reload()
  }, ok)
  return <div className="stack"><Select label="Show" value={status} onChange={(e) => { setPage(1); setStatus(e.target.value) }} options={[['submitted', 'Submitted'], ['under_review', 'Under review'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['suspended', 'Suspended'], ['draft', 'Drafts']]} /><Box />
    <Async q={q} empty="No applications in this state.">{(d) => <>{d.items.map((a) => <div key={a.id} className="card stack">
      <div className="row"><b className="grow">{a.profile.business_name || a.user.name} <span className="muted small">({a.role})</span></b><Badge v={a.status} /></div>
      <p className="small">{a.user.name} Â· {a.user.email} Â· {a.user.phone}
        {a.role !== 'delivery_partner' && <><br />{a.profile.address?.line1}, {a.profile.address?.district}, {a.profile.address?.state} {a.profile.address?.pincode}<br />
          {a.profile.id_proof_type}: {a.profile.id_proof_number} Â· Licence: {a.profile.licence_number || 'â€”'} Â· GST: {a.profile.gst_number || 'â€”'}</>}</p>
      {a.role === 'delivery_partner' && <p className="small muted">Delivery partner account review. Approving activates this partner so they can accept available orders.</p>}
      {a.profile.document_ids?.length > 0 && <p className="small">Documents: {a.profile.document_ids.map((id, i) => <a key={id} href="#doc" onClick={async (e) => { e.preventDefault(); const r = await fetch(`/api/documents/${id}`, { headers: { Authorization: 'Bearer ' + localStorage.getItem('vc_token') } }); window.open(URL.createObjectURL(await r.blob())) }}>Document {i + 1} </a>)}</p>}
      <div className="row">{a.status === 'submitted' && !a.legacy && <button className="btn sm ghost" onClick={() => go(a, 'review', {}, 'Marked under review.')}>Start review</button>}
        {['submitted', 'under_review'].includes(a.status) && <><button className="btn sm" onClick={() => go(a, 'approve', {}, 'Approved. The account is now active.')}>Approve</button>
          <button className="btn sm danger" onClick={() => { const r = prompt('Reason for rejection (shown to the applicant):'); r && go(a, 'reject', { reason: r }, 'Rejected.') }}>Reject</button></>}
        {a.status === 'approved' && <button className="btn sm danger" onClick={() => { const r = prompt('Reason for suspension:'); r && go(a, 'suspend', { reason: r }, 'Suspended. Their listings were paused.') }}>Suspend</button>}</div></div>)}<Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}


function Listings() {
  const [status, setStatus] = useState('active')
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/admin/listings' + qs({ status, page })), [status, page])
  const [act, Box] = useAction()
  const go = (id, path, body, ok) => act(async () => {
    await api(`/admin/listings/${id}/${path}`, { method: 'POST', body })
    q.reload()
  }, ok)
  const [hist, setHist] = useState({})

  const toggleHist = (id) => hist[id]
    ? setHist({ ...hist, [id]: null })
    : act(async () => {
        setHist({ ...hist, [id]: (await api(`/admin/listings/${id}/history`)).items })
      })

  return <div className="stack">
    <Select
      label="Show"
      value={status}
      onChange={(e) => {
        setPage(1)
        setStatus(e.target.value)
      }}
      options={[
        'active',
        'out_of_stock',
        'paused',
        'rejected',
        'archived'
      ]}
    />
    <Box />
    <Async q={q} empty="No listings in this state.">
      {(d) => <>
        {d.items.map((p) => (
          <div key={p.id} className="card stack">
            <div className="row">
              <b className="grow">
                {p.name}
                <span className="muted small">
                  {' Â· '}{money(p.retail_price)}/{p.unit} Â· stock {p.stock}
                </span>
              </b>
              <Badge v={p.status} />
              {p.verification.status === 'verified' && <Badge v="verified" />}
            </div>

            <div className="small muted">
              {p.vendor?.role === 'dealer' ? 'Dealer resale' : 'Seller listing'}
              {' by '}{p.vendor?.name}
              {p.vendor?.district ? `, ${p.vendor.district}` : ''}
              {p.wholesale_enabled &&
                ` Â· wholesale ${money(p.wholesale_price)}, min ${p.moq}`}
            </div>

            <div className="gallery">
              {p.photos.length
                ? p.photos.map((u) => (
                    <a key={u} href={u} target="_blank" rel="noreferrer">
                      <img src={u} alt={p.name} />
                    </a>
                  ))
                : <span className="small err">No photos</span>}
            </div>

            <p className="small">
              {p.description}
              <br />
              Origin: {[p.origin.region, p.origin.district, p.origin.state]
                .filter(Boolean).join(', ')}
              {p.source && ' Â· Dealer resale (traceable to a source order)'}
            </p>

            <div className="row">
              {['active', 'out_of_stock'].includes(p.status) && (
                <button
                  className="btn sm ghost"
                  onClick={() => {
                    const r = prompt('Reason for pausing:')
                    r && go(p.id, 'pause', { reason: r }, 'Paused.')
                  }}
                >
                  Pause
                </button>
              )}

              {p.verification.status !== 'verified' && (
                <button
                  className="btn sm ghost"
                  onClick={() => {
                    const t = prompt('Evidence type (e.g. forest_dept_permit, lab_report):')
                    const ref = t && prompt('Reference number or document ID:')
                    t && ref && go(
                      p.id,
                      'verification',
                      {
                        status: 'verified',
                        evidence: [{ type: t, reference: ref }]
                      },
                      'Marked verified with evidence recorded.'
                    )
                  }}
                >
                  Record verification
                </button>
              )}

              {p.verification.status === 'verified' && (
                <button
                  className="btn sm ghost"
                  onClick={() => go(
                    p.id,
                    'verification',
                    { status: 'unverified' },
                    'Verification removed.'
                  )}
                >
                  Remove verification
                </button>
              )}

              <button
                className="btn sm ghost"
                onClick={() => toggleHist(p.id)}
              >
                {hist[p.id] ? 'Hide history' : 'History'}
              </button>
            </div>

            {p.rejection_reason && (
              <div className="small err">
                Previous rejection: {p.rejection_reason}
              </div>
            )}

            {hist[p.id] && (
              <ul className="timeline">
                {hist[p.id].map((h, i) => (
                  <li key={i}>
                    <b>{h.action.replaceAll('.', ' ').replaceAll('_', ' ')}</b>
                    <span className="muted small">
                      {' Â· '}{when(h.at)} Â· {h.actor_role}
                      {h.note ? ` Â· ${h.note}` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        <Pager data={d} page={page} setPage={setPage} />
      </>}
    </Async>
  </div>
}


function Orders() {
  const [f, setF] = useState({ status: '', type: '', refund: '' })
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/admin/orders' + qs({ ...f, page })), [f, page])
  const [act, Box] = useAction()
  const ps = useLoad(() => api('/admin/delivery-partners'), [])
  const go = (id, path, body, ok) => act(async () => { await api(`/admin/orders/${id}/${path}`, { method: 'POST', body }); q.reload() }, ok)
  const [open, setOpen] = useState(null)
  return <div className="stack"><div className="form">
    <Select label="Status" value={f.status} onChange={(e) => { setPage(1); setF({ ...f, status: e.target.value }) }} options={[['', 'All'], ...['pending_payment', 'confirmed', 'preparing', 'ready_for_pickup', 'in_transit', 'delivered', 'delivery_failed', 'returned', 'cancelled'].map((s) => [s, s.replaceAll('_', ' ')])]} />
    <Select label="Type" value={f.type} onChange={(e) => { setPage(1); setF({ ...f, type: e.target.value }) }} options={[['', 'All'], 'retail', 'wholesale']} />
    <Select label="Refunds" value={f.refund} onChange={(e) => { setPage(1); setF({ ...f, refund: e.target.value }) }} options={[['', 'All'], ['pending', 'Refund pending']]} /></div><Box />
    <Async q={q} empty="No orders match.">{(d) => <><div className="tablewrap"><table><thead><tr><th>Order</th><th>Type</th><th>Vendor â†’ Buyer</th><th>Total</th><th>Status</th><th>Payment</th><th>Actions</th></tr></thead><tbody>
      {d.items.map((o) => <Fragment key={o.id}><tr><td><a href="#o" onClick={(e) => { e.preventDefault(); setOpen(open === o.id ? null : o.id) }}>{o.order_no}</a><div className="small muted">{when(o.created_at)}</div></td><td>{o.type}</td><td className="small">{o.vendor.name} â†’ {o.shipping?.name}</td><td>{money(o.total)}</td>
        <td><Badge v={o.status} /><div className="small muted">{o.delivery.status !== 'unassigned' && `delivery: ${o.delivery.status}`}</div></td><td><Badge v={o.payment?.status} /></td>
        <td className="row">{['ready_for_pickup', 'delivery_failed'].includes(o.status) && ['unassigned', 'failed'].includes(o.delivery.status) && <>
          <button className="btn sm" onClick={() => go(o.id, 'assign', {}, 'Offered to the least busy partner; they must accept it to claim the order.')}>Offer to partner</button>
          <select aria-label="Offer to partner" defaultValue="" onChange={(e) => e.target.value && go(o.id, 'assign', { partner_id: e.target.value }, 'Offered. The partner must accept before it is assigned.')}><option value="">Choose partner to offer...</option>{(ps.data?.items || []).filter((p) => p.status === 'active').map((p) => <option key={p.id} value={p.id}>{p.name} ({p.open_jobs})</option>)}</select></>}
          {['refund_pending', 'paid'].includes(o.payment?.status) && o.payment.method === 'online' && <button className="btn sm ghost" onClick={() => { const r = prompt('Reason for refund:'); r && go(o.id, 'refund', { reason: r }, 'Refund requested. It completes when the payment provider confirms it.') }}>Request refund</button>}
          {o.status === 'delivery_failed' && <button className="btn sm ghost" onClick={() => { const r = prompt('Reason for returning to the seller:'); r && go(o.id, 'return', { reason: r }, 'Returned to seller. Stock restored.') }}>Return to seller</button>}
          {(o.payment?.refunds || []).filter((r) => r.status === 'requested').map((r) => <button key={r.id} className="btn sm" onClick={() => act(async () => { await api(`/admin/refunds/${r.id}/mock-confirm`, { method: 'POST' }); q.reload() }, 'Provider confirmed the refund.')}>Confirm refund â‚¹{r.amount} (demo provider)</button>)}
          {['pending_payment', 'confirmed', 'preparing', 'ready_for_pickup', 'delivery_failed'].includes(o.status) && <button className="btn sm danger" onClick={() => { const r = prompt('Reason for cancelling:'); r && go(o.id, 'cancel', { reason: r }, 'Cancelled.') }}>Cancel</button>}</td></tr>
        {open === o.id && <tr><td colSpan="7"><Timeline items={o.history} /><p className="small">{o.items.map((i) => `${i.name} Ã— ${i.quantity}`).join(', ')}</p></td></tr>}</Fragment>)}</tbody></table></div><Pager data={d} page={page} setPage={setPage} /></>}</Async>
    <button className="btn sm ghost" onClick={() => act(async () => { const r = await api('/admin/maintenance/expire-unpaid', { method: 'POST' }); q.reload(); return r }, 'Expired unpaid orders were cancelled and stock was released.')}>Cancel expired unpaid orders</button></div>
}

function Users() {
  const { user } = useApp()
  const [f, setF] = useState({ q: '', role: '', status: '' })
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/admin/users' + qs({ ...f, page })), [f, page])
  const [act, Box] = useAction()
  const setStatus = (u, status) => { const reason = status === 'active' ? '' : prompt(`Reason for setting this account to ${status}:`); if (status !== 'active' && !reason) return
    act(async () => { await api(`/admin/users/${u.id}/status`, { method: 'POST', body: { status, reason } }); q.reload() }, `Account is now ${status}.`) }
  return <div className="stack"><div className="form"><Input label="Search name or email" value={f.q} onChange={(e) => { setPage(1); setF({ ...f, q: e.target.value }) }} />
    <Select label="Role" value={f.role} onChange={(e) => { setPage(1); setF({ ...f, role: e.target.value }) }} options={[['', 'All'], 'customer', 'seller', 'dealer', 'delivery_partner', 'admin', 'system_admin']} />
    <Select label="Status" value={f.status} onChange={(e) => { setPage(1); setF({ ...f, status: e.target.value }) }} options={[['', 'All'], 'active', 'pending_verification', 'suspended', 'rejected', 'closed']} /></div><Box />
    <Async q={q} empty="No users match.">{(d) => <><div className="tablewrap"><table><thead><tr><th>Name</th><th>Role</th><th>Status</th><th>Joined</th><th>Actions</th></tr></thead><tbody>
      {d.items.map((u) => <tr key={u.id}><td><b>{u.name}</b><div className="small muted">{u.email} Â· {u.phone}</div></td><td>{u.role.replaceAll('_', ' ')}</td><td><Badge v={u.status} /></td><td className="small">{when(u.created_at)}</td>
        <td className="row">{u.id !== user.id && (u.status === 'active' ? <button className="btn sm danger" onClick={() => setStatus(u, 'suspended')}>Suspend</button> : u.status === 'suspended' ? <button className="btn sm" onClick={() => setStatus(u, 'active')}>Reactivate</button> : null)}
          {u.role === 'dealer' && <button className="btn sm ghost" onClick={() => { const v = prompt('Credit limit for this dealer in rupees (0 turns credit terms off):', '0'); v !== null && act(async () => { await api(`/admin/users/${u.id}/credit-limit`, { method: 'POST', body: { limit: Number(v) } }); q.reload() }, 'Credit limit updated.') }}>Credit limit</button>}
          {u.role === 'delivery_partner' && u.status === 'pending_verification' && <button className="btn sm" onClick={() => act(async () => { await api(`/admin/users/${u.id}/approve`, { method: 'POST' }); q.reload() }, 'Partner approved.')}>Approve partner</button>}</td></tr>)}</tbody></table></div><Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}

function Partners() {
  const q = useLoad(() => api('/admin/delivery-partners'), [])
  const [act, Box] = useAction()
  return <div className="stack"><Box /><Async q={q} empty="No delivery partners have registered.">{(d) => <div className="tablewrap"><table><thead><tr><th>Partner</th><th>Status</th><th>Open jobs</th><th /></tr></thead><tbody>{d.items.map((p) => <tr key={p.id}><td><b>{p.name}</b><div className="small muted">{p.phone}</div></td><td><Badge v={p.status} /></td><td>{p.open_jobs}</td>
    <td>{p.status === 'pending_verification' && <button className="btn sm" onClick={() => act(async () => { await api(`/admin/users/${p.id}/approve`, { method: 'POST' }); q.reload() }, 'Partner approved.')}>Approve</button>}</td></tr>)}</tbody></table></div>}</Async></div>
}

function Tickets() {
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/admin/tickets' + qs({ status, page })), [status, page])
  const [act, Box] = useAction()
  const resolve = (t, st) => { const r = st === 'in_progress' ? '' : prompt('Reply to the user:'); if (st !== 'in_progress' && !r) return
    act(async () => { await api(`/admin/tickets/${t.id}/resolve`, { method: 'POST', body: { status: st, resolution: r || undefined } }); q.reload() }, 'Updated.') }
  return <div className="stack"><Select label="Show" value={status} onChange={(e) => { setPage(1); setStatus(e.target.value) }} options={[['', 'Open and in progress'], 'resolved', 'rejected']} /><Box />
    <Async q={q} empty="Nothing here. All caught up.">{(d) => <>{d.items.map((t) => <div key={t.id} className="card stack"><div className="row"><b className="grow">{t.subject}</b><Badge v={t.type} /><Badge v={t.status} /></div>
      <p className="small">{t.message}<br /><span className="muted">{when(t.created_at)}{t.order_id && ` Â· order ${t.order_id.slice(0, 6)}`}{t.product_id && ` Â· product ${t.product_id.slice(0, 6)}`}{t.auto && ' Â· auto-created'}</span></p>
      {t.resolution && <p className="ok-msg small">{t.resolution}</p>}
      {['open', 'in_progress'].includes(t.status) && <div className="row">{t.status === 'open' && <button className="btn sm ghost" onClick={() => resolve(t, 'in_progress')}>Start</button>}<button className="btn sm" onClick={() => resolve(t, 'resolved')}>Resolve</button><button className="btn sm ghost" onClick={() => resolve(t, 'rejected')}>Reject</button></div>}</div>)}<Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}

const rows = (obj, fmt = (v) => v) => Object.keys(obj || {}).length
  ? Object.entries(obj).map(([k, v]) => <div key={k} className="row"><span className="grow">{k.replaceAll('_', ' ')}</span><b>{fmt(v)}</b></div>)
  : <p className="muted small">No data yet.</p>

function Reports() {
  const t = useT()
  const q = useLoad(() => api('/admin/reports'), [])
  return <Async q={q}>{(r) => <div className="stack">
    <div className="grid">
      <Stat label="Orders placed" value={r.sales.orders} />
      <Stat label="Gross sales" value={money(r.sales.gross)} />
      <Stat label="Delivery success" value={r.delivery.success_rate == null ? 'â€”' : `${r.delivery.success_rate}%`} />
      <Stat label="Average fulfilment" value={r.delivery.avg_fulfilment_hours == null ? 'â€”' : `${r.delivery.avg_fulfilment_hours} h`} />
      <Stat label="Refunded" value={money(r.payments.refunded_total)} />
      <Stat label="Credit outstanding" value={money(r.credit.outstanding)} />
      <Stat label="Credit overdue" value={r.credit.overdue_orders} />
      <Stat label="Low or out of stock" value={r.stock.low_or_out_listings} />
    </div>
    <div className="grid">
      <div className="card"><h3>{t('Sales by order type')}</h3>{rows(r.sales.by_type, (v) => `${v.count} ${v.count === 1 ? 'order' : 'orders'} Â· ${money(v.total)}`)}</div>
      <div className="card"><h3>{t('Sales by category')}</h3>{rows(r.sales.by_category, money)}</div>
      <div className="card"><h3>{t('Payments by status')}</h3>{rows(r.payments.by_status)}</div>
    </div>
    <div className="card"><h3>Seller payouts after {r.payouts.commission_percent}% commission</h3>
      {r.payouts.by_seller.length ? <div className="tablewrap"><table><thead><tr><th>{t('Seller or dealer')}</th><th>{t('Orders')}</th><th>{t('Gross')}</th><th>{t('Commission')}</th><th>{t('Net')}</th></tr></thead><tbody>
        {r.payouts.by_seller.map((s) => <tr key={s.vendor_id}><td>{s.name}</td><td>{s.count}</td><td>{money(s.total)}</td><td>{money(s.commission)}</td><td>{money(s.net)}</td></tr>)}</tbody></table></div>
        : <p className="muted">No sales yet.</p>}
    </div>
  </div>}</Async>
}

