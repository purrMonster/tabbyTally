import '@fontsource-variable/figtree/wght.css'
import '@fontsource/baloo-2/latin-700.css'
import type { Icon } from '@phosphor-icons/react'
import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { AheadPage } from './ahead'
import { call, type Hello, type Lists } from './api'
import { RemindersPage } from './bills'
import { PaymentSheet } from './entries'
import { AheadIcon, InvoicesIcon, LedgerIcon, Plus, SettingsIcon, SharedIcon, TodayIcon } from './icons'
import { InvoicesPage } from './invoices'
import { LedgerPage, TodayPage } from './pages'
import { SettingsPage } from './settings'
import { SharedPage } from './shared'
import { SavedListPage, StartingPage } from './starting'
import './style.css'
import { Field, Loaded, Problem, submit, useAction, useLoad } from './ui'

const NAV: [string, string, Icon][] = [['today', 'Today', TodayIcon], ['ahead', 'Ahead', AheadIcon], ['ledger', 'Ledger', LedgerIcon], ['shared', 'Shared', SharedIcon], ['invoices', 'Invoices', InvoicesIcon]]
const Brand = () => <p className="brand">tabbyTally</p>

function useHash() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => { 
    // Choosing a filter in the ledger changes the address too, and must not lose the place.
    const update = (e: HashChangeEvent) => { setHash(location.hash); if (![e.oldURL, e.newURL].every((url) => url.includes('#/ledger'))) scrollTo(0, 0) }
    ; addEventListener('hashchange', update); return () => removeEventListener('hashchange', update) }, [])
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

/** What went wrong at the provider, in words. The code comes back in the address. */
const DOOR: Record<string, (name: string) => string> = {
  unknown: (name) => `${name} knows you, but this app does not yet. Ask the person who runs it to add you.`,
  taken: () => 'Someone here already has your username. Ask the person who runs this app to connect the two.',
  refused: (name) => `${name} did not let you in to this app.`, expired: () => 'That took too long, or started in another window. Try again.',
  down: (name) => `${name} does not answer right now. Try again in a moment.`, failed: (name) => `Signing in with ${name} did not work. Try again.`,
}

function SignIn({ ways, trouble, onDone }: { ways: Hello['ways']; trouble?: string; onDone: () => void }) {
  const [form, setForm] = useState({ username: '', password: '' })
  const { busy, error, run } = useAction()
  return <main className="door"><Brand /><h1>Sign in</h1>
    {ways.oidc && <><Problem>{trouble && (DOOR[trouble] ?? DOOR.failed)!(ways.oidc)}</Problem><a className="button main" href="/api/oidc/start">Sign in with {ways.oidc}</a></>}
    {ways.oidc && ways.password && <p className="or">or with a password</p>}
    {ways.password && <form onSubmit={submit(() => run(async () => { await call('sign-in', form); onDone() }))}>
      <Field label="Username">{(id) => <input id={id} required autoFocus={!ways.oidc} maxLength={100} autoComplete="username" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />}</Field>
      <Field label="Password">{(id) => <input id={id} type="password" required maxLength={200} autoComplete="current-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />}</Field>
      <Problem>{error}</Problem><button className={ways.oidc ? undefined : 'main'} disabled={busy}>Sign in</button></form>}
    <p className="quiet">{ways.password ? 'New here, or forgot your password?' : 'New here?'} Ask the person who runs this app.</p></main>
}

function App() {
  const route = useHash()
  const hello = useLoad<Hello>('hello')
  const [adding, setAdding] = useState(false)
  const lists = useLoad<Lists>(hello.data?.me ? 'lists' : null, 60)
  useEffect(() => { const out = () => void hello.reload(); addEventListener('signed-out', out); return () => removeEventListener('signed-out', out) }, [hello.reload])
  const join = /^join\/([\w-]+)$/.exec(route)
  const refresh = () => void hello.reload()
  if (join) return <Join token={join[1]!} onDone={refresh} />
  if (!hello.data) return <main className="door"><Loaded load={hello}>{() => null}</Loaded></main>
  if (!hello.data.me) return <SignIn ways={hello.data.ways} trouble={/^sign-in\/(\w+)$/.exec(route)?.[1]} onDone={refresh} />
  const [first, section] = route.split('/') as [string, string | undefined]
  const page = ['settings', 'reminders', 'starting'].includes(first) || NAV.some(([key]) => key === first) ? first : 'today'
  const reloadLists = () => void lists.reload()
  return <div className="app">
    <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}>Skip to the page</a>
    <header className="top"><Brand />
      <button className="round" aria-label="Add an entry" disabled={!lists.data} onClick={() => setAdding(true)}><Plus size={21} aria-hidden="true" /></button>
      <a className="button round" href="#/settings" aria-label="Settings" aria-current={page === 'settings' ? 'page' : undefined}><SettingsIcon size={21} aria-hidden="true" /></a></header>
    <nav className="pages" aria-label="Pages"><ul>{NAV.map(([key, label, Glyph]) => <li key={key}><a href={'#/' + key} aria-current={page === key ? 'page' : undefined}><Glyph size={21} aria-hidden="true" />{label}</a></li>)}</ul></nav>
    <main id="main" tabIndex={-1}><Loaded load={lists}>{(data) => <>
      <datalist id="payees">{data.payees.map((p) => <option key={p} value={p} />)}</datalist>
      {page === 'today' ? <TodayPage lists={data} reloadLists={reloadLists} /> : page === 'ahead' ? <AheadPage lists={data} /> : page === 'ledger' ? <LedgerPage chosen={section} lists={data} reloadLists={reloadLists} />
        : page === 'shared' ? <SharedPage lists={data} reloadLists={reloadLists} /> : page === 'invoices' ? <InvoicesPage lists={data} reloadLists={reloadLists} />
        : page === 'starting' ? section === 'list' ? <SavedListPage lists={data} reloadLists={reloadLists} /> : <StartingPage lists={data} reloadLists={reloadLists} /> : page === 'reminders' ? <RemindersPage lists={data} reloadLists={reloadLists} /> : <SettingsPage section={section} hello={hello.data!} lists={data} reloadLists={reloadLists} reloadHello={refresh} />}
      {adding && <PaymentSheet lists={data} onClose={() => setAdding(false)} onDone={() => { reloadLists(); dispatchEvent(new Event('payment-added')) }} />}
    </>}</Loaded></main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
