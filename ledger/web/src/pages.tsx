import { useCallback, useEffect, useMemo, useRef, useState, type ReactElement } from 'react'
import { accountNames, ItemRow, shortfall, useItemSheets } from './ahead'
import { boxState, call, date, moment, money, REASONS, whole, type Ahead, type Backups, type Entry, type Found, type Limits, type Lists, type Mailbox, type Question, type Today, type Totals, type Unlisted } from './api'
import { LongCat } from './cat'
import { DoubleCard, EntryList, EntrySheet, QuestionCard, ShowEmail, SortCard } from './entries'
import { DownloadSimple, Funnel, SyncBadge } from './icons'
import { LimitNote } from './limits'
import { WhereItWent } from './month'
import { InvitationCard } from './people'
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

/** Everything still to sort, in all months, newest first. */
function useUnsorted(again: unknown) {
  const [state, setState] = useState<Found>()
  const load = useCallback(() => call<Found>('search', { text: '', account: null, category_id: null, to_sort: true }).then(setState, () => undefined), [])
  useEffect(() => { void load() }, [load, again])
  return [state, load] as const
}

export function TodayPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const load = useLoad<Today>('today', 20)
  const ahead = useLoad<Ahead>('ahead?days=30', 60)
  const limits = useLoad<Limits>('limits', 60)
  const backups = useLoad<Backups>('backups', 600)
  const [unsorted, loadUnsorted] = useUnsorted(load.data?.month.to_sort)
  const names = accountNames(lists)
  const { openItem, sheets } = useItemSheets(ahead.data, names, () => void ahead.reload())
  const [entry, setEntry] = useState<string>()
  const [at, setAt] = useState(0)
  const [all, setAll] = useState(false)
  const [sorted, setSorted] = useState<{ id: string; said: string }>()
  const card = useRef<HTMLHeadingElement>(null)
  const done = async () => { reloadLists(); await Promise.all([load.reload(), ahead.reload(), limits.reload(), loadUnsorted()]) }
  return <Loaded load={load}>{(t) => {
    const month = new Date(t.date + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long' })
    const open = (ahead.data?.items ?? []).filter((i) => i.state === 'open'), due = open.filter((i) => i.late || i.soon)
    const coming = [...due, ...open.filter((i) => !due.includes(i)).slice(0, Math.max(0, 3 - due.length))]
    const low = (ahead.data?.accounts ?? []).flatMap((a) => { const found = shortfall(a, t.date); return found ? [{ id: a.id, ...found }] : [] })
    // One thing at a time, the most serious first. Payments to sort come after everything else.
    const asks: ReactElement[] = [
      ...(t.chain_ok ? [] : [<li key="chain" className="ask bad alarm"><Alert>The history was altered</Alert><p>A past record no longer matches its fingerprint. Someone or something changed the database outside this app. Restore the last backup.</p></li>]),
      ...t.mailboxes.filter((b) => boxState(b).sync === 'failed').map((b) => <li className="ask bad" key={b.id}><Alert>{b.username}</Alert><p>{boxState(b).text}</p><div className="actions"><a className="button" href="#/settings/mailboxes">Open settings</a></div></li>),
      ...low.map((w) => <li className="ask bad" key={w.id}><Alert>{w.title}</Alert><p>{w.text}</p><div className="actions"><a className="button" href="#/ahead">See the days</a></div></li>),
      ...t.questions.filter((q) => q.result === 'suspicious').map((q) => <QuestionCard key={q.email_id} question={q} lists={lists} onDone={done} />),
      ...(backups.data?.late && t.recent.length > 0 ? [<li key="backups" className="ask bad"><Alert>Your records are not backed up</Alert><p>There is no good copy from the last two days.</p><div className="actions"><a className="button" href="#/settings/backups">See backups</a></div></li>] : []),
      ...t.invitations.map((i) => <InvitationCard key={i.id} invitation={i} onDone={done} />),
      ...(ahead.data?.quiet ?? []).map((q) => <li className="ask" key={q.account}><h3>{q.account} has gone quiet</h3><p>No payment email for {q.days} days, since {date(q.last)}. Before this it was never more than {q.usual}. If you did use it, the bank may have changed or stopped its emails.</p></li>),
      ...t.questions.filter((q) => q.result !== 'suspicious').map((q) => <QuestionCard key={q.email_id} question={q} lists={lists} onDone={done} />),
      ...t.doubles.map((p) => <DoubleCard key={p.keep.id + p.drop.id} pair={p} onOpen={setEntry} onDone={done} />),
      ...(t.statements > 0 ? [<li key="statements" className="ask"><h3>{t.statements === 1 ? 'A bank statement has arrived' : `${t.statements} bank statements have arrived`}</h3><p>It can confirm your payments and add what is missing.</p><div className="actions"><a className="button" href="#/settings/statements">Open</a></div></li>] : []),
      ...(t.set_up > 0 ? [<li key="set-up" className="ask"><h3>Sort {t.set_up} payments in one go</h3><p>The app can propose categories that fit what you pay for.</p><div className="actions"><a className="button" href="#/starting">See the proposal</a></div></li>] : []),
      ...(t.unlisted.length > 0 ? [<li key="senders" className="ask"><h3>New senders that may be banks or shops</h3><p>Their emails have not been opened. Allow the ones that tell you about payments.</p>
        <UnlistedSenders senders={t.unlisted.slice(0, 5)} onDone={done} />{t.unlisted.length > 5 && <a href="#/settings/senders">See all {t.unlisted.length} in Settings</a>}</li>] : []),
      ...(t.bills_wanted > 0 ? [<li key="bills" className="ask"><h3>{t.bills_wanted === 1 ? '1 payment has' : `${t.bills_wanted} payments have`} no bill or note</h3><p>Adding one is up to you.</p><div className="actions"><a className="button" href="#/reminders">See them</a></div></li>] : []),
    ]
    const pile = unsorted?.entries ?? []
    const total = asks.length + (unsorted?.count ?? 0), here = Math.min(at, Math.max(0, asks.length + pile.length - 1))
    const payment = all ? undefined : pile[here - asks.length]
    const sort = payment && <SortCard key={payment.id} entry={payment} lists={lists} onOpen={() => setEntry(payment.id)}
      onDone={async (said) => { await done(); setSorted({ id: payment.id, said: `${payment.payee} is in ${said}.` }); card.current?.focus() }} />
    return <>
      {t.mailboxes.length || t.recent.length || t.month.days.length ? <section className="hero" aria-label={`Spending in ${month}`}>
        <div className="sum"><div><h1>Spent in {month}{t.month.spent < 0 && ', more came back than went out'}</h1><p className="grand">{whole(t.month.spent)}</p></div>{limits.data && <LimitNote data={limits.data} />}</div>
        <LongCat today={t.date} days={t.month.days} /></section>
        : <section className="hero welcome"><h1>Connect a mailbox to begin</h1>
          <p>The app reads bank alerts from your mailbox and writes the ledger from them. It opens only mail from the senders on your list.</p>
          <a className="button main" href="#/settings/mailboxes">Connect a mailbox</a><LongCat today={t.date} days={[]} /></section>}
      <div className="cards">
        <section className="card pad needs" aria-labelledby="needs"><div className="head"><h2 id="needs" tabIndex={-1} ref={card}>{payment ? 'What was this for?' : total ? 'Needs you' : 'Nothing needs you'}</h2>
          {total > 1 && !all && <span className="quiet">{here + 1} of {total.toLocaleString('en-IN')}</span>}</div>
          {!total && <p className="quiet">Every payment is sorted, and nothing is waiting for an answer.</p>}
          {sort || (asks.length > 0 && <ul className="asks one">{all ? asks : asks[here]}
            {all && !!unsorted?.count && <li className="ask"><h3>{unsorted.count === 1 ? '1 payment' : `${unsorted.count.toLocaleString('en-IN')} payments`} to sort</h3><div className="actions"><a className="button" href="#/ledger/sort">Sort them</a></div></li>}</ul>)}
          {sorted && !all && <p className="quiet" role="status">{sorted.said} <button className="plain" onClick={() => setEntry(sorted.id)}>Change it</button></p>}
          {total > 1 && <div className="doors">{!all && <button className="plain" onClick={() => { setSorted(undefined); setAt(here + 1 < asks.length + pile.length ? here + 1 : 0) }}>Later</button>}
            {asks.length > 0 && <button className="plain" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'One at a time' : 'Show everything'}</button>}</div>}</section>
        {ahead.data && <section className="card pad"><h2>Coming up</h2>{coming.length ? <ul className="due">{coming.map((i) => <ItemRow key={i.plan_id + i.due_on} item={i} names={names} today={t.date} onOpen={openItem} onDone={() => void ahead.reload()} />)}</ul>
          : <p className="quiet">{ahead.data.plans.length ? 'Nothing else in the next 30 days.' : <>Add your pay, bills and card dates in <a href="#/ahead">Ahead</a> to see tight days before they come.</>}</p>}</section>}
      </div>
      <MailLine boxes={t.mailboxes} />
      {sheets}
      {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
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
  const [aside, setAside] = useState(false)
  const [filtering, setFiltering] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [everywhere, setEverywhere] = useState(false)
  const [again, setAgain] = useState(0)
  const load = useLoad<{ entries: Entry[]; totals: Totals }>('entries?month=' + month, 30)
  const name = new Date(month + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const done = () => { void load.reload(); setAgain(again + 1); reloadLists() }
  useEffect(() => { const added = () => setAgain((n) => n + 1); addEventListener('payment-added', added); return () => removeEventListener('payment-added', added) }, [])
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
    <div className="ledger-head"><div><h1>Spent in {month.slice(0, 4) === current().slice(0, 4) ? name.split(' ')[0] : name}{(load.data?.totals.spent ?? 0) < 0 && ', more came back than went out'}</h1>
        <p className="grand">{load.data ? whole(load.data.totals.spent) : '\u00a0'}</p>
        {load.data && <p className="facts">{load.data.totals.money_in > 0 && <span>{whole(load.data.totals.money_in)} came in</span>}{load.data.totals.awaiting_rupees > 0 && <span>{load.data.totals.awaiting_rupees} without a rupee amount yet</span>}
          {load.data.totals.to_sort > 0 && <a className="sorting" href="#/ledger/sort">{load.data.totals.to_sort} to sort</a>}</p>}</div>
      <div className="tools"><input type="search" aria-label="Search" placeholder="Search payments" value={search} onChange={(e) => setSearch(e.target.value)} />
        <button className="round" aria-label="Filters" aria-expanded={filtering} onClick={() => setFiltering(!filtering)}><Funnel size={20} aria-hidden="true" /></button>
        <MonthPicker bare name={name} last={month >= current()} onMove={(by) => setMonth(shift(month, by))} /></div></div>
    {filtering && <div className="card filters">
      <Field label="Account">{(id) => <select id={id} value={account} onChange={(e) => setAccount(e.target.value)}><option value="">All accounts</option>{lists.accounts.map((a) => <option key={a.id}>{a.name}</option>)}</select>}</Field>
      <Field label="Category">{(id) => <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option><option value="sort">Everything to sort</option>
        {lists.categories.filter((c) => !c.to_sort).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
      <label className="check"><input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} /><span>Look in all months</span></label>
      <button onClick={() => setExporting(true)}><DownloadSimple size={18} aria-hidden="true" /> Export</button></div>}
    <Loaded load={load}>{(data) => <>
      <div className="split"><div className="card pad" ref={filters}>
      {everywhere ? <Loaded load={found}>{(all) => <>
        <p role="status">{all.count.toLocaleString('en-IN')} {all.count === 1 ? 'entry' : 'entries'} in all months, {all.paise < 0 ? `${money(all.paise)} out` : `${money(all.paise)} in`} overall.{all.count > all.entries.length && ` The newest ${all.entries.length} are shown.`}</p>
        {all.entries.length ? <EntryList entries={all.entries} years onOpen={setEntry} /> : <p className="quiet">Nothing matches.</p>}</>}</Loaded> : <>
      {filtered && <p role="status">{shown.length} of {data.entries.length} entries, {sum < 0 ? `${money(sum)} out` : `${money(sum)} in`} overall. <button className="plain" onClick={() => { setSearch(''); setAccount(''); setCategory('') }}>Clear filters</button></p>}
      {shown.length ? <EntryList entries={shown} onOpen={setEntry} /> : <p className="quiet">{filtered ? 'Nothing matches these filters.' : `No entries in ${name}.`}</p>}</>}
        {month >= current() && !filtered && <button className="plain" onClick={() => setAside(true)}>Emails with no entry</button>}
      </div><aside>{data.totals.categories.length > 0 && <WhereItWent categories={data.totals.categories} chosen={category} />}</aside></div>
    </>}</Loaded>
    {entry && <EntrySheet id={entry} lists={lists} left={at < 0 ? undefined : everywhere ? found.data?.count : shown.length} next={following && following !== entry ? () => setEntry(following) : undefined} onClose={() => setEntry(undefined)} onChange={done} />}
    {aside && <SetAside onClose={() => setAside(false)} />}
    {exporting && <ExportSheet month={month} onClose={() => setExporting(false)} />}
  </>
}
