import { useState } from 'react'
import { call, day, dateBlock, moment, money, type Entry, type Invoice, type Invoices, type Lists } from './api'
import { EntryList, EntrySheet, Files, ShowEmail } from './entries'
import { CaretLeft, CaretRight, FileText } from './icons'
import { current, shift } from './pages'
import { Choice, Loaded, Problem, Sheet, useAction, useLoad } from './ui'

type View = 'all' | 'unpaid' | 'missing'
/** Emails about the same payment, such as an order and its invoice, are one line. */
type Item = { key: string; emails: Invoice[]; first: Invoice }

function group(invoices: Invoice[]): Item[] {
  const items = new Map<string, Item>()
  for (const i of invoices) {
    const key = i.entry_id ?? i.email_id
    const item = items.get(key)
    if (item) item.emails.push(i)
    else items.set(key, { key, emails: [i], first: i })
  }
  return [...items.values()]
}

const several = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
/** What was paid, or else what the invoice says. Several totals are all shown: the app does not guess which one is right. */
const said = (i: Invoice) => (i.paid !== null ? money(i.paid) : i.amounts.length ? i.amounts.map(money).join(' or ') : 'No total found')
const status = (i: Invoice) => (i.paid_on ? `Paid ${day(i.paid_on)}` : 'No payment found')

function Rows({ items, onOpen }: { items: Item[]; onOpen: (item: Item) => void }) {
  return <ul>{items.map((item) => { const i = item.first, files = item.emails.reduce((n, e) => n + e.files.length, 0); return <li key={item.key}>
    <button type="button" className="row" onClick={() => onOpen(item)}>
      <span className={i.entry_id ? 'badge' : 'badge open'} aria-hidden="true"><FileText size={20} /></span>
      <span className="who"><b>{i.subject || 'No subject'}</b><small>{[dateBlock(i.day)[0], item.emails.length > 1 && `${item.emails.length} emails`, files > 0 && several(files, 'PDF', 'PDFs')].filter(Boolean).join(', ')}</small></span>
      <span className="amount">{said(i)}</span>
      <small className={i.entry_id ? 'kind' : 'kind mark'}>{status(i)}</small>
    </button></li> })}</ul>
}

function Shops({ items, onOpen }: { items: Item[]; onOpen: (item: Item) => void }) {
  const shops = (Object.entries(Object.groupBy(items, (i) => i.first.shop)) as [string, Item[]][]).sort(([a], [b]) => a.localeCompare(b))
  return <div className="list">{shops.map(([shop, rows]) => {
    const paid = rows.reduce((sum, r) => sum - (r.first.paid ?? 0), 0)
    return <section key={shop} className="day"><header><h2 className="shop">{shop}</h2><span>{several(rows.length, 'invoice', 'invoices')}{paid > 0 && `, ${money(paid)} paid`}</span></header><Rows items={rows} onOpen={onOpen} /></section>
  })}</div>
}

function FindPayment({ invoice, onDone }: { invoice: Invoice; onDone: () => void }) {
  const load = useLoad<Entry[]>(`invoices/${invoice.email_id}/choices`)
  const { busy, error, run } = useAction()
  const link = (entry_id: string) => run(async () => { await call(`invoices/${invoice.email_id}/payment`, { entry_id }); onDone() })
  return <><h3>Which payment is it for?</h3><Problem>{error}</Problem>
    <Loaded load={load}>{(rows) => rows.length ? <ul className="plainlist">{rows.map((e) => <li key={e.id}>
      <span><b>{e.payee}</b><small>{money(e.paise ?? 0)}{invoice.amounts.includes(-(e.paise ?? 0)) && ', the same amount'}, {day(e.happened_on)}, {e.account}</small></span>
      <button disabled={busy} aria-label={`This one: ${e.payee}, ${money(e.paise ?? 0)}`} onClick={() => link(e.id)}>This one</button></li>)}</ul>
      : <p className="quiet">There are no payments from 10 days before it to 45 days after it.</p>}</Loaded></>
}

