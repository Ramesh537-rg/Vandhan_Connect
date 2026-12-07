import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Package, Truck, CheckCircle2, IndianRupee, Warehouse, ClipboardCheck, Store, AlertTriangle, Ban, Users, Ticket, Clock, Wallet, ShieldCheck, Settings, Activity, PackageCheck } from 'lucide-react'
import { api, qs, money, when } from '../api'
import { useApp, useLoad, Async, Badge, Photo } from '../ui'
import { ProductCard } from '../pages/Market'
import { Hero, StatRow, Panel, Notice, Bars, HBars, Gauge, OrderList, lastDays, count, sum, humanize, firstName } from './widgets'

const ACTIVE_ORDER = ['pending_payment', 'confirmed', 'preparing', 'ready_for_pickup', 'in_transit']

export default function Home() {
  const { user } = useApp()
  switch (user.role) {
    case 'customer': return <CustomerHome />
    case 'seller': return <SellerHome />
    case 'dealer': return <SellerHome dealer />
    case 'delivery_partner': return <DeliveryHome />
    case 'system_admin': return <SystemHome />
    default: return <AdminHome />
  }
}

/* ---------------------------------------------------------------- customer */

function CustomerHome() {
  const { user, t } = useApp()
  const q = useLoad(() => api('/orders' + qs({ per_page: 50 })), [])
  const products = useLoad(() => api('/products' + qs({ per_page: 6, sort: 'newest' })), [])
  useEffect(() => {
    const timer = setInterval(products.reload, 15000)
    return () => clearInterval(timer)
  }, [products.reload])
  return (
    <>
      <Hero
        eyebrow="Customer"
        title={`${t('Hello')}, ${firstName(user)}`}
        text="Fresh forest produce from verified makers, delivered to your door."
        actions={<Link className="btn honey" to="/">{t('Browse market')}</Link>}
      />
      <Async q={q}>
        {(d) => {
          const delivered = d.items.filter((o) => o.status === 'delivered')
          return (
            <>
              <StatRow
                cards={[
                  { label: 'Total orders', value: d.total, hint: 'All time', icon: Package, to: '/orders' },
                  { label: 'On the way', value: count(d.items, (o) => ACTIVE_ORDER.includes(o.status)), hint: 'Being prepared or delivered', icon: Truck, tone: 'warn', to: '/orders' },
                  { label: 'Delivered', value: delivered.length, hint: 'Recent orders', icon: CheckCircle2, tone: 'ok' },
                  { label: 'Total spent', value: money(sum(delivered, (o) => o.total)), hint: 'On delivered orders', icon: IndianRupee, hero: true },
                ]}
              />
              <div className="dash-grid two">
                <Panel title="Orders this week"><Bars data={lastDays(d.items)} /></Panel>
                <Panel title="Recent orders" action={<Link className="btn sm ghost" to="/orders">{t('View all')}</Link>}>
                  <OrderList items={d.items.slice(0, 5)} linkable />
                </Panel>
              </div>
              <Panel title={t('New products')} action={<Link className="btn sm ghost" to="/">{t('Browse market')}</Link>}>
                <Async q={products} empty="No products available yet.">
                  {(catalog) => <div className="grid">{catalog.items.map((p) => <ProductCard key={p.id} p={p} />)}</div>}
                </Async>
              </Panel>
            </>
          )
        }}
      </Async>
    </>
  )
}

/* ------------------------------------------------------- seller and dealer */

function SellerHome({ dealer = false }) {
  const { user, t } = useApp()
  return (
    <>
      <Hero
        eyebrow={dealer ? 'Dealer' : 'Seller'}
        title={dealer ? 'Wholesale desk' : 'Your shop'}
        text={dealer ? 'Buy bulk stock, receive it, and resell it to customers.' : 'Manage your listings, stock and incoming orders.'}
        actions={<Link className="btn honey" to="/sell">{t('Open workspace')}</Link>}
      />
      {user.approved ? (
        <SellerStats dealer={dealer} />
      ) : (
        <Notice
          title="Waiting for approval"
          text="Your application is being reviewed. Your numbers appear here once an admin approves it."
          action={<Link className="btn ghost" to="/sell">View application</Link>}
        />
      )}
    </>
  )
}

