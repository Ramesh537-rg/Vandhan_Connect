import { useEffect, useState, useCallback } from 'react'
import { Routes, Route, Link, Navigate, useNavigate } from 'react-router-dom'
import { api, setToken, hasToken } from './api'
import { Ctx, Loading, useApp } from './ui'
import { makeT } from './i18n'
import Market from './pages/Market'
import Product from './pages/Product'
import { Login, Register } from './pages/Auth'
import { Cart, MyOrders, OrderPage } from './pages/Buyer'
import Account from './pages/Account'
import Vendor from './pages/Vendor'
import Delivery from './pages/Delivery'
import Admin from './pages/Admin'
import System from './pages/System'
import DashShell from './dash/DashShell'
import Home from './dash/Home'

// Every signed-in role lands on its own dashboard after login.
const HOME = '/dashboard'

// Route guard: signed-out visitors go to login; wrong roles go back to their dashboard.
function Guard({ roles, children }) {
  const { user, ready } = useApp()
  if (!ready) return <Loading />
  if (!user) return <Navigate to="/login" replace />
  if (roles && !roles.includes(user.role)) return <Navigate to={HOME} replace />
  return children
}

export default function App() {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(!hasToken())
  const [lang, setLang] = useState(localStorage.getItem('vc_lang') || 'en')
  const [langError, setLangError] = useState(null)
  const nav = useNavigate()
  const t = makeT(lang)

  const refresh = useCallback(async () => {
    try { const u = await api('/me'); setUser(u); if (u.language) setLang(u.language) }
    catch { setToken(null); setUser(null) } finally { setReady(true) }
  }, [])
  useEffect(() => { if (hasToken()) refresh() }, [refresh])
  useEffect(() => localStorage.setItem('vc_lang', lang), [lang])
  useEffect(() => { document.documentElement.lang = lang }, [lang])

  const signIn = (token, u) => { setToken(token); setUser(u); setReady(true); nav(HOME) }
  const signOut = () => { setToken(null); setUser(null); nav('/') }
  const changeLang = async (l) => {
    setLang(l)
    setLangError(null)
    if (user) {
      try { await api('/me', { method: 'PUT', body: { language: l } }) }
      catch { setLangError(makeT(l)('Language preference could not be saved. It will be used on this device.')) }
    }
  }

  return (
    <Ctx.Provider value={{ user, ready, refresh, signIn, signOut, changeLang, t, lang, langError }}>
      <Routes>
        {/* One layout for every screen: the sidebar shell. Visitors see the public pages with Login and Register in the header. */}
        <Route element={<DashShell />}>
          <Route path="/" element={<Market />} />
          <Route path="/product/:id" element={<Guard><Product /></Guard>} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/dashboard" element={<Guard><Home /></Guard>} />
          <Route path="/cart" element={<Guard roles={['customer']}><Cart /></Guard>} />
          <Route path="/orders" element={<Guard roles={['customer']}><MyOrders /></Guard>} />
          <Route path="/orders/:id" element={<Guard roles={['customer', 'dealer']}><OrderPage /></Guard>} />
          <Route path="/account" element={<Guard><Account /></Guard>} />
          <Route path="/sell" element={<Guard roles={['seller', 'dealer']}><Vendor /></Guard>} />
          <Route path="/deliver" element={<Guard roles={['delivery_partner']}><Delivery /></Guard>} />
          <Route path="/admin" element={<Guard roles={['admin', 'system_admin']}><Admin /></Guard>} />
          <Route path="/system" element={<Guard roles={['system_admin']}><System /></Guard>} />
          <Route path="*" element={<div className="empty">Page not found. <Link to="/">Go to the marketplace</Link></div>} />
        </Route>
      </Routes>
    </Ctx.Provider>
  )
}
