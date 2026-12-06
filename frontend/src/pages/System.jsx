import { useState } from 'react'
import { api, when, qs } from '../api'
import { useLoad, Async, Badge, useAction, Tabs, Input, Select, Pager, useForm } from '../ui'

export default function System() {
  const [tab, setTab] = useState('admins')
  return <><h1>System administration</h1><Tabs tabs={[['admins', 'Admin accounts'], ['settings', 'Platform settings'], ['audit', 'Audit log']]} tab={tab} setTab={setTab} />
    {tab === 'admins' && <Admins />}{tab === 'settings' && <Settings />}{tab === 'audit' && <Audit />}</>
}

function Admins() {
  const q = useLoad(() => api('/system/admins'), [])
  const [v, on, set] = useForm({ name: '', email: '', phone: '', password: '', role: 'admin' })
  const [act, Box] = useAction()
  const status = (u, s) => { const reason = s === 'active' ? '' : prompt(`Reason for setting ${u.name} to ${s}:`); if (s !== 'active' && !reason) return
    act(async () => { await api(`/admin/users/${u.id}/status`, { method: 'POST', body: { status: s, reason } }); q.reload() }, `Account is now ${s}.`) }
  return <div className="stack"><form className="card" onSubmit={(e) => { e.preventDefault(); act(async () => { await api('/system/admins', { method: 'POST', body: v }); set({ name: '', email: '', phone: '', password: '', role: 'admin' }); q.reload() }, 'Admin account created.') }}>
    <h3>Create an admin account</h3><div className="form"><Input label="Name" required value={v.name} onChange={on('name')} /><Input label="Email" type="email" required value={v.email} onChange={on('email')} />
      <Input label="Mobile" required pattern="[6-9][0-9]{9}" value={v.phone} onChange={on('phone')} /><Input label="Temporary password" type="password" required minLength={8} value={v.password} onChange={on('password')} />
      <Select label="Role" value={v.role} onChange={on('role')} options={['admin', 'system_admin']} /></div><Box /><button className="btn">Create account</button></form>
    <Async q={q}>{(d) => <div className="tablewrap"><table><thead><tr><th>Name</th><th>Role</th><th>Status</th><th /></tr></thead><tbody>{d.items.map((u) => <tr key={u.id}><td><b>{u.name}</b><div className="small muted">{u.email}</div></td><td>{u.role.replaceAll('_', ' ')}</td><td><Badge v={u.status} /></td>
      <td>{u.status === 'active' ? <button className="btn sm danger" onClick={() => status(u, 'suspended')}>Suspend</button> : u.status === 'suspended' && <button className="btn sm" onClick={() => status(u, 'active')}>Reactivate</button>}</td></tr>)}</tbody></table></div>}</Async></div>
}

const LABELS = { unpaid_expiry_minutes: 'Cancel unpaid online orders after (minutes)', credit_expiry_hours: 'Cancel unanswered credit requests after (hours)',
  low_stock_threshold: 'Low-stock warning at or below', retail_delivery_fee: 'Retail delivery fee per order (₹)', max_failed_logins: 'Lock account after failed logins', lockout_minutes: 'Lockout length (minutes)',
  wholesale_tax_percent: 'Tax added to wholesale orders (%)', wholesale_shipping_fee: 'Shipping fee per wholesale order (₹)', commission_percent: 'Platform commission on seller sales (%)', image_retention_days: 'Keep unused photos for (days)' }
const TEMPLATES = { order_status: 'Order status changes', payment_confirmed: 'Payment received', application_decision: 'Application decision', delivery_update: 'Delivery update',
  bulk_order: 'New bulk order (to seller)', stock_received: 'Stock received (to seller)', credit_decision: 'Credit terms decision', credit_paid: 'Credit payment received', refund_processed: 'Refund confirmed by provider' }

function Settings() {
  const q = useLoad(() => api('/system/settings'), [])
  const [v, setV] = useState(null)
  const [act, Box] = useAction()
  return <Async q={q}>{(s) => { const cur = v || s
    const tpl = cur.notification_templates || {}
    return <form className="card stack" style={{ maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); act(async () => { await api('/system/settings', { method: 'PUT', body: cur }); setV(null); q.reload() }, 'Settings saved and recorded in the audit log.') }}>
      {Object.entries(LABELS).map(([k, l]) => typeof s[k] === 'boolean'
        ? <label key={k}><input type="checkbox" style={{ width: 'auto' }} checked={cur[k]} onChange={(e) => setV({ ...cur, [k]: e.target.checked })} /> {l}</label>
        : <Input key={k} label={l} type="number" min="0" max={k === 'commission_percent' ? 50 : undefined} value={cur[k]} onChange={(e) => setV({ ...cur, [k]: Number(e.target.value) })} />)}
      <Input key={'zones-' + cur.delivery_districts.join('|')} label="Delivery districts (comma-separated; empty means everywhere)" defaultValue={cur.delivery_districts.join(', ')}
        onBlur={(e) => setV({ ...cur, delivery_districts: e.target.value.split(',').map((x) => x.trim()).filter(Boolean) })} />
      <fieldset className="stack"><legend><b>Notification messages</b></legend>
        <p className="small muted">Placeholders such as {'{order_no}'} are filled in automatically. Leave a box empty to use the standard message.</p>
        {Object.entries(TEMPLATES).map(([k, l]) => <Input key={k} label={l} value={tpl[k] || ''} placeholder="Standard message" onChange={(e) => setV({ ...cur, notification_templates: { ...tpl, [k]: e.target.value } })} />)}
      </fieldset>
      <Box /><button className="btn">Save settings</button></form> }}</Async>
}

function Audit() {
  const [f, setF] = useState({ entity: '', action: '' })
  const [page, setPage] = useState(1)
  const q = useLoad(() => api('/system/audit' + qs({ ...f, page, per_page: 25 })), [f, page])
  return <div className="stack"><div className="form"><Select label="Entity" value={f.entity} onChange={(e) => { setPage(1); setF({ ...f, entity: e.target.value }) }} options={[['', 'All'], 'user', 'application', 'product', 'order', 'payment', 'ticket', 'settings', 'inventory']} />
    <Input label="Action (exact, e.g. payment.paid)" value={f.action} onChange={(e) => { setPage(1); setF({ ...f, action: e.target.value }) }} /></div>
    <Async q={q} empty="No audit entries match.">{(d) => <><div className="tablewrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Record</th><th>Change</th></tr></thead><tbody>{d.items.map((a) => <tr key={a.id}><td className="small">{when(a.at)}</td><td className="small">{a.actor_role}{a.actor_id && <div className="muted">{a.actor_id.slice(0, 6)}</div>}</td><td>{a.action}</td><td className="small">{a.entity} {a.entity_id?.slice(0, 8)}</td>
      <td className="small">{a.before && JSON.stringify(a.before)} {a.after && '→ ' + JSON.stringify(a.after)} {a.note && <div className="muted">{a.note}</div>}</td></tr>)}</tbody></table></div><Pager data={d} page={page} setPage={setPage} /></>}</Async></div>
}
