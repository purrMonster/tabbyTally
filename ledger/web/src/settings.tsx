import { useState } from 'react'
import { boxState, call, day, type Hello, type Lists, type Mailbox, type Settings } from './api'
import { UnlistedSenders } from './pages'
import { Choice, Field, Loaded, Problem, submit, useAction, useLoad } from './ui'

const HOSTS: [string, string][] = [['imap.purelymail.com', 'Purelymail'], ['imap.gmail.com', 'Gmail'], ['', 'Another provider']]
const KINDS: [string, string][] = [['bank', 'Bank account'], ['card', 'Credit card'], ['loan', 'Loan'], ['wallet', 'Wallet'], ['cash', 'Cash']]
const BANKS = ['HDFC Bank', 'ICICI Bank', 'Axis Bank', 'State Bank of India', 'SBI Card', 'Federal Bank', 'IndusInd Bank', 'YES Bank']

function AddMailbox({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ username: '', password: '', host: HOSTS[0]![0], other: '', folder: 'INBOX', since: new Date().toLocaleDateString('en-CA').slice(0, 7) + '-01' })
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part })
  const { busy, error, run } = useAction()
  return <form className="card form" autoComplete="off" onSubmit={submit(async () => {
    if (await run(async () => call('mailboxes', { username: form.username, password: form.password, host: form.host || form.other, folder: form.folder, since: form.since }))) {
      set({ username: '', password: '' })
      onDone()
    }
  })}>
    <h3>Connect a mailbox</h3>
    <Field label="Provider">{(id) => <select id={id} value={form.host} onChange={(e) => set({ host: e.target.value })}>{HOSTS.map(([host, name]) => <option key={name} value={host}>{name}</option>)}</select>}</Field>
    {!form.host && <Field label="Incoming mail server" hint="The app cannot check who really sent an email here, so it asks you before entering each payment.">{(id, hint) =>
      <input id={id} aria-describedby={hint} required placeholder="imap.example.com" value={form.other} onChange={(e) => set({ other: e.target.value })} />}</Field>}
    <Field label="Email address">{(id) => <input id={id} type="email" required autoComplete="off" value={form.username} onChange={(e) => set({ username: e.target.value })} />}</Field>
    <Field label={form.host === 'imap.gmail.com' ? 'App password' : 'Mailbox password'} hint={form.host === 'imap.gmail.com'
      ? 'Google needs an app password here, not your normal one. Make it at myaccount.google.com/apppasswords.' : 'Kept encrypted on this Mac. This page can never show it again.'}>{(id, hint) =>
      <input id={id} aria-describedby={hint} type="password" required autoComplete="new-password" value={form.password} onChange={(e) => set({ password: e.target.value })} />}</Field>
    <Field label="Read mail from" hint="Earlier emails are left alone.">{(id, hint) => <input id={id} aria-describedby={hint} type="date" required value={form.since} onChange={(e) => set({ since: e.target.value })} />}</Field>
    <Problem>{error}</Problem>
    <button className="main" disabled={busy}>Connect</button>
  </form>
}

