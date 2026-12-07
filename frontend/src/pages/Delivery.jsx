import { useState, useEffect, useRef } from 'react'
import { api, money, when, uploadImage } from '../api'
import { useApp, useLoad, Async, Badge, useAction, Tabs, Input, Timeline, Pager } from '../ui'

export default function Delivery() {
  const { user, t } = useApp()
  const [tab, setTab] = useState('active')
  const [page, setPage] = useState(1)
  const [act, Box] = useAction()
  const q = useLoad(() => api(`/delivery/jobs?scope=${tab === 'active' ? 'active' : 'history'}&page=${page}`), [tab, page])
  useEffect(() => {
    if (tab !== 'active') return undefined
    const timer = setInterval(q.reload, 15000)
    return () => clearInterval(timer)
  }, [tab, q.reload])
  if (!user.approved) return <div className="card"><h1>{t('Deliveries')}</h1><p>Your account is waiting for admin approval. Available jobs will appear here after it is active.</p></div>
  return <><h1>{t('Deliveries')}</h1><PartnerLocation /><Tabs tabs={[['active', 'Available jobs & my deliveries'], ['history', 'Completed']]} tab={tab} setTab={(x) => { setPage(1); setTab(x) }} />
    <Box />
    <Async q={q} empty={tab === 'active' ? 'No available jobs or active deliveries right now.' : 'No completed deliveries yet.'}>
      {(d) => <><div className="stack">{d.items.map((o) => <Job key={o.id} o={o} reload={q.reload} act={act} />)}</div><Pager data={d} page={page} setPage={setPage} /></>}</Async></>
}

function PartnerLocation() {
  const [district, setDistrict] = useState('')
  const [sharing, setSharing] = useState(false)
  const [lastUpdated, setLastUpdated] = useState(null)
  const [error, setError] = useState('')
  const watchId = useRef(null)
  const lastSentAt = useRef(0)
  const [act, Box] = useAction()

  useEffect(() => {
    api('/delivery/location').then((r) => {
      setSharing(r.sharing)
      setDistrict(r.district || '')
      setLastUpdated(r.updated_at)
    }).catch((e) => setError(e.message))
  }, [])
  useEffect(() => () => {
    if (watchId.current !== null && navigator.geolocation) navigator.geolocation.clearWatch(watchId.current)
  }, [])

  const stop = () => {
    if (watchId.current !== null && navigator.geolocation) navigator.geolocation.clearWatch(watchId.current)
    watchId.current = null
    setSharing(false)
    act(async () => {
      await api('/delivery/location', { method: 'DELETE' })
      setLastUpdated(null)
    }, 'Location sharing stopped.')
  }
  const start = () => {
    if (!navigator.geolocation) { setError('Location access is unavailable in this browser.'); return }
    setError('')
    watchId.current = navigator.geolocation.watchPosition(async (position) => {
      if (Date.now() - lastSentAt.current < 15000) return
      lastSentAt.current = Date.now()
      try {
        const result = await api('/delivery/location', { method: 'POST', body: {
          latitude: position.coords.latitude, longitude: position.coords.longitude,
          district: district.trim() || undefined,
        } })
        setLastUpdated(result.updated_at)
        setSharing(true)
      } catch (e) { setError(e.message) }
    }, (e) => {
      setError(e.code === 1 ? 'Location permission was denied.' : 'Your current location could not be determined.')
      if (watchId.current !== null) navigator.geolocation.clearWatch(watchId.current)
      watchId.current = null
      setSharing(false)
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })
    setSharing(true)
  }
  const saveDistrict = () => act(async () => {
    if (!district.trim()) throw new Error('Enter your service district first.')
    const result = await api('/delivery/location', { method: 'POST', body: { district: district.trim() } })
    setLastUpdated(result.updated_at)
    setSharing(false)
  }, 'Service district saved for fallback matching.')
  return <div className="card stack">
    <div><h3>Nearby delivery matching</h3><p className="small muted">Opt in to share your live location while this page is open. Orders are offered to the closest available partner; location is never shown to the customer before you accept. A recent location expires for matching after 30 minutes.</p></div>
    <div className="row"><Input label="Service district (fallback)" value={district} disabled={sharing} onChange={(e) => setDistrict(e.target.value)} />
      <button className="btn sm" onClick={sharing ? stop : start}>{sharing ? 'Stop sharing location' : 'Share location'}</button>
      <button className="btn sm ghost" disabled={sharing} onClick={saveDistrict}>Save district only</button>
      {lastUpdated && <span className="small muted">Last update {when(lastUpdated)}</span>}</div>
    <Box />{error && <p className="err small" role="alert">{error}</p>}
  </div>
}

