import { useMemo, useState } from 'react'
import { accountNames, dueWords, ItemRow, shortfall, useItemSheets } from './ahead'
import { boxState, call, date, day, moment, money, REASONS, type Ahead, type Backups, type Balances, type Entry, type Limits, type Lists, type Question, type Today, type Totals, type Unlisted } from './api'
import { EntryList, EntrySheet, PaymentSheet, QuestionCard, ShowEmail } from './entries'
import { CaretLeft, CaretRight, Cat, Plus, SyncBadge } from './icons'
import { LimitCards } from './limits'
import { MonthPanel, WhereItWent } from './month'
import { InvitationCard } from './people'
import { standing } from './shared'
import { Field, Loaded, Problem, Sheet, useAction, useLoad } from './ui'

export function UnlistedSenders({ senders, onDone }: { senders: Unlisted[]; onDone: () => void }) {
  const { busy, error, run } = useAction()
  const decide = (s: Unlisted, allowed: boolean) => run(async () => { await call('senders', { pattern: s.address, name: (s.display_name || s.address).slice(0, 80), allowed }); onDone() })
  return <><Problem>{error}</Problem><ul className="plainlist">{senders.map((s) => <li key={s.address}>
    <span><b>{s.display_name || s.address}</b><small>{s.address}, {s.messages} {s.messages === 1 ? 'email' : 'emails'} not opened</small></span>
    <span className="actions"><button disabled={busy} onClick={() => decide(s, true)}>Allow</button><button disabled={busy} onClick={() => decide(s, false)}>Never open</button></span>
  </li>)}</ul></>
}

function SetAside({ onClose }: { onClose: () => void }) {
  const load = useLoad<Question[]>('set-aside')
  return <Sheet title="Emails with no entry" onClose={onClose}><p className="quiet">Read, but not recorded as payments. If one is a payment, add it by hand.</p>
    <Loaded load={load}>{(rows) => rows.length ? <ul className="plainlist tall">{rows.map((r) => <li key={r.email_id}>
      <span><b>{r.subject || 'No subject'}</b><small>{REASONS[r.reason] ?? r.reason}. {r.sender}{r.arrived && ', ' + moment(r.arrived)}</small><ShowEmail id={r.email_id} /></span></li>)}</ul> : <p>None yet.</p>}</Loaded>
  </Sheet>
}

