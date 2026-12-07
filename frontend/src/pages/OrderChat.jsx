import { useEffect, useState } from 'react'
import { api, when } from '../api'
import { useLoad } from '../ui'

export default function OrderChat({ orderId }) {
  const [open, setOpen] = useState(false)
  const [message, setMessage] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const q = useLoad(() => open ? api(`/orders/${orderId}/messages?per_page=50`) : Promise.resolve({ items: [] }), [orderId, open])

  useEffect(() => {
    if (!open) return undefined
    const timer = setInterval(q.reload, 10000)
    return () => clearInterval(timer)
  }, [open, q.reload])

  const send = async (e) => {
    e.preventDefault()
    if (!message.trim() || sending) return
    setSending(true)
    setSendError('')
    try {
      await api(`/orders/${orderId}/messages`, { method: 'POST', body: { message: message.trim() } })
      setMessage('')
      await q.reload()
    } catch (e) {
      setSendError(e.message)
    } finally { setSending(false) }
  }

  return <section className="card stack">
    <div className="row"><b className="grow">Buyer-seller order chat</b><button type="button" className="btn sm ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide chat' : 'Open chat'}</button></div>
    {open && <>
      <p className="small muted">Both the buyer and seller can send and reply here. Messages are private to this order.</p>
      <div className="stack" aria-live="polite">
        {q.error && <p className="err" role="alert">{q.error}</p>}
        {!q.error && !q.loading && !q.data?.items?.length && <p className="small muted">No messages yet. Start a private conversation about this order.</p>}
        {(q.data?.items || []).slice().reverse().map((row) => <div key={row.id} className="card">
          <div className="row"><b className="grow">{row.sender_name}</b><span className="small muted">{when(row.created_at)}</span></div>
          <p className="small" style={{ whiteSpace: 'pre-wrap' }}>{row.message}</p>
        </div>)}
      </div>
      {sendError && <p className="err" role="alert">{sendError}</p>}
      <form className="stack" onSubmit={send}>
        <label htmlFor={`order-message-${orderId}`}>Your message</label>
        <textarea id={`order-message-${orderId}`} rows="2" maxLength="2000" value={message} onChange={(e) => setMessage(e.target.value)} />
        <button className="btn sm" disabled={!message.trim() || sending}>{sending ? 'Sending…' : 'Send message'}</button>
      </form>
    </>}
  </section>
}
