let token = localStorage.getItem('vc_token')
export const setToken = (t) => { token = t; t ? localStorage.setItem('vc_token', t) : localStorage.removeItem('vc_token') }
export const hasToken = () => !!token

export async function api(path, { method = 'GET', body, form } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (body) headers['Content-Type'] = 'application/json'
  const res = await fetch('/api' + path, { method, headers, body: form || (body ? JSON.stringify(body) : undefined) })
  const ct = res.headers.get('content-type') || ''
  const data = ct.includes('json') ? await res.json() : null
  if (!res.ok) {
    const e = data?.error || { message: 'Something went wrong. Please try again.' }
    throw Object.assign(new Error(e.message), { code: e.code, details: e.details, status: res.status })
  }
  return data
}

export const qs = (o) => {
  const p = new URLSearchParams()
  Object.entries(o).forEach(([k, v]) => v !== '' && v != null && p.set(k, v))
  const s = p.toString()
  return s ? '?' + s : ''
}

// Photos go straight to Cloudinary with a short-lived signature from the server when it is configured
// (the API secret never reaches the browser); otherwise they are stored by the API itself.
let cloudOff = false
export async function uploadImage(file) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) throw new Error('Choose a JPG, PNG or WebP image.')
  if (file.size > 5 * 1024 * 1024) throw new Error('The image must be 5 MB or smaller.')
  if (!cloudOff) {
    let sig = null
    try { sig = await api('/uploads/sign', { method: 'POST' }) } catch (e) { if (e.status === 501) cloudOff = true; else throw e }
    if (sig) {
      const f = new FormData()
      f.append('file', file)
      ;['api_key', 'timestamp', 'folder', 'allowed_formats', 'signature'].forEach((k) => f.append(k, sig[k]))
      const res = await fetch(sig.upload_url, { method: 'POST', body: f })
      const c = await res.json().catch(() => null)
      if (!res.ok || !c?.public_id) throw new Error(c?.error?.message || 'The image upload failed. Please try again.')
      return api('/uploads/image/register', { method: 'POST', body: { public_id: c.public_id, version: c.version, signature: c.signature, secure_url: c.secure_url, format: c.format === 'jpeg' ? 'jpg' : c.format, bytes: c.bytes } })
    }
  }
  const f = new FormData(); f.append('file', file)
  return api('/uploads/image', { method: 'POST', form: f })
}
// Cloudinary serves resized, optimised copies by URL; locally stored photos are used as they are.
export const thumb = (url, w = 480) => (url && url.includes('res.cloudinary.com') && url.includes('/image/upload/') ? url.replace('/image/upload/', `/image/upload/c_fill,w_${w},q_auto,f_auto/`) : url)
export async function uploadDocument(file) {
  const f = new FormData(); f.append('file', file)
  return api('/uploads/document', { method: 'POST', form: f })
}
export const money = (n) => '₹' + Number(n ?? 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const when = (s) => (s ? new Date(s).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '')
