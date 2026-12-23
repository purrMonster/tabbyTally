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

function PasswordForm({ label, hint, button, fresh, work }: { label: string; hint?: string; button: string; fresh?: boolean; work: (password: string) => Promise<unknown> }) {
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction()
  return <form onSubmit={submit(() => run(() => work(password)))}>
    <Field label={label} hint={hint}>{(id, hintId) => <input id={id} aria-describedby={hintId} type="password" required autoFocus minLength={fresh ? 10 : undefined} maxLength={200}
      autoComplete={fresh ? 'new-password' : 'current-password'} value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
    <Problem>{error}</Problem><button className="main" disabled={busy}>{button}</button></form>
}

function Join({ token, onDone }: { token: string; onDone: () => void }) {
  const load = useLoad<{ name: string }>('invite/' + token)
  return <main className="door"><Brand /><Loaded load={load}>{(person) => <><h1>Hello, {person.name}</h1><p>Choose a password for your side of the ledger. Only you see your accounts and payments.</p>
    <PasswordForm fresh label="New password" hint="At least 10 characters." button="Start" work={async (password) => { await call('invite/' + token, { password }); location.hash = '#/today'; onDone() }} /></>}</Loaded></main>
}

function SignIn({ hello, onDone }: { hello: Hello; onDone: () => void }) {
  const ready = hello.people.filter((p) => p.ready)
  const [chosen, setChosen] = useState(ready.length === 1 ? ready[0]!.id : '')
  const person = ready.find((p) => p.id === chosen)
  return <main className="door"><Brand /><h1>Who’s there?</h1>
    {!ready.length ? <p>Nobody has joined yet. Open the invite link that was made when the app started.</p> : <>
      <div className="people" role="group" aria-label="Who is signing in">{ready.map((p) => <button key={p.id} aria-pressed={p.id === chosen} onClick={() => setChosen(p.id)}><Face person={p} />{p.name}</button>)}</div>
      {person && <PasswordForm key={person.id} label={`Password for ${person.name}`} button="Sign in" work={async (password) => { await call('sign-in', { person_id: person.id, password }); onDone() }} />}
    </>}</main>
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
  if (!hello.data.me) return <SignIn hello={hello.data} onDone={refresh} />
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