export function TodayPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const load = useLoad<Today>('today', 20)
  const ahead = useLoad<Ahead>('ahead?days=30', 60)
  const limits = useLoad<Limits>('limits', 60)
  const backups = useLoad<Backups>('backups', 600)
  const shared = useLoad<Balances>('shared', 60)
  const open = (shared.data?.people ?? []).filter((p) => p.paise !== 0)
  const names = accountNames(lists)
  const { openItem, sheets } = useItemSheets(ahead.data, names, () => void ahead.reload())
  const [entry, setEntry] = useState<string>()
  const [aside, setAside] = useState(false)
  const [all, setAll] = useState(false)
  const done = () => { void load.reload(); void ahead.reload(); void limits.reload(); void shared.reload(); reloadLists() }
  return <Loaded load={load}>{(t) => {
    const month = new Date(t.date + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long' })
    const broken = t.mailboxes.filter((b) => boxState(b).sync === 'failed')
    const questions = all ? t.questions : t.questions.slice(0, 5)
    const due = (ahead.data?.items ?? []).filter((i) => i.state === 'open' && (i.late || i.soon))
    const next = (ahead.data?.items ?? []).filter((i) => i.state === 'open' && !i.late && !i.soon).slice(0, 5)
    const low = (ahead.data?.accounts ?? []).flatMap((a) => { const found = shortfall(a, t.date); return found ? [{ id: a.id, ...found }] : [] })
    const quiet = ahead.data?.quiet ?? []
    const unsaved = backups.data?.late && t.recent.length > 0
    const waiting = broken.length + t.questions.length + t.unlisted.length + t.invitations.length + (t.chain_ok ? 0 : 1) + due.length + low.length + quiet.length + (unsaved ? 1 : 0)
    return <>
      <h1>{day(t.date, true)}</h1>
      {t.mailboxes.length || t.recent.length || t.month.days.length ? <MonthPanel month={t.date.slice(0, 7)} today={t.date} totals={t.month} name={month} />
        : <section className="panel welcome"><div><h2>Connect a mailbox to begin</h2>
          <p>The app reads bank alerts from your mailbox and writes the ledger from them. It opens only mail from the senders on your list.</p>
          <a className="button main" href="#/settings/mailboxes">Connect a mailbox</a></div><Cat size={220} weight="fill" aria-hidden="true" /></section>}
      {limits.data && limits.data.limits.length > 0 && limits.data.started && <LimitCards data={limits.data} />}
      <div className="split"><div>
        {waiting > 0 && <section aria-labelledby="needs"><h2 id="needs">Needs you</h2><ul className="asks">
          {!t.chain_ok && <li className="ask bad"><h3>The history was altered</h3><p>A past record no longer matches its fingerprint. Someone or something changed the database outside this app. Restore the last backup.</p></li>}
          {broken.map((b) => <li className="ask bad" key={b.id}><h3>{b.username}</h3><p>{boxState(b).text}</p><div className="actions"><a className="button" href="#/settings/mailboxes">Open settings</a></div></li>)}
          {low.map((w) => <li className="ask bad" key={w.id}><h3>{w.title}</h3><p>{w.text}</p><div className="actions"><a className="button" href="#/ahead">See the days</a></div></li>)}
          {due.length > 0 && <li className="ask"><h3>Due about now</h3><ul className="due">{due.map((i) => <ItemRow key={i.plan_id + i.due_on} item={i} names={names} onOpen={openItem} onDone={() => void ahead.reload()} />)}</ul></li>}
          {quiet.map((q) => <li className="ask" key={q.account}><h3>{q.account} has gone quiet</h3><p>No payment email for {q.days} days, since {date(q.last)}. Before this it was never more than {q.usual}. If you did use it, the bank may have changed or stopped its emails.</p></li>)}
          {unsaved && <li className="ask bad"><h3>Your records are not backed up</h3><p>There is no good copy from the last two days.</p><div className="actions"><a className="button" href="#/settings/backups">See backups</a></div></li>}
          {t.invitations.map((i) => <InvitationCard key={i.id} invitation={i} onDone={done} />)}
          {questions.map((q) => <QuestionCard key={q.email_id} question={q} lists={lists} onDone={done} />)}
          {t.questions.length > questions.length && <li><button onClick={() => setAll(true)}>Show {t.questions.length - questions.length} more</button></li>}
          {t.unlisted.length > 0 && <li className="ask"><h3>New senders that may be banks or shops</h3><p>Their emails have not been opened. Allow the ones that tell you about payments.</p>
            <UnlistedSenders senders={t.unlisted.slice(0, 5)} onDone={done} />{t.unlisted.length > 5 && <a href="#/settings/senders">See all {t.unlisted.length} in Settings</a>}</li>}
        </ul></section>}
        <section><h2>Last seven days</h2>
          {t.recent.length ? <EntryList entries={t.recent} onOpen={setEntry} /> : <p className="quiet">{t.mailboxes.length ? 'No payments in the last seven days.' : 'Payments appear here once a mailbox is connected.'}</p>}</section>
      </div><aside>
        {ahead.data && <section><div className="head"><h2>Coming up</h2><a href="#/ahead">See ahead</a></div>{next.length ? <ul className="plainlist">{next.map((i) => <li key={i.plan_id + i.due_on}><span><b>{i.name}</b><small>{dueWords(i, t.date).replace(/^on /, '').replace(/^t/, 'T')}</small></span>{i.paise !== null && <span className={i.kind === 'in' ? 'amount in' : 'amount'}>{i.kind === 'in' && '+'}{money(i.paise).replace('.00', '')}</span>}</li>)}</ul>
          : <p className="quiet">{ahead.data.plans.length ? 'Nothing else in the next 30 days.' : 'Add your pay, bills and card dates to see tight days before they come.'}</p>}</section>}
        {open.length > 0 && <section><div className="head"><h2>Shared costs</h2><a href="#/shared">See all</a></div><ul className="plainlist">{open.slice(0, 5).map((p) => <li key={p.id}><span><b>{p.name}</b><small>{standing(p.paise)}</small></span><span className={p.paise > 0 ? 'amount in' : 'amount'}>{money(p.paise)}</span></li>)}</ul></section>}
        {t.month.categories.length > 0 && <WhereItWent categories={t.month.categories} />}
        {t.mailboxes.length > 0 ? <section><h2>Mail</h2>
          <ul className="plainlist">{t.mailboxes.map((b) => <li key={b.id}><span><b>{b.username}</b><SyncBadge sync={boxState(b).sync} /><small>{boxState(b).text}. {b.stored} {b.stored === 1 ? 'email' : 'emails'} kept.</small></span></li>)}</ul>
          {t.set_aside.length > 0 && <p className="quiet">Read this week without an entry: {t.set_aside.map((s) => `${(REASONS[s.reason] ?? s.reason).toLowerCase()} (${s.count})`).join(', ')}. <button className="plain" onClick={() => setAside(true)}>See them</button></p>}
        </section> : <section><h2>Ready and waiting</h2><p className="quiet">Accounts and cards: {lists.accounts.length}. Payee names: {lists.payees.length}. Categories: {lists.categories.filter((c) => !c.to_sort).length}.</p>
          <p><a href="#/settings/accounts">See your accounts</a></p></section>}
      </aside></div>
      {sheets}
      {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
      {aside && <SetAside onClose={() => setAside(false)} />}
    </>
  }}</Loaded>
}

export const shift = (month: string, by: number) => { const [y, m] = month.split('-').map(Number) as [number, number]; const d = new Date(Date.UTC(y, m - 1 + by, 1)); return d.toISOString().slice(0, 7) }
const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
export const current = () => today().slice(0, 7)

export function LedgerPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const [month, setMonth] = useState(current)
  const [search, setSearch] = useState('')
  const [account, setAccount] = useState('')
  const [category, setCategory] = useState('')
  const [entry, setEntry] = useState<string>()
  const [adding, setAdding] = useState(false)
  const load = useLoad<{ entries: Entry[]; totals: Totals }>('entries?month=' + month, 30)
  const name = new Date(month + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const done = () => { void load.reload(); reloadLists() }
  const shown = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean)
    return (load.data?.entries ?? []).filter((e) => (!account || e.account === account) && (!category || (category === 'sort' ? e.to_sort : e.category_id === category))
      && words.every((w) => `${e.payee} ${e.payee_text} ${e.note} ${e.category} ${e.account} ${e.reference ?? ''} ${e.paise === null ? '' : `${Math.abs(e.paise) / 100} ${money(e.paise)}`}`.toLowerCase().includes(w)))
  }, [load.data, search, account, category])
  const filtered = search || account || category
  const sum = shown.reduce((total, e) => total + (e.state === 'removed' ? 0 : e.paise ?? 0), 0)
  return <>
    <div className="head"><h1><span className="sr">Ledger, </span><span aria-live="polite">{name}</span></h1>
      <div className="actions"><button className="round" aria-label="Previous month" onClick={() => setMonth(shift(month, -1))}><CaretLeft size={18} weight="bold" aria-hidden="true" /></button>
        <button className="round" aria-label="Next month" disabled={month >= current()} onClick={() => setMonth(shift(month, 1))}><CaretRight size={18} weight="bold" aria-hidden="true" /></button>
        <button className="main" onClick={() => setAdding(true)}><Plus size={18} weight="bold" aria-hidden="true" /> Add an entry</button></div></div>
    <Loaded load={load}>{(data) => <>
      <MonthPanel month={month} today={today()} totals={data.totals} name={name.split(' ')[0]!} />
      <div className="filters">
        <Field label="Search">{(id) => <input id={id} type="search" placeholder="Name, note, amount or reference" value={search} onChange={(e) => setSearch(e.target.value)} />}</Field>
        <Field label="Account">{(id) => <select id={id} value={account} onChange={(e) => setAccount(e.target.value)}><option value="">All accounts</option>{lists.accounts.map((a) => <option key={a.id}>{a.name}</option>)}</select>}</Field>
        <Field label="Category">{(id) => <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option><option value="sort">Everything to sort</option>
          {lists.categories.filter((c) => !c.to_sort).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
      </div>
      {filtered && <p role="status">{shown.length} of {data.entries.length} entries, {sum < 0 ? `${money(sum)} out` : `${money(sum)} in`} overall. <button className="plain" onClick={() => { setSearch(''); setAccount(''); setCategory('') }}>Clear filters</button></p>}
      {shown.length ? <EntryList entries={shown} onOpen={setEntry} /> : <p className="quiet">{filtered ? 'Nothing matches these filters.' : `No entries in ${name}.`}</p>}
    </>}</Loaded>
    {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
    {adding && <PaymentSheet lists={lists} onClose={() => setAdding(false)} onDone={done} />}
  </>
}