function InvoiceSheet({ item, aside, onClose, onDone, onEntry }: { item: Item; aside: boolean; onClose: () => void; onDone: () => void; onEntry: (id: string) => void }) {
  const { busy, error, run } = useAction()
  const i = item.first
  const hide = (hidden: boolean) => run(async () => { await call(`invoices/${i.email_id}/hidden`, { hidden }); onDone(); onClose() })
  return <Sheet title={i.shop} onClose={onClose}>
    <p className={i.paid !== null || i.amounts.length === 1 ? 'total' : 'several'}><span className="amount">{said(i)}</span></p>
    <p className="quiet">{i.paid_on ? `Paid on ${day(i.paid_on)}` : i.due ? 'A bill to pay. No payment found yet.' : 'No payment found.'}</p>
    <Problem>{error}</Problem>
    {i.entry_id && <button type="button" onClick={() => onEntry(i.entry_id!)}>See the payment</button>}
    <h3>{item.emails.length > 1 ? 'The emails' : 'The email'}</h3>
    {item.emails.map((e) => <div key={e.email_id} className="proof"><p>{e.subject || 'No subject'}<br /><small>{e.sender}, {moment(e.arrived)}</small></p>
      <Files email={e.email_id} files={e.files} /><ShowEmail id={e.email_id} /></div>)}
    {aside ? <button disabled={busy} onClick={() => hide(false)}>Put back among the invoices</button> : !i.entry_id && <><FindPayment invoice={i} onDone={() => { onDone(); onClose() }} />
      <button type="button" className="plain" disabled={busy} onClick={() => hide(true)}>This is not an invoice</button></>}
  </Sheet>
}

export function InvoicesPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const [month, setMonth] = useState(current)
  const [view, setView] = useState<View>('all')
  const [open, setOpen] = useState<Item>()
  const [entry, setEntry] = useState<string>()
  const [aside, setAside] = useState(false)
  const load = useLoad<Invoices>('invoices?month=' + month, 30)
  const name = new Date(month + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const done = () => { void load.reload(); reloadLists() }
  return <>
    <div className="head"><h1><span className="sr">Invoices, </span><span aria-live="polite">{name}</span></h1>
      <div className="actions"><button className="round" aria-label="Previous month" onClick={() => setMonth(shift(month, -1))}><CaretLeft size={18} weight="bold" aria-hidden="true" /></button>
        <button className="round" aria-label="Next month" disabled={month >= current()} onClick={() => setMonth(shift(month, 1))}><CaretRight size={18} weight="bold" aria-hidden="true" /></button></div></div>
    <p className="quiet">Orders, receipts and bills from your mailboxes, and the payments they belong to.</p>
    <Loaded load={load}>{(data) => {
      const items = group(data.invoices), unpaid = items.filter((i) => !i.first.entry_id)
      return <>
        <div className="views"><Choice<View> legend="Show" value={view} onChange={setView} options={[['all', `All invoices (${items.length})`], ['unpaid', `Without a payment (${unpaid.length})`], ['missing', `Payments without an invoice (${data.payments.length})`]]} /></div>
        {view === 'missing' ? data.payments.length ? <EntryList entries={data.payments} onOpen={setEntry} /> : <p className="quiet">Every payment in {name} has an invoice.</p>
          : (view === 'all' ? items : unpaid).length ? <Shops items={view === 'all' ? items : unpaid} onOpen={setOpen} />
            : <p className="quiet">{view === 'unpaid' && items.length ? `Every invoice in ${name} has a payment.` : `No invoices in ${name}. They come from the shops and other senders you allow under Settings, Senders.`}</p>}
        {view !== 'missing' && data.aside.length > 0 && <section><button className="plain" aria-expanded={aside} onClick={() => setAside(!aside)}>{aside ? 'Hide' : 'Show'} {several(data.aside.length, 'email', 'emails')} you said {data.aside.length === 1 ? 'is' : 'are'} not an invoice</button>
          {aside && <div className="list"><Rows items={group(data.aside)} onOpen={setOpen} /></div>}</section>}
        {open && <InvoiceSheet key={open.key} item={open} aside={data.aside.some((a) => a.email_id === open.first.email_id)} onClose={() => setOpen(undefined)} onDone={done} onEntry={(id) => { setOpen(undefined); setEntry(id) }} />}
      </>
    }}</Loaded>
    {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
  </>
}
