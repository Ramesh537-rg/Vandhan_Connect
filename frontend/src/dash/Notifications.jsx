import { useEffect, useState, useCallback } from 'react'
import { Bell } from 'lucide-react'
import { api, when } from '../api'

export default function Notifications() {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState({ items: [], unread: 0 })
  const load = useCallback(() => api('/notifications?per_page=15').then(setData).catch(() => {}), [])
  useEffect(() => { load(); const id = setInterval(load, 60000); return () => clearInterval(id) }, [load])
  const readOne = async (n) => { if (!n.read) { await api(`/notifications/${n.id}/read`, { method: 'POST' }); load() } }
  const readAll = async () => { await api('/notifications/read-all', { method: 'POST' }); load() }
  return <div className="notif">
    <button type="button" className="dash-iconbtn" aria-label={`Notifications${data.unread ? `, ${data.unread} unread` : ''}`} aria-expanded={open}
      onClick={() => { setOpen(!open); if (!open) load() }}>
      <Bell size={19} strokeWidth={1.8} aria-hidden="true" />
      {data.unread > 0 && <span className="notif-count">{data.unread > 9 ? '9+' : data.unread}</span>}
    </button>
    {open && <div className="notif-panel card stack" role="dialog" aria-label="Notifications">
      <div className="row"><b className="grow">Notifications</b>{data.unread > 0 && <button className="btn sm ghost" onClick={readAll}>Mark all read</button>}</div>
      {data.items.length === 0 && <p className="small muted">Nothing yet. Order, payment and delivery updates appear here.</p>}
      {data.items.map((n) => <button key={n.id} type="button" className={'notif-item' + (n.read ? '' : ' new')} onClick={() => readOne(n)}>
        <span>{n.body}</span><small className="muted">{when(n.at)}</small></button>)}
    </div>}
  </div>
}
