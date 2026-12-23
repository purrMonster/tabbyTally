import type { Icon } from '@phosphor-icons/react'
import { useState, type ReactNode } from 'react'
import { boxState, call, day, type Account, type Hello, type Lists, type Mailbox, type Settings } from './api'
import { Bank, CaretLeft, CaretRight, CategoryIcon, ClockCounterClockwise, CreditCard, EnvelopeSimple, Gauge, Plus, Tag, UsersThree } from './icons'
import { BackupSettings, LimitSettings } from './limits'
import { UnlistedSenders } from './pages'
import { Choice, Face, Field, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

const HOSTS: [string, string][] = [['imap.purelymail.com', 'Purelymail'], ['imap.gmail.com', 'Gmail'], ['', 'Another provider']]
const KINDS: [string, string][] = [['bank', 'Bank account'], ['card', 'Credit card'], ['loan', 'Loan'], ['wallet', 'Wallet'], ['cash', 'Cash']]
const BANKS = ['HDFC Bank', 'ICICI Bank', 'Axis Bank', 'State Bank of India', 'SBI Card', 'Federal Bank', 'IndusInd Bank', 'YES Bank']

function AddMailbox({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ username: '', password: '', host: HOSTS[0]![0], other: '', folder: 'INBOX', since: new Date().toLocaleDateString('en-CA').slice(0, 7) + '-01' })
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part })
  const { busy, error, run } = useAction()
  return <form autoComplete="off" onSubmit={submit(async () => {
    if (await run(async () => call('mailboxes', { username: form.username, password: form.password, host: form.host || form.other, folder: form.folder, since: form.since }))) {
      set({ username: '', password: '' })
      onDone()
    }
  })}>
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
  return <li className="card pad">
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
  const [adding, setAdding] = useState(false)
  const { busy, error, run } = useAction()
  const send = (pattern: string, name: string, allowed: boolean) => run(async () => { await call('senders', { pattern, name, allowed }); setForm({ pattern: '', name: '' }); setAdding(false); onDone() })
  return <>
    <Heading title="Senders" action="Add a sender" onAction={() => setAdding(true)}>The app looks at who sent each email and opens it only if the sender is switched on here. A domain covers every address under it.</Heading>
    {data.unlisted.length > 0 && <div className="ask"><h3>Not on the list</h3><p>These look like banks, cards or shops. Allowing one also fetches its earlier emails.</p><UnlistedSenders senders={data.unlisted} onDone={onDone} /></div>}
    {!adding && <Problem>{error}</Problem>}
    <ul className="plainlist card">{data.senders.map((s) => <li key={s.pattern}><label className="switch"><span><b>{s.name}</b><small>{s.pattern}{!s.allowed && ', never opened'}</small></span>
      <input type="checkbox" role="switch" aria-label={`Open emails from ${s.name}, ${s.pattern}`} checked={s.allowed} disabled={busy} onChange={() => send(s.pattern, s.name, !s.allowed)} /></label></li>)}</ul>
    {adding && <Sheet title="Add a sender" onClose={() => setAdding(false)}><form onSubmit={submit(() => send(form.pattern, form.name, true))}>
      <Field label="Address or domain" hint="For example orders@shop.com, or shop.com for everyone there.">{(id, hint) => <input id={id} aria-describedby={hint} required autoCapitalize="none" value={form.pattern} onChange={(e) => setForm({ ...form, pattern: e.target.value })} />}</Field>
      <Field label="Name">{(id) => <input id={id} required maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add sender</button></form></Sheet>}
  </>
}

const kindName = (kind: string) => KINDS.find(([k]) => k === kind)?.[1] ?? kind

function AccountSheet({ account: a, onClose, onDone }: { account: Account; onClose: () => void; onDone: () => void }) {
  const [last4, setLast4] = useState('')
  const [product, setProduct] = useState<'account' | 'card' | 'loan'>(a.kind === 'card' ? 'card' : a.kind === 'loan' ? 'loan' : 'account')
  const { busy, error, run } = useAction()
  const act = (path: string, body: unknown) => run(async () => { await call(path, body); onDone(); onClose() })
  return <Sheet title={a.name} onClose={onClose}>
    <p className="quiet">{a.bank}, {kindName(a.kind).toLowerCase()}{a.numbers.length > 0 && `, ending ${a.numbers.join(', ')}`}{a.closed && ', closed'}</p>
    <h3>Add a number</h3><p className="quiet">Use this when a card is replaced, so emails about either number land here.</p>
    <form onSubmit={submit(() => act(`accounts/${a.id}/numbers`, { last4, product }))}>
      <Field label="Last four digits">{(id) => <input id={id} inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required value={last4} onChange={(e) => setLast4(e.target.value)} />}</Field>
      <Choice legend="This number is on" value={product} options={[['account', 'The account'], ['card', 'A card'], ['loan', 'A loan']]} onChange={setProduct} />
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add number</button></form>
    <h3>{a.closed ? 'Closed' : 'No longer in use?'}</h3><p className="quiet">{a.closed ? 'It is hidden when you add entries.' : 'Its past entries stay. You can reopen it at any time.'}</p>
    <button disabled={busy} onClick={() => act(`accounts/${a.id}/closed`, { closed: !a.closed })}>{a.closed ? 'Reopen' : 'Mark closed'}</button>
  </Sheet>
}

