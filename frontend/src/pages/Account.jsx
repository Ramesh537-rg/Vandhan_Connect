import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, when } from '../api'
import { useApp, useLoad, Async, Input, useForm, useAction, Badge, Tabs, Empty } from '../ui'

const blank = { label: 'Home', name: '', phone: '', line1: '', district: '', state: 'Telangana', pincode: '', location: null }

export default function Account() {
  const { user, refresh, t } = useApp()
  const [tab, setTab] = useState('profile')
  const tabs = [['profile', 'Profile'], ['password', 'Password'], ['support', t('Support')]]
  if (['customer', 'dealer'].includes(user.role)) tabs.splice(1, 0, ['addresses', 'Addresses'])
  return <><h1>{t('Account')}</h1><Tabs tabs={tabs} tab={tab} setTab={setTab} />
    {tab === 'profile' && <><Profile />{user.role === 'customer' && <RoleUpgrade />}</>}{tab === 'addresses' && <Addresses />}{tab === 'password' && <Password />}{tab === 'support' && <Support />}</>
}

function Profile() {
  const { user, refresh } = useApp()
  const [v, on] = useForm({ name: user.name, phone: user.phone })
  const [act, Box] = useAction()
  return <form className="card stack" style={{ maxWidth: 520 }} onSubmit={(e) => { e.preventDefault(); act(async () => { await api('/me', { method: 'PUT', body: v }); refresh() }, 'Profile saved.') }}>
    <div className="row"><b>{user.email}</b><Badge v={user.role} /><Badge v={user.status} /></div>
    <Input label="Full name" value={v.name} onChange={on('name')} /><Input label="Mobile number" value={v.phone} onChange={on('phone')} pattern="[6-9][0-9]{9}" />
    <Box /><button className="btn">Save profile</button></form>
}

// A customer can ask to become a seller or a dealer. An admin still has to approve, and one account never holds both roles.
function RoleUpgrade() {
  const { refresh } = useApp()
  const nav = useNavigate()
  const [act, Box] = useAction()
  const go = (role) => confirm(`Switch this account to a ${role} account? You will not be able to shop as a customer with it. An admin must approve your application first.`) && act(async () => { await api('/me/role-upgrade', { method: 'POST', body: { role } }); await refresh(); nav('/sell') })
  return <div className="card stack" style={{ maxWidth: 520 }}><h3>Want to sell or buy in bulk?</h3>
    <p className="small muted">Apply to become a seller (list forest produce) or a dealer (buy wholesale and resell). Your application is reviewed by an admin. An account can hold only one role, so use a separate account if you also want to shop as a customer.</p>
    <Box /><div className="row"><button className="btn" onClick={() => go('seller')}>Apply as a seller</button><button className="btn ghost" onClick={() => go('dealer')}>Apply as a dealer</button></div></div>
}

