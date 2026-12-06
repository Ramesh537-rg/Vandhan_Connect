import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useApp, Input, Select, useForm, useAction } from '../ui'

export function Login() {
  const { signIn, t } = useApp()
  const [v, on] = useForm({ identifier: '', password: '' })
  const [act, Box] = useAction()
  const go = (e) => { e.preventDefault(); act(async () => { const r = await api('/auth/login', { method: 'POST', body: { identifier: v.identifier.trim(), password: v.password } }); signIn(r.token, r.user) }) }
  return (
    <form className="card stack auth-form login-form" onSubmit={go}>
      <h1>{t('Login')}</h1>
      <Input label="Email or mobile number" required value={v.identifier} onChange={on('identifier')} autoComplete="username" inputMode="text" placeholder="you@example.com or 9876543210" />
      <Input label="Password" type="password" required value={v.password} onChange={on('password')} autoComplete="current-password" />
      <Box /><button className="btn">{t('Login')}</button>
      <p className="small muted">{t('New here?')} <Link to="/register">{t('Create an account')}</Link></p>
    </form>
  )
}

const ROLE_HELP = {
  customer: 'Buy products for personal use. Active right away.',
  seller: 'List forest produce. You must complete a profile and get admin approval before selling.',
  dealer: 'Buy in bulk and resell. Needs a profile and admin approval.',
  delivery_partner: 'Deliver orders. An admin activates your account after review.',
}

export function Register() {
  const { signIn, t } = useApp()
  const [v, on] = useForm({ name: '', email: '', phone: '', password: '', role: 'customer' })
  const [act, Box] = useAction()
  const go = (e) => { e.preventDefault(); act(async () => { const r = await api('/auth/register', { method: 'POST', body: v }); signIn(r.token, r.user) }) }
  return (
    <form className="card stack auth-form register-form" onSubmit={go}>
      <h1>{t('Register')}</h1>
      <Select label="I want to" value={v.role} onChange={on('role')} options={[['customer', 'Buy products'], ['seller', 'Sell products'], ['dealer', 'Buy in bulk and resell'], ['delivery_partner', 'Deliver orders']]} />
      <p className="small muted">{t(ROLE_HELP[v.role])}</p>
      <Input label="Full name" required minLength={2} value={v.name} onChange={on('name')} />
      <Input label="Email" type="email" required value={v.email} onChange={on('email')} autoComplete="username" />
      <Input label="Mobile number (10 digits)" required pattern="[6-9][0-9]{9}" value={v.phone} onChange={on('phone')} />
      <Input label="Password (8+ characters, a letter and a number)" type="password" required minLength={8} value={v.password} onChange={on('password')} autoComplete="new-password" />
      <Box /><button className="btn">{t('Register')}</button>
      <p className="small muted">{t('Already registered?')} <Link to="/login">{t('Log in')}</Link></p>
    </form>
  )
}
