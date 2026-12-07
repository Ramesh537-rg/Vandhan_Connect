import { Link, NavLink, Outlet } from 'react-router-dom'
import { Leaf, LayoutDashboard, Store, ShoppingCart, Package, UserRound, Boxes, Warehouse, Truck, ShieldCheck, Settings, LogOut, LogIn, UserPlus } from 'lucide-react'
import { useApp } from '../ui'
import { LANGS } from '../i18n'
import { initials, firstName } from './widgets'
import Notifications from './Notifications'
import './theme.css'

const ROLE_LABEL = {
  customer: 'Customer',
  seller: 'Seller',
  dealer: 'Dealer',
  delivery_partner: 'Delivery partner',
  admin: 'Admin',
  system_admin: 'System admin',
}

const PROMO = {
  visitor: { title: 'Forest products, community first', text: 'Log in to explore forest products or create an account to join the marketplace.', to: '/login', cta: 'Login to explore products' },
  customer: { title: 'Fresh from the forest', text: 'Honey, tamarind, mahua and more, straight from verified makers.', to: '/', cta: 'Browse market' },
  seller: { title: 'Grow your listings', text: 'Approved listings with clear photos sell faster.', to: '/sell', cta: 'Open workspace' },
  dealer: { title: 'Bulk stock, better margins', text: 'Buy wholesale, receive stock, and resell with confidence.', to: '/sell', cta: 'Open wholesale' },
  delivery_partner: { title: 'Your next delivery', text: 'Accept jobs, pick up, and confirm with the customer code.', to: '/deliver', cta: 'View deliveries' },
  admin: { title: 'Account review', text: 'Seller, dealer and delivery-partner applications waiting for a decision.', to: '/admin', cta: 'Open console' },
  system_admin: { title: 'Platform health', text: 'Settings, admin accounts and the audit trail.', to: '/system', cta: 'Open system' },
}

// Sidebar items for each role. Signed-out visitors see the public pages.
function navFor(user, t) {
  if (!user) {
    return [{ label: 'Menu', items: [
      { to: '/', label: 'Market', icon: Store, end: true },
      { to: '/login', label: 'Login', icon: LogIn },
      { to: '/register', label: 'Register', icon: UserPlus },
    ] }]
  }
  const dash = { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard }
  const account = { to: '/account', label: 'Account', icon: UserRound }
  const menu = {
    customer: [dash, { to: '/', label: 'Market', icon: Store, end: true }, { to: '/cart', label: 'Cart', icon: ShoppingCart }, { to: '/orders', label: 'Orders', icon: Package }],
    seller: [dash, { to: '/sell', label: 'Listings & orders', icon: Boxes }],
    dealer: [dash, { to: '/sell', label: 'Wholesale & stock', icon: Warehouse }],
    delivery_partner: [dash, { to: '/deliver', label: 'Deliveries', icon: Truck }],
    admin: [dash, { to: '/admin', label: 'Admin', icon: ShieldCheck }],
    system_admin: [dash, { to: '/admin', label: 'Admin console', icon: ShieldCheck }, { to: '/system', label: 'System', icon: Settings }],
  }
  return [
    { label: 'Menu', items: menu[user.role] || [dash] },
    { label: 'General', items: [account] },
  ]
}

export default function DashShell() {
  const { user, t, lang, changeLang, signOut, langError } = useApp()
  const groups = navFor(user, t)
  const promo = PROMO[user ? user.role : 'visitor']

  return (
    <div className="dash">
      <div className="dash-shell">
        <aside className="dash-side">
          <Link to={user ? '/dashboard' : '/'} className="dash-brand">
            <span className="dash-logo" aria-hidden="true"><Leaf size={20} /></span>
            <span>Vandhan<em> Connect</em></span>
          </Link>

          <nav className="dash-nav" aria-label="Main">
            {groups.map((g) => (
              <div className="dash-group-wrap" key={g.label}>
                <p className="dash-group">{t(g.label)}</p>
                {g.items.map(({ to, label, icon: Icon, end }) => (
                  <NavLink key={to + label} to={to} end={end} className="dash-link">
                    <Icon strokeWidth={1.8} aria-hidden="true" />
                    {t(label)}
                  </NavLink>
                ))}
              </div>
            ))}
          </nav>

          {promo && (
            <div className="dash-promo">
              <span className="dash-pill"><Leaf size={14} aria-hidden="true" /></span>
              <h3>{t(promo.title)}</h3>
              <p>{t(promo.text)}</p>
              <Link to={promo.to} className="dash-promo-btn">{t(promo.cta)}</Link>
            </div>
          )}
        </aside>

        <div className="dash-main">
          <header className="dash-top">
            <div className="dash-top-copy">
              <p className="dash-hello">{user ? `${t('Hello')}, ${firstName(user)}` : t('Welcome')}</p>
            </div>
            <div className="dash-top-actions">
              <label className="dash-lang">
                <span className="sr-only">{t('Language')}</span>
                <select aria-label={t('Language')} value={lang} onChange={(e) => changeLang(e.target.value)}>
                  {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              {user ? (
                <>
                <Notifications />
                <button type="button" className="dash-iconbtn" onClick={signOut} aria-label={t('Logout')} title={t('Logout')}>
                  <LogOut size={19} strokeWidth={1.8} aria-hidden="true" />
                </button>
                <div className="dash-user">
                  <span className="dash-avatar" aria-hidden="true">{initials(user.name)}</span>
                  <div>
                    <b>{user.name}</b>
                    <small>{t(ROLE_LABEL[user.role])}</small>
                  </div>
                </div>
                </>
              ) : (
                <div className="row">
                  <Link className="btn sm ghost" to="/register">{t('Register')}</Link>
                  <Link className="btn sm" to="/login">{t('Login')}</Link>
                </div>
              )}
            </div>
          </header>

          {langError && <p className="dash-lang-error" role="status">{langError}</p>}
          <main className="dash-content">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  )
}
