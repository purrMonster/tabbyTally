import { useEffect, useMemo, useRef, useState } from 'react'
import { accountNames, dueWords, ItemRow, shortfall, useItemSheets } from './ahead'
import { boxState, call, date, day, moment, money, REASONS, whole, type Ahead, type Backups, type Balances, type Entry, type Found, type Limits, type Lists, type Mailbox, type Question, type Today, type Totals, type Unlisted } from './api'
import { DoubleCard, EntryList, EntrySheet, PaymentSheet, QuestionCard, ShowEmail } from './entries'
import { Cat, DownloadSimple, Plus, SyncBadge } from './icons'
import { LimitCards } from './limits'
import { MonthPanel, WhereItWent } from './month'
import { InvitationCard } from './people'
import { standing } from './shared'
import { Alert, Field, Loaded, MonthPicker, Problem, Sheet, useAction, useLoad } from './ui'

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

/** One line for all mailboxes: the worst state wins, and the oldest reading time is the one that holds for all. */
function MailLine({ boxes }: { boxes: Mailbox[] }) {
  const all = boxes.map((box) => ({ box, ...boxState(box) })).sort((a, b) => (a.box.last_scan_at ?? '').localeCompare(b.box.last_scan_at ?? ''))
  const one = (['failed', 'syncing', 'latest', 'off'] as const).map((sync) => all.find((b) => b.sync === sync)).find(Boolean)
  return one ? <a className="mail" href="#/settings/mailboxes"><SyncBadge sync={one.sync} text={boxes.length > 1 && one.sync !== 'latest' ? `${one.box.username}: ${one.text}` : one.text} /></a> : null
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
    const waiting = broken.length + t.questions.length + t.doubles.length + (t.statements > 0 ? 1 : 0) + t.unlisted.length + t.invitations.length + (t.chain_ok ? 0 : 1) + due.length + low.length + quiet.length + (unsaved ? 1 : 0) + (t.bills_wanted ? 1 : 0) + (t.set_up ? 1 : 0)
    return <>
      <div className="head"><h1>{day(t.date, true)}</h1><MailLine boxes={t.mailboxes} /></div>
      {t.mailboxes.length || t.recent.length || t.month.days.length ? <MonthPanel month={t.date.slice(0, 7)} today={t.date} totals={t.month} name={month} />
        : <section className="panel welcome"><div><h2>Connect a mailbox to begin</h2>
          <p>The app reads bank alerts from your mailbox and writes the ledger from them. It opens only mail from the senders on your list.</p>
          <a className="button main" href="#/settings/mailboxes">Connect a mailbox</a></div><Cat size={220} weight="fill" aria-hidden="true" /></section>}
      <div className="split today"><div className="needs">
        {waiting > 0 && <section aria-labelledby="needs"><h2 id="needs">Needs you</h2><ul className="asks one">
          {!t.chain_ok && <li className="ask bad alarm"><Alert>The history was altered</Alert><p>A past record no longer matches its fingerprint. Someone or something changed the database outside this app. Restore the last backup.</p></li>}
          {broken.map((b) => <li className="ask bad brief" key={b.id}><div><Alert>{b.username}</Alert><p>{boxState(b).text}</p></div><div className="actions"><a className="button" href="#/settings/mailboxes">Open settings</a></div></li>)}
          {low.map((w) => <li className="ask bad brief" key={w.id}><div><Alert>{w.title}</Alert><p>{w.text}</p></div><div className="actions"><a className="button" href="#/ahead">See the days</a></div></li>)}
          {due.length > 0 && <li className="ask"><h3>Due about now</h3><ul className="due">{due.map((i) => <ItemRow key={i.plan_id + i.due_on} item={i} names={names} onOpen={openItem} onDone={() => void ahead.reload()} />)}</ul></li>}
          {quiet.map((q) => <li className="ask" key={q.account}><h3>{q.account} has gone quiet</h3><p>No payment email for {q.days} days, since {date(q.last)}. Before this it was never more than {q.usual}. If you did use it, the bank may have changed or stopped its emails.</p></li>)}
          {unsaved && <li className="ask bad brief"><div><Alert>Your records are not backed up</Alert><p>There is no good copy from the last two days.</p></div><div className="actions"><a className="button" href="#/settings/backups">See backups</a></div></li>}
          {t.invitations.map((i) => <InvitationCard key={i.id} invitation={i} onDone={done} />)}
          {questions.map((q) => <QuestionCard key={q.email_id} question={q} lists={lists} onDone={done} />)}
          {t.questions.length > questions.length && <li className="ask"><button onClick={() => setAll(true)}>Show {t.questions.length - questions.length} more</button></li>}
          {t.doubles.map((p) => <DoubleCard key={p.keep.id + p.drop.id} pair={p} onOpen={setEntry} onDone={done} />)}
          {t.statements > 0 && <li className="ask brief"><div><h3>{t.statements === 1 ? 'A bank statement has arrived' : `${t.statements} bank statements have arrived`}</h3><p>It can confirm your payments and add what is missing.</p></div><div className="actions"><a className="button" href="#/settings/statements">Open</a></div></li>}
          {t.set_up > 0 && <li className="ask brief"><div><h3>Sort {t.set_up} payments in one go</h3><p>The app can propose categories that fit what you pay for.</p></div><div className="actions"><a className="button" href="#/starting">See the proposal</a></div></li>}
          {t.bills_wanted > 0 && <li className="ask brief"><div><h3>{t.bills_wanted === 1 ? '1 payment has' : `${t.bills_wanted} payments have`} no bill or note</h3><p>Adding one is up to you.</p></div><div className="actions"><a className="button" href="#/reminders">See them</a></div></li>}
          {t.unlisted.length > 0 && <li className="ask"><h3>New senders that may be banks or shops</h3><p>Their emails have not been opened. Allow the ones that tell you about payments.</p>
            <UnlistedSenders senders={t.unlisted.slice(0, 5)} onDone={done} />{t.unlisted.length > 5 && <a href="#/settings/senders">See all {t.unlisted.length} in Settings</a>}</li>}
        </ul></section>}
      </div><aside>
        {limits.data && limits.data.limits.length > 0 && limits.data.started && <LimitCards data={limits.data} />}
        {ahead.data && <section><div className="head"><h2>Coming up</h2><a href="#/ahead">See ahead</a></div>{next.length ? <ul className="plainlist">{next.map((i) => <li key={i.plan_id + i.due_on}><span><b>{i.name}</b><small>{dueWords(i, t.date).replace(/^on /, '').replace(/^t/, 'T')}</small></span>{i.paise !== null && <span className={i.kind === 'in' ? 'amount in' : 'amount'}>{i.kind === 'in' && '+'}{whole(i.paise)}</span>}</li>)}</ul>
          : <p className="quiet">{ahead.data.plans.length ? 'Nothing else in the next 30 days.' : 'Add your pay, bills and card dates to see tight days before they come.'}</p>}</section>}
        {open.length > 0 && <section><div className="head"><h2>Shared costs</h2><a href="#/shared">See all</a></div><ul className="plainlist">{open.slice(0, 5).map((p) => <li key={p.id}><span><b>{p.name}</b><small>{standing(p.paise)}</small></span><span className={p.paise > 0 ? 'amount in' : 'amount'}>{money(p.paise)}</span></li>)}</ul></section>}
        {t.month.categories.length > 0 && <WhereItWent categories={t.month.categories} />}
        {!t.mailboxes.length && <section><h2>Ready and waiting</h2><p className="quiet">Accounts and cards: {lists.accounts.length}. Payee names: {lists.payees.length}. Categories: {lists.categories.filter((c) => !c.to_sort).length}.</p>
          <p><a href="#/settings/accounts">See your accounts</a></p></section>}
      </aside><div className="recent">
        <section><h2>Last seven days</h2>
          {t.recent.length ? <EntryList entries={t.recent} onOpen={setEntry} /> : <p className="quiet">{t.mailboxes.length ? 'No payments in the last seven days.' : 'Payments appear here once a mailbox is connected.'}</p>}
          {t.set_aside.length > 0 && <p className="quiet">Read this week without an entry: {t.set_aside.map((s) => `${(REASONS[s.reason] ?? s.reason).toLowerCase()} (${s.count})`).join(', ')}. <button className="plain" onClick={() => setAside(true)}>See them</button></p>}</section>
      </div></div>
      {sheets}
      {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
      {aside && <SetAside onClose={() => setAside(false)} />}
    </>
  }}</Loaded>
}

