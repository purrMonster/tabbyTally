import { StrictMode, useEffect, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { call, type Hello, type Lists } from './api'
import { LedgerPage, TodayPage } from './pages'
import { SettingsPage } from './settings'
import './style.css'
import { Field, Loaded, Problem, submit, useAction, useLoad } from './ui'

const NAV: [string, string, ReactNode][] = [
  ['today', 'Today', <path d="M7 3v3M17 3v3M4 9h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM8 13h3v3H8z" />],
  ['ledger', 'Ledger', <path d="M5 4h14v16H5zM9 4v16M12 8h4M12 12h4M12 16h4" />],
  ['settings', 'Settings', <path d="M4 7h9M17 7h3M4 17h3M11 17h9M15 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM9 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z" />],
]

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
  return <main className="door"><Loaded load={load}>{(person) => <><h1>Hello, {person.name}</h1><p>Choose a password for your side of the ledger. Only you see your accounts and payments.</p>
    <PasswordForm fresh label="New password" hint="At least 10 characters." button="Start" work={async (password) => { await call('invite/' + token, { password }); location.hash = '#/today'; onDone() }} /></>}</Loaded></main>
}

function SignIn({ hello, onDone }: { hello: Hello; onDone: () => void }) {
  const ready = hello.people.filter((p) => p.ready)
  const [chosen, setChosen] = useState(ready.length === 1 ? ready[0]!.id : '')
  const person = ready.find((p) => p.id === chosen)
  return <main className="door"><h1>tabbyTally</h1>
    {!ready.length ? <p>Nobody has joined yet. Open the invite link that was made when the app started.</p> : <>
      <div className="people" role="group" aria-label="Who is signing in">{ready.map((p) => <button key={p.id} className={'person ' + p.color} aria-pressed={p.id === chosen} onClick={() => setChosen(p.id)}>{p.name}</button>)}</div>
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
  const page = NAV.some(([key]) => key === route) ? route : 'today'
  const reloadLists = () => void lists.reload()
  return <div className={'app ' + hello.data.me.color}>
    <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}>Skip to the page</a>
    <nav aria-label="Pages"><p className="brand">tabbyTally<small className={'person ' + hello.data.me.color}>{hello.data.me.name}</small></p>
      <ul>{NAV.map(([key, label, icon]) => <li key={key}><a href={'#/' + key} aria-current={page === key ? 'page' : undefined}><svg viewBox="0 0 24 24" aria-hidden="true">{icon}</svg>{label}</a></li>)}</ul></nav>
    <main id="main" tabIndex={-1}><Loaded load={lists}>{(data) => <>
      <datalist id="payees">{data.payees.map((p) => <option key={p} value={p} />)}</datalist>
      {page === 'today' ? <TodayPage lists={data} reloadLists={reloadLists} /> : page === 'ledger' ? <LedgerPage lists={data} reloadLists={reloadLists} />
        : <SettingsPage hello={hello.data!} lists={data} reloadLists={reloadLists} reloadHello={refresh} />}
    </>}</Loaded></main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