function MailboxCard({ box, onDone }: { box: Mailbox; onDone: () => void }) {
  const [asking, setAsking] = useState<'password' | 'disconnect'>()
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction()
  const act = (path: string, body = {}) => run(async () => { await call(`mailboxes/${box.id}/${path}`, body); setAsking(undefined); setPassword(''); onDone() })
  const state = boxState(box)
  return <li className="card">
    <h3>{box.username}</h3><p className={state.tone === 'bad' ? 'problem' : 'quiet'}>{state.text}</p>
    <p><small>{box.host}, reading from {day(box.start_date)}. {box.stored} {box.stored === 1 ? 'email' : 'emails'} kept.</small></p>
    <Problem>{error}</Problem>
    {asking === 'password' ? <form onSubmit={submit(() => act('password', { password }))}>
      <Field label="New mailbox password">{(id) => <input id={id} type="password" autoComplete="new-password" autoFocus required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      <div className="actions"><button className="main" disabled={busy}>Save password</button><button type="button" onClick={() => setAsking(undefined)}>Cancel</button></div></form>
      : asking === 'disconnect' ? <><p>The app forgets this mailbox’s password and stops reading it. Emails and entries it already has are kept.</p>
        <div className="actions"><button className="danger" disabled={busy} onClick={() => act('disconnect')}>Disconnect</button><button onClick={() => setAsking(undefined)}>Cancel</button></div></>
        : <div className="actions"><button onClick={() => setAsking('password')}>{box.login_saved_at ? 'Change password' : 'Connect again'}</button>
          {box.login_saved_at && <><button disabled={busy} onClick={() => act(box.enabled ? 'pause' : 'resume')}>{box.enabled ? 'Pause' : 'Resume'}</button>
            <button onClick={() => setAsking('disconnect')}>Disconnect</button></>}</div>}
  </li>
}

function Senders({ data, onDone }: { data: Settings; onDone: () => void }) {
  const [form, setForm] = useState({ pattern: '', name: '' })
  const { busy, error, run } = useAction()
  const send = (pattern: string, name: string, allowed: boolean) => run(async () => { await call('senders', { pattern, name, allowed }); setForm({ pattern: '', name: '' }); onDone() })
  return <>
    <p className="quiet">The app looks at who sent each email and opens it only if the sender is listed here. A domain covers every address under it.</p>
    {data.unlisted.length > 0 && <div className="card"><h3>Not on the list</h3><p>These look like banks, cards or shops. Allowing one also fetches its earlier emails.</p><UnlistedSenders senders={data.unlisted} onDone={onDone} /></div>}
    <Problem>{error}</Problem>
    <ul className="plainlist card">{data.senders.map((s) => <li key={s.pattern}><span><b>{s.name}</b><small>{s.pattern}{!s.allowed && ', never opened'}</small></span>
      <button disabled={busy} aria-label={`${s.allowed ? 'Stop opening' : 'Allow'} ${s.pattern}`} onClick={() => send(s.pattern, s.name, !s.allowed)}>{s.allowed ? 'Stop opening' : 'Allow'}</button></li>)}</ul>
    <form className="card form" onSubmit={submit(() => send(form.pattern, form.name, true))}><h3>Add a sender</h3>
      <Field label="Address or domain">{(id) => <input id={id} required placeholder="orders@shop.com or shop.com" autoCapitalize="none" value={form.pattern} onChange={(e) => setForm({ ...form, pattern: e.target.value })} />}</Field>
      <Field label="Name">{(id) => <input id={id} required maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <button disabled={busy}>Add sender</button></form>
  </>
}

function Accounts({ lists, onDone }: { lists: Lists; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', bank: '', kind: 'bank', last4: '' })
  const [extra, setExtra] = useState<{ id: string; last4: string; product: 'account' | 'card' | 'loan' }>()
  const { busy, error, run } = useAction()
  const act = (path: string, body: unknown) => run(async () => { await call(path, body); setExtra(undefined); onDone() })
  return <>
    <p className="quiet">The last four digits tell the app which account an email is about. A replaced card can have several numbers.</p>
    <Problem>{error}</Problem>
    {lists.accounts.length > 0 && <ul className="plainlist card">{lists.accounts.map((a) => <li key={a.id}>
      <span><b>{a.name}</b><small>{a.bank}, {KINDS.find(([k]) => k === a.kind)?.[1].toLowerCase()}{a.numbers.length > 0 && `, ending ${a.numbers.join(', ')}`}{a.closed && ', closed'}</small>
        {extra?.id === a.id && <form onSubmit={submit(() => act(`accounts/${a.id}/numbers`, { last4: extra.last4, product: extra.product }))}>
          <Field label="Last four digits">{(id) => <input id={id} inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required autoFocus value={extra.last4} onChange={(e) => setExtra({ ...extra, last4: e.target.value })} />}</Field>
          <Choice legend="This number is on" value={extra.product} options={[['account', 'The account'], ['card', 'A card'], ['loan', 'A loan']]} onChange={(product) => setExtra({ ...extra, product })} />
          <div className="actions"><button className="main" disabled={busy}>Add number</button><button type="button" onClick={() => setExtra(undefined)}>Cancel</button></div></form>}</span>
      {extra?.id !== a.id && <span className="actions"><button aria-label={`Add a number to ${a.name}`} onClick={() => setExtra({ id: a.id, last4: '', product: a.kind === 'card' ? 'card' : a.kind === 'loan' ? 'loan' : 'account' })}>Add number</button>
        <button disabled={busy} aria-label={`${a.closed ? 'Reopen' : 'Mark closed'}: ${a.name}`} onClick={() => act(`accounts/${a.id}/closed`, { closed: !a.closed })}>{a.closed ? 'Reopen' : 'Mark closed'}</button></span>}
    </li>)}</ul>}
    <form className="card form" onSubmit={submit(async () => { if (await act('accounts', { ...form, last4: form.last4 || null })) setForm({ name: '', bank: '', kind: 'bank', last4: '' }) })}><h3>Add an account</h3>
      <Field label="Name">{(id) => <input id={id} required maxLength={80} placeholder="HDFC savings" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Field label="Kind">{(id) => <select id={id} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{KINDS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>}</Field>
      <Field label="Bank" hint="Pick from the list where you can, so emails match.">{(id, hint) => <><input id={id} aria-describedby={hint} list="banks" required maxLength={80} value={form.bank} onChange={(e) => setForm({ ...form, bank: e.target.value })} />
        <datalist id="banks">{BANKS.map((b) => <option key={b} value={b} />)}</datalist></>}</Field>
      <Field label="Last four digits">{(id) => <input id={id} inputMode="numeric" pattern="[0-9]{4}" maxLength={4} value={form.last4} onChange={(e) => setForm({ ...form, last4: e.target.value })} />}</Field>
      <button disabled={busy}>Add account</button></form>
  </>
}

function Categories({ lists, onDone }: { lists: Lists; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', kind: 'spending' as 'spending' | 'income' })
  const { busy, error, run } = useAction()
  const names = (kind: string) => lists.categories.filter((c) => c.kind === kind && !c.to_sort).map((c) => c.name).join(', ') || 'none yet'
  return <div className="card form"><p>Both of you share one list of category names. Neither sees what the other puts in them.</p>
    <p><b>Spending:</b> {names('spending')}</p><p><b>Money in:</b> {names('income')}</p>
    <form onSubmit={submit(() => run(async () => { await call('categories', form); setForm({ ...form, name: '' }); onDone() }))}>
      <Field label="New category">{(id) => <input id={id} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Choice legend="Used for" value={form.kind} options={[['spending', 'Spending'], ['income', 'Money in']]} onChange={(kind) => setForm({ ...form, kind })} />
      <Problem>{error}</Problem><button disabled={busy}>Add category</button></form></div>
}

function People({ hello, onDone }: { hello: Hello; onDone: () => void }) {
  const [link, setLink] = useState<{ name: string; url: string }>()
  const [copied, setCopied] = useState(false)
  const { busy, error, run } = useAction()
  const invite = (id: string, name: string) => run(async () => { setCopied(false); setLink({ name, url: location.origin + (await call<{ path: string }>(`people/${id}/invite`, {})).path }) })
  const leave = (everywhere: boolean) => run(async () => { await call('sign-out?everywhere=' + everywhere, {}); onDone() })
  return <div className="card form"><Problem>{error}</Problem>
    <ul className="plainlist">{hello.people.map((p) => <li key={p.id}><span><b className={'person ' + p.color}>{p.name}</b><small>{p.id === hello.me?.id ? 'You' : p.ready ? 'Has a password' : 'Has not joined yet'}</small></span>
      {(p.id === hello.me?.id || !p.ready) && <button disabled={busy} onClick={() => invite(p.id, p.name)}>{p.id === hello.me?.id ? 'Change my password' : 'Make an invite link'}</button>}</li>)}</ul>
    {link && <p className="invite">This link lets {link.name} choose a password. It works once, for seven days, on this Mac.<br /><code>{link.url}</code>
      <button onClick={async () => { await navigator.clipboard.writeText(link.url); setCopied(true) }}>{copied ? 'Copied' : 'Copy link'}</button></p>}
    <div className="actions"><button disabled={busy} onClick={() => leave(false)}>Sign out</button><button disabled={busy} onClick={() => leave(true)}>Sign out everywhere</button></div>
  </div>
}

export function SettingsPage({ hello, lists, reloadLists, reloadHello }: { hello: Hello; lists: Lists; reloadLists: () => void; reloadHello: () => void }) {
  const load = useLoad<Settings>('settings', 15)
  const done = () => { void load.reload(); reloadLists() }
  return <><h1>Settings</h1><Loaded load={load}>{(data) => <>
    <h2>Mailboxes</h2>{data.mailboxes.length > 0 && <ul className="asks">{data.mailboxes.map((b) => <MailboxCard key={b.id} box={b} onDone={done} />)}</ul>}
    <AddMailbox onDone={done} />
    <h2>Accounts and cards</h2><Accounts lists={lists} onDone={done} />
    <h2>Senders</h2><Senders data={data} onDone={done} />
    <h2>Categories</h2><Categories lists={lists} onDone={done} />
    <h2>People</h2><People hello={hello} onDone={reloadHello} />
  </>}</Loaded></>
}