function SellerStats({ dealer }) {
  const { t } = useApp()
  const q = useLoad(async () => {
    const [prods, orders, purchases, inv, wholesaleProducts] = await Promise.all([
      api('/vendor/products' + qs({ per_page: 50 })),
      api('/vendor/orders' + qs({ per_page: 50 })),
      dealer ? api('/orders' + qs({ per_page: 50 })) : Promise.resolve(null),
      dealer ? api('/dealer/inventory' + qs({ per_page: 1 })) : Promise.resolve(null),
      dealer ? api('/wholesale/products' + qs({ per_page: 6, sort: 'newest' })) : Promise.resolve(null),
    ])
    return { prods, orders, purchases, inv, wholesaleProducts }
  }, [dealer])
  useEffect(() => {
    if (!dealer) return undefined
    const timer = setInterval(q.reload, 15000)
    return () => clearInterval(timer)
  }, [dealer, q.reload])

  return (
    <Async q={q}>
      {({ prods, orders, purchases, inv, wholesaleProducts }) => {
        const items = prods.items
        const active = count(items, (p) => p.status === 'active')
        const paused = count(items, (p) => p.status === 'paused')
        const low = items.filter((p) => p.status === 'active' && p.stock <= prods.low_stock_threshold)
        const newOrders = count(orders.items, (o) => o.status === 'confirmed')
        const earned = sum(orders.items.filter((o) => o.status === 'delivered'), (o) => o.total)
        const spent = dealer ? sum(purchases.items.filter((o) => o.status === 'delivered'), (o) => o.total) : 0

        const cards = dealer
          ? [
              { label: 'Stock lots', value: inv.total, hint: 'Received from wholesale', icon: Warehouse, to: '/sell' },
              { label: 'Purchases', value: purchases.total, hint: 'Bulk orders placed', icon: Package, to: '/orders' },
              { label: 'Resale listings', value: active, hint: `${items.length} total listings`, icon: Store, to: '/sell' },
              { label: 'Spent on stock', value: money(spent), hint: 'Delivered bulk orders', icon: Wallet, hero: true },
            ]
          : [
              { label: 'Active listings', value: active, hint: `${items.length} in total`, icon: Store, to: '/sell' },
              { label: 'Paused listings', value: paused, hint: 'Listings not currently visible', icon: ClipboardCheck, tone: 'warn', to: '/sell' },
              { label: 'New orders', value: newOrders, hint: 'Confirmed, ready to prepare', icon: PackageCheck, to: '/sell' },
              { label: 'Earnings', value: money(earned), hint: 'Delivered orders', icon: IndianRupee, hero: true },
            ]

        return (
          <>
            <StatRow cards={cards} />
            <div className="dash-grid two">
              <Panel title="Orders this week"><Bars data={lastDays(orders.items)} /></Panel>
              <Panel title="Listing status">
                <HBars
                  total={items.length || 1}
                  rows={['active', 'paused', 'out_of_stock', 'rejected', 'draft'].map((s) => ({ label: humanize(s), value: count(items, (p) => p.status === s) }))}
                />
              </Panel>
            </div>
            <div className="dash-grid even">
              <Panel title="Stock alerts">
                {low.length ? (
                  <ul className="dash-list">
                    {low.map((p) => (
                      <li key={p.id}>
                        <div className="dash-row">
                          <span className="dash-chip warn"><AlertTriangle size={17} aria-hidden="true" /></span>
                          <span className="dash-grow"><b>{p.name}</b><span className="small muted">{t('Low stock')}</span></span>
                          <b>{p.stock} {p.unit}</b>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">All active listings are above the low-stock level.</p>
                )}
              </Panel>
              <Panel title="Recent orders"><OrderList items={orders.items.slice(0, 5)} /></Panel>
            </div>
            {dealer && <Panel title={t('Wholesale stock available')} action={<Link className="btn sm ghost" to="/sell">{t('Browse bulk stock')}</Link>}>
              {wholesaleProducts.items.length
                ? <div className="grid">{wholesaleProducts.items.map((p) => <Link key={p.id} to="/sell" className="card product">
                  <Photo p={p} /><div className="body"><b>{p.name}</b><div className="small muted">{p.vendor.name} · {p.vendor.district}</div>
                    <div className="price">{money(p.wholesale_price)}<span className="small muted"> / {p.unit}</span></div>
                    <div className="small">{t('Minimum order')}: {p.moq} {p.unit} · {p.stock} {t('available')}</div></div>
                </Link>)}</div>
                : <p className="muted">{t('No wholesale stock available right now.')}</p>}
            </Panel>}
          </>
        )
      }}
    </Async>
  )
}

/* ---------------------------------------------------------------- delivery */

function DeliveryHome() {
  const { user, t } = useApp()
  return (
    <>
      <Hero
        eyebrow="Delivery partner"
        title={`${t('Hello')}, ${firstName(user)}`}
        text="Accept an available job to claim it, pick up from the seller, then confirm delivery with the customer's code."
        actions={<Link className="btn honey" to="/deliver">{t('Open deliveries')}</Link>}
      />
      {user.approved ? (
        <DeliveryStats />
      ) : (
        <Notice title="Waiting for activation" text="An admin will review your delivery partner application. Available jobs show up here after approval." />
      )}
    </>
  )
}

function DeliveryStats() {
  const { t } = useApp()
  const q = useLoad(async () => {
    const [active, history] = await Promise.all([
      api('/delivery/jobs' + qs({ scope: 'active', per_page: 50 })),
      api('/delivery/jobs' + qs({ scope: 'history', per_page: 50 })),
    ])
    return { active, history }
  }, [])
  useEffect(() => {
    const timer = setInterval(q.reload, 15000)
    return () => clearInterval(timer)
  }, [q.reload])

  return (
    <Async q={q}>
      {({ active, history }) => {
        const delivered = history.items.filter((o) => o.status === 'delivered')
        return (
          <>
            <StatRow
              cards={[
                { label: 'Available jobs', value: count(active.items, (o) => ['unassigned', 'offered', 'assigned'].includes(o.delivery.status)), hint: 'Accept to claim a job', icon: Truck, tone: 'warn', hero: true, to: '/deliver' },
                { label: 'On route', value: count(active.items, (o) => ['accepted', 'picked_up', 'in_transit'].includes(o.delivery.status)), hint: 'Picked up or in transit', icon: Activity, to: '/deliver' },
                { label: 'Completed', value: history.total, hint: 'Delivered or closed', icon: CheckCircle2, tone: 'ok', to: '/deliver' },
                { label: 'Failed', value: count(history.items, (o) => o.status === 'delivery_failed'), hint: 'Recent, needs follow-up', icon: Ban, tone: 'bad', to: '/deliver' },
              ]}
            />
            <div className="dash-grid two">
              <Panel title="Available jobs & active deliveries" action={<Link className="btn sm ghost" to="/deliver">{t('Open')}</Link>}>
                {active.items.length ? (
                  <ul className="dash-list">
                    {active.items.slice(0, 6).map((o) => (
                      <li key={o.id}>
                        <Link className="dash-row" to="/deliver">
                          <span className="dash-chip"><Truck size={17} aria-hidden="true" /></span>
                          <span className="dash-grow">
                            <b>{o.order_no}</b>
                            <span className="small muted">{o.shipping?.district || t('Delivery address')}</span>
                          </span>
                          <span className="dash-right"><Badge v={o.delivery.status} /></span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">{t('No available jobs or active deliveries right now.')}</p>
                )}
              </Panel>
              <Panel title="Completed this week"><Bars data={lastDays(delivered, 'updated_at')} /></Panel>
            </div>
          </>
        )
      }}
    </Async>
  )
}

/* ------------------------------------------------------------------- admin */

function AdminHome() {
  const { t } = useApp()
  const q = useLoad(() => api('/admin/dashboard'), [])
  return (
    <>
      <Hero
        eyebrow="Staff"
        title="Admin control room"
        text="Account applications, deliveries and support, in one place."
        actions={<Link className="btn honey" to="/admin">{t('Open console')}</Link>}
      />
      <Async q={q}>
        {(d) => {
          const byStatus = d.users_by_status || {}
          const totalUsers = Object.values(byStatus).reduce((a, b) => a + b, 0)
          const roles = Object.entries(d.users_by_role || {}).map(([k, v]) => ({ label: humanize(k), value: v }))
          const orders = Object.entries(d.orders_by_status || {}).map(([k, v]) => ({ label: humanize(k), value: v }))
          return (
            <>
              <StatRow
                cards={[
                  { label: 'Accounts to review', value: d.pending_applications, hint: 'Sellers, dealers, partners', icon: ClipboardCheck, tone: 'warn', hero: true, to: '/admin' },
                  { label: 'Unassigned deliveries', value: d.unassigned_deliveries, hint: 'Ready, no partner yet', icon: Truck, tone: 'bad', to: '/admin' },
                  { label: 'Open support', value: d.open_tickets, hint: 'Tickets and reports', icon: Ticket, to: '/admin' },
                  { label: 'Refunds pending', value: d.refunds_pending, hint: 'Recorded, not yet paid out', icon: Wallet, tone: 'warn', to: '/admin' },
                  { label: 'Paid volume', value: money(d.paid_volume), hint: 'All paid orders', icon: IndianRupee, tone: 'ok' },
                ]}
              />
              <div className="dash-grid two">
                <Panel title="Orders by status"><HBars rows={orders} total={Math.max(1, ...orders.map((o) => o.value))} /></Panel>
                <Panel title="Active accounts">
                  <Gauge pct={totalUsers ? ((byStatus.active || 0) / totalUsers) * 100 : 0} label={`of ${totalUsers} accounts`} />
                </Panel>
              </div>
              <div className="dash-grid even">
                <Panel title="Users by role"><HBars rows={roles} total={totalUsers || 1} /></Panel>
                <Panel title="Quick links">
                  <ul className="dash-list">
                    <li><Link className="dash-row" to="/admin"><span className="dash-chip"><ClipboardCheck size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Review account applications')}</b><span className="small muted">{t('Approve or reject seller, dealer and partner accounts')}</span></span></Link></li>
                    <li><Link className="dash-row" to="/admin"><span className="dash-chip"><Truck size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Assign deliveries')}</b><span className="small muted">{t('Match ready orders with partners')}</span></span></Link></li>
                    <li><Link className="dash-row" to="/admin"><span className="dash-chip"><Ticket size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Support & reports')}</b><span className="small muted">{t('Resolve open tickets')}</span></span></Link></li>
                  </ul>
                </Panel>
              </div>
            </>
          )
        }}
      </Async>
    </>
  )
}

/* ------------------------------------------------------------------ system */

const SETTING_ROWS = [
  ['low_stock_threshold', 'Low-stock warning at', (v) => `${v} units`],
  ['retail_delivery_fee', 'Retail delivery fee', (v) => money(v)],
  ['unpaid_expiry_minutes', 'Unpaid orders expire after', (v) => `${v} min`],
  ['max_failed_logins', 'Lock after failed logins', (v) => `${v} tries`],
]

function SystemHome() {
  const { user, t } = useApp()
  const q = useLoad(async () => {
    const [admins, audit, settings] = await Promise.all([api('/system/admins'), api('/system/audit' + qs({ per_page: 8 })), api('/system/settings')])
    return { admins: admins.items, audit, settings }
  }, [])
  return (
    <>
      <Hero
        eyebrow="System admin"
        title={`${t('Hello')}, ${firstName(user)}`}
        text="Admin accounts, platform settings and the audit trail."
        actions={<Link className="btn honey" to="/system">{t('Platform settings')}</Link>}
      />
      <Async q={q}>
        {({ admins, audit, settings }) => (
          <>
            <StatRow
              cards={[
                { label: 'Admin accounts', value: admins.length, hint: 'Admins and system admins', icon: Users, to: '/system' },
                { label: 'Active', value: count(admins, (a) => a.status === 'active'), hint: 'Able to sign in', icon: ShieldCheck, tone: 'ok', to: '/system' },
                { label: 'Audit entries', value: audit.total, hint: 'Every sensitive change', icon: Activity, to: '/system' },
                { label: 'Failed-login lock', value: settings.max_failed_logins, hint: `Locks for ${settings.lockout_minutes} min`, icon: Settings, hero: true, to: '/system' },
              ]}
            />
            <div className="dash-grid two">
              <Panel title="Recent activity" action={<Link className="btn sm ghost" to="/system">{t('Full log')}</Link>}>
                {audit.items.length ? (
                  <ul className="dash-list">
                    {audit.items.map((a) => (
                      <li key={a.id}>
                        <div className="dash-row">
                          <span className="dash-chip"><Clock size={17} aria-hidden="true" /></span>
                          <span className="dash-grow">
                            <b className="dash-mono">{a.action}</b>
                            <span className="small muted">{a.entity} · {a.actor_role?.replaceAll('_', ' ')} · {when(a.at)}</span>
                          </span>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">No activity yet.</p>
                )}
              </Panel>
              <Panel title="Platform settings" action={<Link className="btn sm ghost" to="/system">{t('Edit')}</Link>}>
                {SETTING_ROWS.map(([k, label, fmt]) => (
                  <div className="dash-kv" key={k}>
                    <span>{t(label)}</span>
                    <b>{fmt(settings[k])}</b>
                  </div>
                ))}
              </Panel>
            </div>
            <div className="dash-grid even">
              <Panel title="Admin accounts">
                <ul className="dash-list">
                  {admins.map((a) => (
                    <li key={a.id}>
                      <div className="dash-row">
                        <span className="dash-chip"><Users size={17} aria-hidden="true" /></span>
                        <span className="dash-grow"><b>{a.name}</b><span className="small muted">{humanize(a.role)} · {a.email}</span></span>
                        <span className="dash-right"><Badge v={a.status} /></span>
                      </div>
                    </li>
                  ))}
                </ul>
              </Panel>
              <Panel title="Quick links">
                <ul className="dash-list">
                  <li><Link className="dash-row" to="/system"><span className="dash-chip"><Users size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Manage admin accounts')}</b><span className="small muted">{t('Create or suspend staff')}</span></span></Link></li>
                  <li><Link className="dash-row" to="/system"><span className="dash-chip"><Settings size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Platform settings')}</b><span className="small muted">{t('Fees, expiry and stock rules')}</span></span></Link></li>
                  <li><Link className="dash-row" to="/admin"><span className="dash-chip"><ShieldCheck size={17} aria-hidden="true" /></span><span className="dash-grow"><b>{t('Admin console')}</b><span className="small muted">{t('Accounts, orders and support')}</span></span></Link></li>
                </ul>
              </Panel>
            </div>
          </>
        )}
      </Async>
    </>
  )
}