function Accounts({ lists, onDone }: { lists: Lists; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', bank: '', kind: 'bank', last4: '' })
  const [adding, setAdding] = useState(false)
  const [open, setOpen] = useState<Account>()
  const { busy, error, run } = useAction()
  const groups: [string, Account[]][] = [['Bank accounts and wallets', lists.accounts.filter((a) => !a.closed && !['card', 'loan'].includes(a.kind))], ['Cards', lists.accounts.filter((a) => !a.closed && a.kind === 'card')],
    ['Loans', lists.accounts.filter((a) => !a.closed && a.kind === 'loan')], ['Closed', lists.accounts.filter((a) => a.closed)]]
  return <>
    <Heading title="Accounts and cards" action="Add an account" onAction={() => setAdding(true)}>The last four digits tell the app which account an email is about.</Heading>
    {!lists.accounts.length && <p>No accounts yet.</p>}
    {groups.filter(([, rows]) => rows.length).map(([name, rows]) => <section key={name}><h3 className="group">{name}</h3>
      <ul className="card links">{rows.map((a) => <li key={a.id}><button className="link" onClick={() => setOpen(a)}>
        <span className="badge" aria-hidden="true">{a.kind === 'card' ? <CreditCard size={20} /> : <Bank size={20} />}</span>
        <span><b>{a.name}</b><small>{a.bank}</small></span><span className="digits">{a.numbers.join(', ')}</span><CaretRight size={16} aria-hidden="true" /></button></li>)}</ul></section>)}
    {open && <AccountSheet account={open} onClose={() => setOpen(undefined)} onDone={onDone} />}
    {adding && <Sheet title="Add an account" onClose={() => setAdding(false)}><form onSubmit={submit(() => run(async () => { await call('accounts', { ...form, last4: form.last4 || null }); setForm({ name: '', bank: '', kind: 'bank', last4: '' }); setAdding(false); onDone() }))}>
      <Field label="Name">{(id) => <input id={id} required maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Field label="Kind">{(id) => <select id={id} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{KINDS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>}</Field>
      <Field label="Bank" hint="Pick from the list where you can, so emails match.">{(id, hint) => <><input id={id} aria-describedby={hint} list="banks" required maxLength={80} value={form.bank} onChange={(e) => setForm({ ...form, bank: e.target.value })} />
        <datalist id="banks">{BANKS.map((b) => <option key={b} value={b} />)}</datalist></>}</Field>
      <Field label="Last four digits">{(id) => <input id={id} inputMode="numeric" pattern="[0-9]{4}" maxLength={4} value={form.last4} onChange={(e) => setForm({ ...form, last4: e.target.value })} />}</Field>
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add account</button></form></Sheet>}
  </>
}

function Categories({ lists, onDone }: { lists: Lists; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', kind: 'spending' as 'spending' | 'income' })
  const [adding, setAdding] = useState(false)
  const { busy, error, run } = useAction()
  const groups: [string, string][] = [['spending', 'Spending'], ['income', 'Money in'], ['move', 'Moves, not spending']]
  return <>
    <Heading title="Categories" action="Add a category" onAction={() => setAdding(true)}>Both of you share one list of names. Neither sees what the other puts in them.</Heading>
    {groups.map(([kind, label]) => { const rows = lists.categories.filter((c) => c.kind === kind && !c.to_sort)
      return rows.length > 0 && <section key={kind}><h3 className="group">{label}</h3><ul className="chips">{rows.map((c) => <li key={c.id}><CategoryIcon name={c.name} />{c.name}</li>)}</ul></section> })}
    {adding && <Sheet title="Add a category" onClose={() => setAdding(false)}><form onSubmit={submit(() => run(async () => { await call('categories', form); setForm({ ...form, name: '' }); setAdding(false); onDone() }))}>
      <Field label="Name">{(id) => <input id={id} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Choice legend="Used for" value={form.kind} options={[['spending', 'Spending'], ['income', 'Money in']]} onChange={(kind) => setForm({ ...form, kind })} />
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add category</button></form></Sheet>}
  </>
}

function People({ hello, onDone }: { hello: Hello; onDone: () => void }) {
  const [link, setLink] = useState<{ name: string; url: string }>()
  const [copied, setCopied] = useState(false)
  const { busy, error, run } = useAction()
  const invite = (id: string, name: string) => run(async () => { setCopied(false); setLink({ name, url: location.origin + (await call<{ path: string }>(`people/${id}/invite`, {})).path }) })
  const leave = (everywhere: boolean) => run(async () => { await call('sign-out?everywhere=' + everywhere, {}); onDone() })
  return <><Heading title="People">Each of you sees only your own accounts, payments and emails.</Heading><Problem>{error}</Problem>
    <ul className="plainlist card">{hello.people.map((p) => <li key={p.id}><Face person={p} /><span><b>{p.name}</b><small>{p.id === hello.me?.id ? 'You' : p.ready ? 'Has a password' : 'Has not joined yet'}</small></span>
      {(p.id === hello.me?.id || !p.ready) && <button disabled={busy} onClick={() => invite(p.id, p.name)}>{p.id === hello.me?.id ? 'Change my password' : 'Make an invite link'}</button>}</li>)}</ul>
    {link && <p className="invite">This link lets {link.name} choose a password. It works once, for seven days, on this Mac.<br /><code>{link.url}</code>
      <button onClick={async () => { await navigator.clipboard.writeText(link.url); setCopied(true) }}>{copied ? 'Copied' : 'Copy link'}</button></p>}
    <div className="actions"><button disabled={busy} onClick={() => leave(false)}>Sign out</button><button disabled={busy} onClick={() => leave(true)}>Sign out everywhere</button></div>
  </>
}

function Heading({ title, action, onAction, children }: { title: string; action?: string; onAction?: () => void; children?: ReactNode }) {
  return <><div className="head"><h2>{title}</h2>{action && <button onClick={onAction}><Plus size={18} weight="bold" aria-hidden="true" /> {action}</button>}</div>{children && <p className="quiet">{children}</p>}</>
}

function Mailboxes({ data, onDone }: { data: Settings; onDone: () => void }) {
  const [adding, setAdding] = useState(false)
  const first = !data.mailboxes.length
  return <><Heading title="Mailboxes" action={first ? undefined : 'Connect another'} onAction={() => setAdding(true)}>{first ? 'Connect the mailbox that receives your bank alerts. You can add more later.' : undefined}</Heading>
    {first ? <div className="card pad"><AddMailbox onDone={onDone} /></div> : <ul className="asks">{data.mailboxes.map((b) => <MailboxCard key={b.id} box={b} onDone={onDone} />)}</ul>}
    {adding && <Sheet title="Connect a mailbox" onClose={() => setAdding(false)}><AddMailbox onDone={() => { setAdding(false); onDone() }} /></Sheet>}</>
}

const SECTIONS: [string, string, Icon][] = [['mailboxes', 'Mailboxes', EnvelopeSimple], ['accounts', 'Accounts and cards', CreditCard], ['limits', 'Limits', Gauge], ['senders', 'Senders', Bank], ['categories', 'Categories', Tag], ['people', 'People', UsersThree], ['backups', 'Backups', ClockCounterClockwise]]

/** Wide screens show the list beside the chosen section. A phone shows the list first, then one section at a time. */
export function SettingsPage({ section, hello, lists, reloadLists, reloadHello }: { section?: string; hello: Hello; lists: Lists; reloadLists: () => void; reloadHello: () => void }) {
  const load = useLoad<Settings>('settings', 15)
  const done = () => { void load.reload(); reloadLists() }
  const chosen = SECTIONS.some(([key]) => key === section) ? section! : ''
  const show = chosen || 'mailboxes'
  return <div className={chosen ? 'settings inside' : 'settings'}>
    <h1>Settings</h1>
    <a className="back" href="#/settings"><CaretLeft size={18} weight="bold" aria-hidden="true" />Settings</a>
    <nav className="sections" aria-label="Settings sections"><ul>{SECTIONS.map(([key, label, Glyph]) => <li key={key}><a href={'#/settings/' + key} aria-current={show === key ? 'page' : undefined}><Glyph size={20} aria-hidden="true" />{label}<CaretRight size={16} aria-hidden="true" /></a></li>)}</ul></nav>
    <div className="section"><Loaded load={load}>{(data) =>
      show === 'mailboxes' ? <Mailboxes data={data} onDone={done} /> : show === 'accounts' ? <Accounts lists={lists} onDone={done} /> : show === 'senders' ? <Senders data={data} onDone={done} />
        : show === 'limits' ? <LimitSettings lists={lists} /> : show === 'backups' ? <BackupSettings /> : show === 'categories' ? <Categories lists={lists} onDone={done} /> : <People hello={hello} onDone={reloadHello} />}</Loaded></div>
  </div>
}
