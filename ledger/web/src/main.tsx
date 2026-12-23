import '@fontsource-variable/source-serif-4/wght.css'
import type { Icon } from '@phosphor-icons/react'
import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { AheadPage } from './ahead'
import { call, type Hello, type Lists } from './api'
import { AheadIcon, Cat, LedgerIcon, SettingsIcon, TodayIcon } from './icons'
import { LedgerPage, TodayPage } from './pages'
import { SettingsPage } from './settings'
import './style.css'
import { Face, Field, Loaded, Problem, submit, useAction, useLoad } from './ui'

const NAV: [string, string, Icon][] = [['today', 'Today', TodayIcon], ['ahead', 'Ahead', AheadIcon], ['ledger', 'Ledger', LedgerIcon], ['settings', 'Settings', SettingsIcon]]
const Brand = () => <p className="brand"><Cat size={30} weight="fill" aria-hidden="true" />tabbyTally</p>

function useHash() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => { const update = () => { setHash(location.hash); scrollTo(0, 0) }; addEventListener('hashchange', update); return () => removeEventListener('hashchange', update) }, [])
  return hash.replace(/^#\//, '')
}

function Join({ token, onDone }: { token: string; onDone: () => void }) {
  const load = useLoad<{ name: string; username: string }>('invite/' + token)
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction()
  return <main className="door"><Brand /><Loaded load={load}>{(person) => <><h1>Hello, {person.name}</h1><p>Choose a password. Only you see your accounts and payments.</p>
    <form onSubmit={submit(() => run(async () => { await call('invite/' + token, { password }); location.hash = '#/today'; onDone() }))}>
      <Field label="Your username" hint="You need it to sign in next time.">{(id, hint) => <input id={id} aria-describedby={hint} readOnly autoComplete="username" value={person.username} />}</Field>
      <Field label="New password" hint="At least 10 characters.">{(id, hint) => <input id={id} aria-describedby={hint} type="password" required autoFocus minLength={10} maxLength={200} autoComplete="new-password"
        value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      <Problem>{error}</Problem><button className="main" disabled={busy}>Start</button></form></>}</Loaded></main>
}

function SignIn({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ username: '', password: '' })
  const { busy, error, run } = useAction()
  return <main className="door"><Brand /><h1>Sign in</h1>
    <form onSubmit={submit(() => run(async () => { await call('sign-in', form); onDone() }))}>
      <Field label="Username">{(id) => <input id={id} required autoFocus maxLength={100} autoComplete="username" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />}</Field>
      <Field label="Password">{(id) => <input id={id} type="password" required maxLength={200} autoComplete="current-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />}</Field>
      <Problem>{error}</Problem><button className="main" disabled={busy}>Sign in</button></form>
    <p className="quiet">New here, or forgot your password? Ask the person who runs this app.</p></main>
}

function App() {
  const route = useHash()
  const hello = useLoad<Hello>('hello')
  const lists = useLoad<Lists>(hello.data?.me ? 'lists' : null)
  useEffect(() => { const out = () => void hello.reload(); addEventListener('signed-out', out); return () => removeEventListener('signed-out', out) }, [hello.reload])
  const join = /^join\/([\w-]+)$/.exec(route)
  const refresh = () => void hello.reload()
  if (join) return <Join token={join[1]!} onDone={refresh} />
  if (!hello.data) return <main className="door"><Loaded load={hello}>{() => null}</Loaded></main>
  if (!hello.data.me) return <SignIn onDone={refresh} />
  const [first, section] = route.split('/') as [string, string | undefined]
  const page = NAV.some(([key]) => key === first) ? first : 'today'
  const reloadLists = () => void lists.reload()
  return <div className="app">
    <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}>Skip to the page</a>
    <header className="top"><Brand />
      <nav aria-label="Pages"><ul>{NAV.map(([key, label, Glyph]) => <li key={key}><a href={'#/' + key} aria-current={page === key ? 'page' : undefined}><Glyph size={22} weight={page === key ? 'fill' : 'regular'} aria-hidden="true" />{label}</a></li>)}</ul></nav>
      <a className="me" href="#/settings/people" aria-label={`${hello.data.me.name}, sign out or change password`}><Face person={hello.data.me} /><span>{hello.data.me.name}</span></a></header>
    <main id="main" tabIndex={-1}><Loaded load={lists}>{(data) => <>
      <datalist id="payees">{data.payees.map((p) => <option key={p} value={p} />)}</datalist>
      {page === 'today' ? <TodayPage lists={data} reloadLists={reloadLists} /> : page === 'ahead' ? <AheadPage lists={data} /> : page === 'ledger' ? <LedgerPage lists={data} reloadLists={reloadLists} />
        : <SettingsPage section={section} hello={hello.data!} lists={data} reloadLists={reloadLists} reloadHello={refresh} />}
    </>}</Loaded></main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