export const shift = (month: string, by: number) => { const [y, m] = month.split('-').map(Number) as [number, number]; const d = new Date(Date.UTC(y, m - 1 + by, 1)); return d.toISOString().slice(0, 7) }
const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
export const current = () => today().slice(0, 7)

/** Looks in every month. It waits until the typing stops, and an answer to an older question is dropped. */
function useSearch(on: boolean, text: string, account: string, category: string, again: number) {
  const [state, setState] = useState<{ data?: Found; error?: string }>({})
  useEffect(() => {
    if (!on) { setState({}); return }
    let current = true
    const timer = setTimeout(() => call<Found>('search', { text, account: account || null, category_id: category && category !== 'sort' ? category : null, to_sort: category === 'sort' })
      .then((data) => current && setState({ data }), (error: Error) => current && setState({ error: error.message })), 250)
    return () => { current = false; clearTimeout(timer) }
  }, [on, text, account, category, again])
  return state
}

function ExportSheet({ month, onClose }: { month: string; onClose: () => void }) {
  const [first, setFirst] = useState(month + '-01')
  const [last, setLast] = useState(() => { const end = new Date(shift(month, 1) + '-01T00:00:00Z'); end.setUTCDate(0); return end.toISOString().slice(0, 10) })
  const right = first && last && first <= last
  return <Sheet title="Export payments" onClose={onClose}><p className="quiet">A CSV file that Excel, Numbers and Google Sheets open. It has every payment in these days, with your notes. Removed ones are left out.</p>
    <Field label="From">{(id) => <input id={id} type="date" value={first} onChange={(e) => setFirst(e.target.value)} />}</Field>
    <Field label="To">{(id) => <input id={id} type="date" value={last} onChange={(e) => setLast(e.target.value)} />}</Field>
    {right ? <a className="button main" href={`/api/export.csv?first=${first}&last=${last}`} download>Download</a> : <Problem>The last day is before the first.</Problem>}</Sheet>
}

