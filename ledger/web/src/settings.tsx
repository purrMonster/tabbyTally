import type { Icon } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import { boxState, call, day, reading, type Account, type Category, type Group, type Groups, type Hello, type Lists, type MailCheck, type Mailbox, type Settings } from './api'
import { Assistants } from './assistants'
import { PingSettings } from './bills'
import { Bank, Bell, CaretLeft, CaretRight, CategoryIcon, ClockCounterClockwise, CreditCard, EnvelopeSimple, FileText, Gauge, Robot, SyncBadge, Tag, UsersThree } from './icons'
import { BackupSettings, LimitSettings } from './limits'
import { UnlistedSenders } from './pages'
import { PeopleAndGroups } from './people'
import { Statements } from './statements'
import { Choice, Field, Heading, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

const HOSTS: [string, string][] = [['imap.purelymail.com', 'Purelymail'], ['imap.gmail.com', 'Gmail'], ['', 'Another provider']]
const KINDS: [string, string][] = [['bank', 'Bank account'], ['card', 'Credit card'], ['loan', 'Loan'], ['wallet', 'Wallet'], ['cash', 'Cash']]
const BANKS = ['HDFC Bank', 'ICICI Bank', 'Axis Bank', 'State Bank of India', 'SBI Card', 'Federal Bank', 'IndusInd Bank', 'YES Bank']

function AddMailbox({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ username: '', password: '', host: HOSTS[0]![0], other: '', folder: 'INBOX', since: new Date().toLocaleDateString('en-CA').slice(0, 7) + '-01' })
  const [found, setFound] = useState<MailCheck>()
  // What was checked is what gets saved, so any change asks for a new check.
  const set = (part: Partial<typeof form>) => { setForm({ ...form, ...part }); setFound(undefined) }
  const { busy, error, run } = useAction()
  const box = { username: form.username, password: form.password, host: form.host || form.other, folder: form.folder, since: form.since }
  return <form autoComplete="off" onSubmit={submit(async () => {
    if (!found) await run(async () => setFound(await call<MailCheck>('mailboxes/check', box)))
    else if (await run(async () => call('mailboxes', box))) {
      set({ username: '', password: '' })
      onDone()
    }
  })}>
    <Field label="Provider">{(id) => <select id={id} value={form.host} onChange={(e) => set({ host: e.target.value })}>{HOSTS.map(([host, name]) => <option key={name} value={host}>{name}</option>)}</select>}</Field>
    {!form.host && <Field label="Incoming mail server" hint="The app cannot check who really sent an email here, so it asks you before entering each payment.">{(id, hint) =>
      <input id={id} aria-describedby={hint} required placeholder="imap.example.com" value={form.other} onChange={(e) => set({ other: e.target.value })} />}</Field>}
    <Field label="Email address">{(id) => <input id={id} type="email" required autoComplete="off" value={form.username} onChange={(e) => set({ username: e.target.value })} />}</Field>
    <Field label={form.host === 'imap.gmail.com' ? 'App password' : 'Mailbox password'} hint={form.host === 'imap.gmail.com'
      ? 'Google needs an app password here, not your normal one. Make it at myaccount.google.com/apppasswords.' : 'Kept encrypted. This page can never show it again.'}>{(id, hint) =>
      <input id={id} aria-describedby={hint} type="password" required autoComplete="new-password" value={form.password} onChange={(e) => set({ password: e.target.value })} />}</Field>
    <Field label="Read mail from" hint="Earlier emails are left alone.">{(id, hint) => <input id={id} aria-describedby={hint} type="date" required value={form.since} onChange={(e) => set({ since: e.target.value })} />}</Field>
    <Problem>{error}</Problem>
    {found && <div role="status"><p><b>The connection works.</b> Nothing is saved yet.</p>
      <Counts rows={[['Signed in to', found.host], [`Emails in ${found.folder}`, found.total], [`Emails since ${day(found.since)}`, found.found]]} />
      <p className="quiet">After you save, the app looks at who sent each of those {found.found} and opens only the ones from senders on your list.</p></div>}
    <button className="main" disabled={busy}>{found ? busy ? 'Saving…' : 'Save and start reading' : busy ? 'Checking the connection…' : 'Check connection'}</button>
  </form>
}