function Job({ o, reload, act }) {
  const { t } = useApp()
  const [otp, setOtp] = useState('')
  const [proof, setProof] = useState(null)
  const [reason, setReason] = useState('')
  const [cashCollected, setCashCollected] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [trackingError, setTrackingError] = useState('')
  const [trackingMessage, setTrackingMessage] = useState('')
  const [etaMinutes, setEtaMinutes] = useState('')
  const watchId = useRef(null)
  const lastSentAt = useRef(0)
  const lastPosition = useRef(null)
  const ds = o.delivery.status
  const cod = o.payment?.method === 'cash_on_delivery'
  const claimed = Boolean(o.delivery.partner_id)
  const canTrack = ['picked_up', 'in_transit', 'attempted'].includes(ds)
  const send = (action, extra = {}, ok) => act(async () => { await api(`/delivery/jobs/${o.id}/update`, { method: 'POST', body: { action, ...extra } }); reload() }, ok)
  const upload = async (f) => { if (f) act(async () => { setProof((await uploadImage(f)).url) }, 'Photo attached.') }
  const sharePosition = async (position, eta) => {
    const body = {
      latitude: position.coords.latitude,
      longitude: position.coords.longitude,
      accuracy_m: position.coords.accuracy,
      ...(eta ? { eta_minutes: Number(eta) } : {}),
    }
    try {
      await api(`/delivery/jobs/${o.id}/tracking`, { method: 'POST', body })
      setTrackingError('')
      setTrackingMessage(t('Location shared with buyer.'))
    } catch (e) {
      setTrackingError(e.message)
      setTrackingMessage('')
    }
  }
  const startSharing = () => {
    if (!navigator.geolocation) {
      setTrackingError(t('Location sharing is unavailable in this browser or page.'))
      return
    }
    setTrackingError('')
    setTrackingMessage('')
    watchId.current = navigator.geolocation.watchPosition((position) => {
      if (Date.now() - lastSentAt.current < 15000) return
      lastSentAt.current = Date.now()
      lastPosition.current = position
      void sharePosition(position)
    }, (error) => {
      setTrackingError(t(error.code === 1 ? 'Location permission was denied.' : error.code === 3 ? 'Device location request timed out.' : 'Device location is unavailable.'))
      setTrackingMessage('')
      setSharing(false)
      if (watchId.current !== null) navigator.geolocation.clearWatch(watchId.current)
      watchId.current = null
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })
    setSharing(true)
  }
  const stopSharing = () => {
    if (watchId.current !== null && navigator.geolocation) navigator.geolocation.clearWatch(watchId.current)
    watchId.current = null
    setSharing(false)
  }
  const shareEta = () => {
    if (!sharing || !lastPosition.current || Date.now() - lastPosition.current.timestamp > 60000) {
      setTrackingError(t('Start live location before sharing an arrival estimate.'))
      return
    }
    if (!etaMinutes || Number(etaMinutes) < 1 || Number(etaMinutes) > 1440) {
      setTrackingError(t('Enter an arrival estimate between 1 and 1440 minutes.'))
      return
    }
    void sharePosition(lastPosition.current, etaMinutes)
  }
  useEffect(() => () => {
    if (watchId.current !== null && navigator.geolocation) navigator.geolocation.clearWatch(watchId.current)
  }, [])
  return <div className="card stack">
    <div className="row"><b className="grow">{o.order_no} <span className="muted small">({o.type})</span></b><Badge v={ds} /><Badge v={o.status} /></div>
    <div className="form"><div><b>{t('Pick up from')}</b><p className="small">{claimed ? <>{o.pickup?.name}, {o.pickup?.phone}<br />{o.pickup?.address && `${o.pickup.address.line1}, ${o.pickup.address.district}, ${o.pickup.address.pincode}`}</> : `${o.vendor?.name}, ${o.vendor?.district}`}</p></div>
      <div><b>{t('Deliver to')}</b><p className="small">{claimed ? <>{o.shipping?.name}, {o.shipping?.phone}<br />{o.shipping?.line1}, {o.shipping?.district}, {o.shipping?.pincode}</> : `${o.shipping?.district}, ${o.shipping?.state}`}</p></div>
      <div><b>Items</b><p className="small">{o.items.map((i) => `${i.name} × ${i.quantity} ${i.unit}`).join(', ')}</p></div></div>
    <Timeline items={o.history} />
    {o.delivery.attempts > 0 && <p className="small muted">Failed attempts so far: {o.delivery.attempts}</p>}
    {['confirmed', 'preparing'].includes(o.status) && ['assigned', 'unassigned', 'offered'].includes(ds) && <p className="small muted">{t('Waiting for seller to prepare this order.')}</p>}
    <div className="row">
      {['assigned', 'unassigned', 'offered'].includes(ds) && o.status === 'ready_for_pickup' && <><button className="btn" onClick={() => send('accept', {}, 'Accepted. This order is now assigned to you.')}>{t('Accept delivery')}</button>{ds === 'offered' && <button className="btn ghost" onClick={() => send('decline', {}, 'Offer declined.')}>Decline</button>}</>}
      {ds === 'accepted' && <><button className="btn" onClick={() => send('pickup', {}, 'Marked as picked up.')}>{t('Mark picked up')}</button><button className="btn ghost" onClick={() => send('decline', {}, 'Declined.')}>Decline</button></>}
      {['picked_up', 'attempted'].includes(ds) && <button className="btn ghost" onClick={() => send('in_transit', {}, 'Marked in transit.')}>{t('Mark in transit')}</button>}
    </div>
    {canTrack && <div className="card stack"><h3>{t('Live delivery tracking')}</h3>
      <p className="small muted">{t('Share your GPS location with this order’s buyer while this page is open.')}</p>
      <div className="row"><button className="btn sm" onClick={sharing ? stopSharing : startSharing}>{t(sharing ? 'Stop live location' : 'Start live location')}</button>
        <Input label="Estimated arrival (minutes)" type="number" min="1" max="1440" value={etaMinutes} onChange={(e) => setEtaMinutes(e.target.value)} />
        <button className="btn sm ghost" onClick={shareEta}>{t('Share ETA')}</button></div>
      {trackingMessage && <p className="ok-msg" role="status">{trackingMessage}</p>}
      {trackingError && <p className="err" role="alert">{trackingError}</p>}
    </div>}
    {['in_transit', 'attempted'].includes(ds) && <div className="card stack"><h3>{t('Complete this delivery')}</h3><p className="small muted">{t('After you reach the buyer, confirm delivery with the customer code or proof photo.')}</p><div className="form">
      {o.type === 'retail' && <Input label="Customer's delivery code" inputMode="numeric" maxLength={4} value={otp} onChange={(e) => setOtp(e.target.value)} />}
      <div><label>Proof photo {o.type === 'wholesale' ? '(required)' : '(or use the code)'}</label><input type="file" accept="image/*" onChange={(e) => upload(e.target.files[0])} />{proof && <p className="small muted">Photo attached</p>}</div></div>
      {cod && <label className="small"><input type="checkbox" style={{ width: 'auto' }} checked={cashCollected} onChange={(e) => setCashCollected(e.target.checked)} /> {t('I confirm that I collected the cash payment.')}</label>}
      <button className="btn" disabled={(cod && !cashCollected) || (o.type === 'wholesale' && !proof)} onClick={() => send('deliver', { otp, proof_url: proof, cash_collected: cod ? cashCollected : undefined }, 'Delivery completed.')}>{t('Mark delivery complete')}</button>
      <div className="row"><input style={{ maxWidth: 320 }} placeholder="Reason (for an attempt or a failed delivery)" value={reason} onChange={(e) => setReason(e.target.value)} /><button className="btn ghost sm" disabled={!reason} onClick={() => send('attempt', { reason }, 'Attempt recorded. You can try again.')}>{t('Record failed attempt')}</button><button className="btn danger sm" disabled={!reason} onClick={() => send('fail', { reason, proof_url: proof }, 'Reported as failed.')}>Report failed delivery</button></div></div>}
  </div>
}