export function LedgerPage({ chosen, lists, reloadLists }: { chosen?: string; lists: Lists; reloadLists: () => void }) {
  const [month, setMonth] = useState(current)
  const [search, setSearch] = useState('')
  const [account, setAccount] = useState('')
  // The category is in the address, so other pages can point at it and the back button undoes it.
  const category = chosen === 'sort' || lists.categories.some((c) => c.id === chosen) ? chosen! : ''
  const setCategory = (id: string) => location.replace(id ? '#/ledger/' + id : '#/ledger')
  const filters = useRef<HTMLDivElement>(null)
  const before = useRef(category)
  useEffect(() => { if (before.current !== category) filters.current?.scrollIntoView({ block: 'nearest' }); before.current = category }, [category])
  const [entry, setEntry] = useState<string>()
  const [adding, setAdding] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [everywhere, setEverywhere] = useState(false)
  const [again, setAgain] = useState(0)
  const load = useLoad<{ entries: Entry[]; totals: Totals }>('entries?month=' + month, 30)
  const name = new Date(month + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const done = () => { void load.reload(); setAgain(again + 1); reloadLists() }
  const found = useSearch(everywhere, search, account, category, again)
  const shown = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean)
    return (load.data?.entries ?? []).filter((e) => (!account || e.account === account) && (!category || (category === 'sort' ? e.to_sort && e.state !== 'removed' : e.category_id === category))
      && words.every((w) => `${e.payee} ${e.payee_text} ${e.note} ${e.category} ${e.account} ${e.reference ?? ''} ${e.paise === null ? '' : `${Math.abs(e.paise) / 100} ${money(e.paise)}`}`.toLowerCase().includes(w)))
  }, [load.data, search, account, category])
  const filtered = search || account || category
  // While sorting, the next one is the one below, and after the last one the first that is left.
  const pile = everywhere ? (found.data?.entries ?? []).filter((e) => e.state !== 'removed') : shown
  const at = category === 'sort' ? pile.findIndex((e) => e.id === entry) : -1
  const following = at < 0 ? undefined : (pile[at + 1] ?? pile[0])!.id
  const sum = shown.reduce((total, e) => total + (e.state === 'removed' ? 0 : e.paise ?? 0), 0)
  return <>
    <div className="head"><h1>Ledger</h1><MonthPicker name={name} last={month >= current()} onMove={(by) => setMonth(shift(month, by))} />
      <button className="main" onClick={() => setAdding(true)}><Plus size={18} weight="bold" aria-hidden="true" /> Add an entry</button></div>
    <Loaded load={load}>{(data) => <>
      <MonthPanel month={month} today={today()} totals={data.totals} name={name.split(' ')[0]!} />
      <div className="split"><div>
      <div className="filters" ref={filters}>
        <Field label="Search">{(id) => <input id={id} type="search" placeholder="Name, note, amount or reference" value={search} onChange={(e) => setSearch(e.target.value)} />}</Field>
        <Field label="Account">{(id) => <select id={id} value={account} onChange={(e) => setAccount(e.target.value)}><option value="">All accounts</option>{lists.accounts.map((a) => <option key={a.id}>{a.name}</option>)}</select>}</Field>
        <Field label="Category">{(id) => <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option><option value="sort">Everything to sort</option>
          {lists.categories.filter((c) => !c.to_sort).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
      </div>
      <div className="reach"><label className="check"><input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} /><span>Look in all months</span></label>
        <button onClick={() => setExporting(true)}><DownloadSimple size={18} weight="bold" aria-hidden="true" /> Export</button></div>
      {everywhere ? <Loaded load={found}>{(all) => <>
        <p role="status">{all.count.toLocaleString('en-IN')} {all.count === 1 ? 'entry' : 'entries'} in all months, {all.paise < 0 ? `${money(all.paise)} out` : `${money(all.paise)} in`} overall.{all.count > all.entries.length && ` The newest ${all.entries.length} are shown.`}</p>
        {all.entries.length ? <EntryList entries={all.entries} years onOpen={setEntry} /> : <p className="quiet">Nothing matches.</p>}</>}</Loaded> : <>
      {filtered && <p role="status">{shown.length} of {data.entries.length} entries, {sum < 0 ? `${money(sum)} out` : `${money(sum)} in`} overall. <button className="plain" onClick={() => { setSearch(''); setAccount(''); setCategory('') }}>Clear filters</button></p>}
      {shown.length ? <EntryList entries={shown} onOpen={setEntry} /> : <p className="quiet">{filtered ? 'Nothing matches these filters.' : `No entries in ${name}.`}</p>}</>}
      </div><aside>{data.totals.categories.length > 0 && <WhereItWent categories={data.totals.categories} chosen={category} />}</aside></div>
    </>}</Loaded>
    {entry && <EntrySheet id={entry} lists={lists} left={at < 0 ? undefined : everywhere ? found.data?.count : shown.length} next={following && following !== entry ? () => setEntry(following) : undefined} onClose={() => setEntry(undefined)} onChange={done} />}
    {adding && <PaymentSheet lists={lists} onClose={() => setAdding(false)} onDone={done} />}
    {exporting && <ExportSheet month={month} onClose={() => setExporting(false)} />}
  </>
}