const plural = (n: number, word: string) => `${n.toLocaleString('en-IN')} ${word}${n === 1 ? '' : 's'}`

function Counts({ rows, tiles }: { rows: [string, string | number][]; tiles?: boolean }) {
  return <dl className={tiles ? 'counts tiles' : 'counts'}>{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{typeof value === 'number' ? value.toLocaleString('en-IN') : value}</dd></div>)}</dl>
}

function MailboxCard({ box, onDone }: { box: Mailbox; onDone: () => void }) {
  const [asking, setAsking] = useState<'password' | 'disconnect' | 'purge'>()
  const [size, setSize] = useState<{ emails: number; payments: number; bills: number }>()
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction()
  const act = (path: string, body = {}) => run(async () => { await call(`mailboxes/${box.id}/${path}`, body); setAsking(undefined); setPassword(''); onDone() })
  const askPurge = () => run(async () => { setSize(await call(`mailboxes/${box.id}/purge`)); setAsking('purge') })
  const state = boxState(box)
  return <li className="card pad">
    <h3 className="mailbox">{box.username}<SyncBadge sync={state.sync} /></h3><p className={state.sync === 'failed' ? 'problem' : 'quiet'}>{state.text}</p>
    <p><small>{box.host}, reading from {day(box.start_date)}.</small></p>
    {box.checked !== null && <Counts tiles rows={[['Emails found', box.checked + (box.waiting ?? 0)], ['Checked', box.checked], ['From your senders, kept', box.stored],
      ['Processed', box.filed], ['Payments', box.payments], ['Waiting for your answer', box.asking]]} />}
    {box.checked !== null && box.checked > 0 && !box.waiting && !box.stored && <p>None of these emails came from a sender on your list. <a href="#/settings/senders">See the senders</a></p>}
    <Problem>{error}</Problem>
    {asking === 'password' ? <form onSubmit={submit(() => act('password', { password }))}>
      <Field label="New mailbox password">{(id) => <input id={id} type="password" autoComplete="new-password" autoFocus required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      <div className="actions"><button className="main" disabled={busy}>{busy ? 'Checking the connection…' : 'Check and save'}</button><button type="button" onClick={() => setAsking(undefined)}>Cancel</button></div></form>
      : asking === 'disconnect' ? <><p>The app forgets this mailbox’s password and stops reading it. Emails and entries it already has are kept.</p>
        <div className="actions"><button className="danger" disabled={busy} onClick={() => act('disconnect')}>Disconnect</button><button onClick={() => setAsking(undefined)}>Cancel</button></div></>
      : asking === 'purge' && size ? <><p><b>This removes from the app:</b> the mailbox and its password, the {plural(size.emails, 'email')} it read from it, and {plural(size.payments, 'payment')} that came only from those emails, with your changes to them{size.bills > 0 && ` and the ${plural(size.bills, 'bill')} you added`}. It cannot be undone.</p>
        <p>The emails in your real mailbox are not touched. The app’s history still lists that the payments were added, and older backups still hold them.</p>
        <div className="actions"><button className="danger" disabled={busy} onClick={() => act('purge')}>Delete and purge</button><button onClick={() => setAsking(undefined)}>Cancel</button></div></>
        : <div className="actions"><button onClick={() => setAsking('password')}>{box.login_saved_at ? 'Change password' : 'Connect again'}</button>
          {box.login_saved_at && <><button disabled={busy} onClick={() => act(box.enabled ? 'pause' : 'resume')}>{box.enabled ? 'Pause' : 'Resume'}</button>
            <button onClick={() => setAsking('disconnect')}>Disconnect</button></>}
          <button className="danger apart" disabled={busy} onClick={askPurge}>Delete and purge</button></div>}
  </li>
}

function Senders({ data, onDone }: { data: Settings; onDone: () => void }) {
  const [form, setForm] = useState({ pattern: '', name: '' })
  const [adding, setAdding] = useState(false)
  const [search, setSearch] = useState('')
  const { busy, error, run } = useAction()
  // One company can write from several addresses. Its name is said once.
  const found = data.senders.filter((s) => `${s.name} ${s.pattern}`.toLowerCase().includes(search.trim().toLowerCase()))
  const companies = [...Map.groupBy(found, (s) => s.name)]
  const send = (pattern: string, name: string, allowed: boolean) => run(async () => { await call('senders', { pattern, name, allowed }); setForm({ pattern: '', name: '' }); setAdding(false); onDone() })
  return <>
    <Heading title="Senders" action="Add a sender" onAction={() => setAdding(true)}>The app looks at who sent each email and opens it only if the sender is switched on here. A domain covers every address under it.</Heading>
    {data.unlisted.length > 0 && <div className="ask"><h3>Not on the list</h3><p>These look like banks, cards or shops. Allowing one also fetches its earlier emails.</p><UnlistedSenders senders={data.unlisted} onDone={onDone} /></div>}
    {!adding && <Problem>{error}</Problem>}
    {data.senders.length > 10 && <Field label="Find a sender">{(id) => <input id={id} type="search" placeholder="Name or address" value={search} onChange={(e) => setSearch(e.target.value)} />}</Field>}
    {companies.length ? <ul className="card senders">{companies.map(([name, rows]) => <li key={name}><b>{name}</b><div>{rows.map((s) => <label className="switch" key={s.pattern}><span>{s.pattern}{!s.allowed && <small className="mark"> Never opened</small>}</span>
      <input type="checkbox" role="switch" aria-label={`Open emails from ${s.name}, ${s.pattern}`} checked={s.allowed} disabled={busy} onChange={() => send(s.pattern, s.name, !s.allowed)} /></label>)}</div></li>)}</ul>
      : <p className="quiet" role="status">No sender matches “{search}”.</p>}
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
  const [name, setName] = useState(a.name)
  const [size, setSize] = useState<{ payments: number; bills: number; plans: number }>()
  const act = (path: string, body: unknown) => run(async () => { await call(path, body); onDone(); onClose() })
  return <Sheet title={a.name} onClose={onClose}>
    <p className="quiet">{a.bank}, {kindName(a.kind).toLowerCase()}{a.numbers.length > 0 && `, ending ${a.numbers.join(', ')}`}{a.closed && ', closed'}</p>
    {a.found && <p>The app added this because a bank email named it. If it is a new number for a card you already have here, delete this one and add its number to that card.</p>}
    <form onSubmit={submit(() => act(`accounts/${a.id}/name`, { name }))}>
      <Field label="Name">{(id) => <input id={id} required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <button disabled={busy || name.trim() === a.name}>Rename</button></form>
    <h3>Add a number</h3><p className="quiet">Use this when a card is replaced, so emails about either number land here.</p>
    <form onSubmit={submit(() => act(`accounts/${a.id}/numbers`, { last4, product }))}>
      <Field label="Last four digits">{(id) => <input id={id} inputMode="numeric" pattern="[0-9]{4}" maxLength={4} required value={last4} onChange={(e) => setLast4(e.target.value)} />}</Field>
      <Choice legend="This number is on" value={product} options={[['account', 'The account'], ['card', 'A card'], ['loan', 'A loan']]} onChange={setProduct} />
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add number</button></form>
    <h3>{a.closed ? 'Closed' : 'No longer in use?'}</h3><p className="quiet">{a.closed ? 'It is hidden when you add entries.' : 'Its past entries stay. You can reopen it at any time.'}</p>
    <button disabled={busy} onClick={() => act(`accounts/${a.id}/closed`, { closed: !a.closed })}>{a.closed ? 'Reopen' : 'Mark closed'}</button>
    <h3>Delete it</h3>{size ? <><p>This deletes the account{size.plans > 0 && `, its ${plural(size.plans, 'planned date')}`} and the {plural(size.payments, 'payment')} in it{size.bills > 0 && `, with the ${plural(size.bills, 'bill')} you added to them`}. New emails about it are ignored. If you add its number again, payments from its emails come back, without your changes.</p>
      <div className="actions"><button className="danger" disabled={busy} onClick={() => act(`accounts/${a.id}/delete`, {})}>Delete account</button><button onClick={() => setSize(undefined)}>Cancel</button></div></>
      : <button className="danger" disabled={busy} onClick={() => run(async () => setSize(await call(`accounts/${a.id}/delete`)))}>Delete account</button>}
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
    <Heading title="Accounts and cards" action="Add an account" onAction={() => setAdding(true)}>The app adds an account when a bank email names one it does not know. The last four digits tell it which account an email is about.</Heading>
    {!lists.accounts.length && <p>No accounts yet.</p>}
    {groups.filter(([, rows]) => rows.length).map(([name, rows]) => <section key={name}><h3 className="group">{name}</h3>
      <ul className="card links">{rows.map((a) => <li key={a.id}><button className="link" onClick={() => setOpen(a)}>
        <span className="badge" aria-hidden="true">{a.kind === 'card' ? <CreditCard size={20} /> : <Bank size={20} />}</span>
        <span><b>{a.name}</b><small>{a.bank}{a.found && ', added from an email'}</small></span><span className="digits">{a.numbers.join(', ')}</span><CaretRight size={16} aria-hidden="true" /></button></li>)}</ul></section>)}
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
  const load = useLoad<Groups>('groups')
  return <Loaded load={load}>{({ groups }) => <CategoryLists lists={lists} groups={groups} onDone={onDone} />}</Loaded>
}

function CategoryLists({ lists, groups, onDone }: { lists: Lists; groups: Group[]; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', kind: 'spending' as 'spending' | 'income', group_id: groups[0]?.id ?? '' })
  const [adding, setAdding] = useState(false)
  const { busy, error, run } = useAction()
  const kinds: [string, string][] = [['spending', 'Spending'], ['income', 'Money in'], ['move', 'Moves, not spending']]
  const lots: [string, string, (c: Category) => boolean][] = [...groups.map((g): [string, string, (c: Category) => boolean] => [g.name, `Shared by ${g.people.filter((p) => p.joined).map((p) => p.name).join(', ')}`, (c) => c.group_id === g.id]),
    ['Only you', 'Nobody else sees these names', (c) => c.mine], ['Built in', 'The app needs these', (c) => !c.mine && !c.group_id && !c.to_sort]]
  return <>
    <Heading title="Categories" action="Add a category" onAction={() => setAdding(true)}>A category belongs to a group or only to you. People in a group share its names, never what they put in them.</Heading>
    <p><a href="#/starting">Propose categories from my payments</a></p>
    <p><a href="#/starting/list">Bring in a list I already keep</a></p>
    {lots.map(([title, about, belongs], n) => { const rows = lists.categories.filter(belongs)
      return rows.length > 0 && <section className="lot" key={groups[n]?.id ?? title}><h3>{title}</h3><p className="quiet">{about}.</p>
        {kinds.map(([kind, label]) => { const some = rows.filter((c) => c.kind === kind)
          return some.length > 0 && <div key={kind}><h4>{label}</h4><ul className="chips">{some.map((c) => <li key={c.id}><CategoryIcon name={c.name} />{c.name}</li>)}</ul></div> })}</section> })}
    {adding && <Sheet title="Add a category" onClose={() => setAdding(false)}><form onSubmit={submit(() => run(async () => { await call('categories', { ...form, group_id: form.group_id || null }); setForm({ ...form, name: '' }); setAdding(false); onDone() }))}>
      <Field label="Name">{(id) => <input id={id} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
      <Choice legend="Used for" value={form.kind} options={[['spending', 'Spending'], ['income', 'Money in']]} onChange={(kind) => setForm({ ...form, kind })} />
      {groups.length > 0 && <Field label="Who can use it">{(id) => <select id={id} value={form.group_id} onChange={(e) => setForm({ ...form, group_id: e.target.value })}>{groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}<option value="">Only me</option></select>}</Field>}
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add category</button></form></Sheet>}
  </>
}

function Mailboxes({ data, onDone }: { data: Settings; onDone: () => void }) {
  const [adding, setAdding] = useState(false)
  const first = !data.mailboxes.length
  return <><Heading title="Mailboxes" action={first ? undefined : 'Connect another'} onAction={() => setAdding(true)}>{first ? 'Connect the mailbox that receives your bank alerts. You can add more later.' : undefined}</Heading>
    {first ? <div className="card pad"><AddMailbox onDone={onDone} /></div> : <ul className="asks">{data.mailboxes.map((b) => <MailboxCard key={b.id} box={b} onDone={onDone} />)}</ul>}
    {adding && <Sheet title="Connect a mailbox" onClose={() => setAdding(false)}><AddMailbox onDone={() => { setAdding(false); onDone() }} /></Sheet>}</>
}

const GROUPS: [string, [string, string, Icon][]][] = [
  ['Mail', [['mailboxes', 'Mailboxes', EnvelopeSimple], ['senders', 'Senders', Bank]]],
  ['Money', [['accounts', 'Accounts and cards', CreditCard], ['statements', 'Statements', FileText], ['categories', 'Categories', Tag], ['limits', 'Limits', Gauge], ['reminders', 'Reminders', Bell]]],
  ['Access and safety', [['people', 'People and groups', UsersThree], ['assistants', 'Assistants', Robot], ['backups', 'Backups', ClockCounterClockwise]]]]
const SECTIONS = GROUPS.flatMap(([, sections]) => sections)

/** Wide screens show the list beside the chosen section. A phone shows the list first, then one section at a time. */
export function SettingsPage({ section, hello, lists, reloadLists, reloadHello }: { section?: string; hello: Hello; lists: Lists; reloadLists: () => void; reloadHello: () => void }) {
  const [following, setFollowing] = useState(false)
  const load = useLoad<Settings>('settings', following ? 3 : 15)
  const busy = !!load.data?.mailboxes.some(reading)
  useEffect(() => setFollowing(busy), [busy])
  const done = () => { void load.reload(); reloadLists() }
  const chosen = SECTIONS.some(([key]) => key === section) ? section! : ''
  const show = chosen || 'mailboxes'
  // An email may have added an account since the page was opened.
  useEffect(() => { if (show === 'accounts') reloadLists() }, [show])
  return <div className={chosen ? 'settings inside' : 'settings'}>
    <h1>Settings</h1>
    <a className="back" href="#/settings"><CaretLeft size={18} weight="bold" aria-hidden="true" />Settings</a>
    <nav className="sections" aria-label="Settings sections">{GROUPS.map(([title, sections], n) => <div key={title}><p id={'group' + n}>{title}</p><ul aria-labelledby={'group' + n}>{sections.map(([key, label, Glyph]) => <li key={key}><a href={'#/settings/' + key} aria-current={show === key ? 'page' : undefined}><Glyph size={20} aria-hidden="true" />{label}<CaretRight size={16} aria-hidden="true" /></a></li>)}</ul></div>)}</nav>
    <div className="section"><Loaded load={load}>{(data) =>
      show === 'mailboxes' ? <Mailboxes data={data} onDone={done} /> : show === 'accounts' ? <Accounts lists={lists} onDone={done} /> : show === 'senders' ? <Senders data={data} onDone={done} />
        : show === 'statements' ? <Statements reloadLists={reloadLists} /> : show === 'limits' ? <LimitSettings lists={lists} /> : show === 'reminders' ? <PingSettings /> : show === 'assistants' ? <Assistants /> : show === 'backups' ? <BackupSettings /> : show === 'categories' ? <Categories lists={lists} onDone={done} /> : <PeopleAndGroups hello={hello} onDone={reloadHello} reloadLists={reloadLists} />}</Loaded></div>
  </div>
}