function Addresses() {
  const me = useLoad(() => api('/me'), [])
  const [v, on, set] = useForm(blank)
  const [edit, setEdit] = useState(null)
  const [act, Box] = useAction()
  const [locationError, setLocationError] = useState('')
  const [locationNotice, setLocationNotice] = useState('')
  const useCurrentLocation = () => {
    if (!navigator.geolocation) { setLocationError('Location access is unavailable in this browser.'); return }
    setLocationError('')
    setLocationNotice('')
    navigator.geolocation.getCurrentPosition((position) => {
      set({ ...v, location: { latitude: position.coords.latitude, longitude: position.coords.longitude } })
      setLocationNotice('GPS location added to this address.')
    }, (error) => {
      setLocationError(error.code === 1 ? 'Location permission was denied.' : 'Your current location could not be determined.')
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })
  }
  const save = (e) => { e.preventDefault(); act(async () => {
    await api(edit ? `/me/addresses/${edit}` : '/me/addresses', { method: edit ? 'PUT' : 'POST', body: v }); set(blank); setEdit(null); me.reload() }, 'Address saved.') }
  return <div className="stack">
    <Async q={me}>{(u) => u.addresses.length ? <div className="grid">{u.addresses.map((a) => <div key={a.id} className="card"><b>{a.label}</b><p className="small">{a.name}, {a.phone}<br />{a.line1}, {a.district}, {a.state} {a.pincode}</p>
      <button className="btn sm ghost" onClick={() => { setEdit(a.id); set({ ...blank, ...a, location: a.location || null }); setLocationError(''); setLocationNotice('') }}>Edit</button> <button className="btn sm ghost" onClick={() => act(async () => { await api(`/me/addresses/${a.id}`, { method: 'DELETE' }); me.reload() })}>Delete</button></div>)}</div> : <Empty>No saved addresses yet.</Empty>}</Async>
    <form className="card" onSubmit={save}><h3>{edit ? 'Edit address' : 'Add an address'}</h3><div className="form">
      <Input label="Label" value={v.label} onChange={on('label')} /><Input label="Recipient name" required value={v.name} onChange={on('name')} />
      <Input label="Recipient mobile" required pattern="[6-9][0-9]{9}" value={v.phone} onChange={on('phone')} /><Input label="Address" full required value={v.line1} onChange={on('line1')} />
      <Input label="District" required value={v.district} onChange={on('district')} /><Input label="State" required value={v.state} onChange={on('state')} />
      <Input label="PIN code" required pattern="[0-9]{6}" value={v.pincode} onChange={on('pincode')} />
      <div className="full stack"><p className="small muted">Optional: share GPS for nearby delivery-partner matching. Your precise address location is not shown to partners before they accept the delivery.</p>
        <div className="row"><button type="button" className="btn sm ghost" onClick={useCurrentLocation}>Use current location</button>{v.location && <button type="button" className="btn sm ghost" onClick={() => set({ ...v, location: null })}>Remove GPS location</button>}
          {v.location && <span className="small muted">Location added</span>}</div>
        {locationNotice && <p className="ok-msg small">{locationNotice}</p>}{locationError && <p className="err small" role="alert">{locationError}</p>}
      </div></div><Box /><button className="btn">Save address</button></form></div>
}

function Password() {
  const { signIn, user } = useApp()
  const [v, on] = useForm({ current: '', new: '' })
  const [act, Box] = useAction()
  return <form className="card stack" style={{ maxWidth: 420 }} onSubmit={(e) => { e.preventDefault(); act(async () => { const r = await api('/me/password', { method: 'POST', body: v }); signIn(r.token, user) }, 'Password changed. Other devices were logged out.') }}>
    <Input label="Current password" type="password" required value={v.current} onChange={on('current')} />
    <Input label="New password (8+ characters, a letter and a number)" type="password" required minLength={8} value={v.new} onChange={on('new')} /><Box /><button className="btn">Change password</button></form>
}

function Support() {
  const q = useLoad(() => api('/tickets'), [])
  const [v, on, set] = useForm({ type: 'support', subject: '', message: '' })
  const [act, Box] = useAction()
  return <div className="stack">
    <form className="card stack" onSubmit={(e) => { e.preventDefault(); act(async () => { await api('/tickets', { method: 'POST', body: v }); set({ type: 'support', subject: '', message: '' }); q.reload() }, 'Request sent.') }}>
      <h3>Contact support</h3><Input label="Subject" required minLength={3} value={v.subject} onChange={on('subject')} />
      <div><label>Message</label><textarea rows="3" required minLength={5} value={v.message} onChange={on('message')} /></div><Box /><button className="btn">Send request</button></form>
    <Async q={q} empty="You have no support requests.">{(d) => d.items.map((t) => <div key={t.id} className="card"><div className="row"><b className="grow">{t.subject}</b><Badge v={t.status} /></div><p className="small">{t.message}</p>{t.resolution && <p className="ok-msg small">Reply: {t.resolution}</p>}<span className="small muted">{when(t.created_at)}</span></div>)}</Async></div>
}
