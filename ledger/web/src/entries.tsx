import { useState } from 'react'
import { call, day, foreign, moment, money, neat, REASONS, signed, time, whole, type Detail, type Email, type Entry, type InvoiceFile, type Lists, type Question, type Suggestion } from './api'
import { Bills } from './bills'
import { FilePdf } from './icons'
import { SharedPart } from './shared'
import { Alert, CategorySelect, Chips, Choice, Field, likely, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

const KINDS: Record<string, string> = {
  purchase: 'Purchase', money_in: 'Money in', refund: 'Refund', transfer: 'Transfer', card_payment: 'Card bill payment', loan_payment: 'Loan payment',
  fee: 'Fee', cash: 'Cash withdrawal',
}
const amountOf = (e: Entry) => (e.paise === null ? foreign(e.foreign_minor ?? 0, e.foreign_currency ?? 'USD') : signed(e.paise))
/** The sign is left out where money going out is the usual thing. */
export const paid = (e: Entry) => (e.paise === null ? amountOf(e) : neat(e.paise))
const tone = (e: Entry) => (e.state === 'removed' ? 'amount gone' : e.paise !== null && e.paise > 0 ? 'amount in' : 'amount')

export function EntryList({ entries, years, onOpen }: { entries: Entry[]; years?: boolean; onOpen: (id: string) => void }) {
  const days = Object.entries(Object.groupBy(entries, (e) => e.happened_on)) as [string, Entry[]][]
  return <div className="list">{days.map(([date, rows]) => {
    const out = rows.reduce((sum, e) => sum + (e.state !== 'removed' && e.category_kind === 'spending' ? e.my_share ?? -(e.paise ?? 0) : 0), 0)
    return <section key={date} className="day">
      <header><h3>{day(date, !years)}</h3>{out > 0 && <span>{whole(out)}</span>}</header>
      <ul>{rows.map((e) => <li key={e.id}>
        <button type="button" className="row" onClick={() => onOpen(e.id)}>
          <span className="who"><b>{e.payee}</b><small>{[e.state === 'removed' ? 'Removed' : e.to_sort ? e.account : e.category ?? e.account, e.paise === null && 'rupees to come', e.my_share !== null && `split, your part ${money(e.my_share)}`, e.note].filter(Boolean).join(', ')}</small></span>
          {e.to_sort && e.state !== 'removed' && <span className="tag">Sort</span>}
          <span className={tone(e)}>{paid(e)}</span>
        </button>
      </li>)}</ul>
    </section>
  })}</div>
}

function EmailText({ id }: { id: string }) {
  const load = useLoad<Email>('emails/' + id)
  return <Loaded load={load}>{(email) => <div className="email">
    <p><b>{email.subject}</b><br /><small>{email.sender}{email.arrived && ', ' + moment(email.arrived)}</small></p>
    <pre tabIndex={0}>{email.text || 'This email has no text.'}</pre>
  </div>}</Loaded>
}

const FILE_STATES: Record<InvoiceFile['state'], string> = {
  read: '', no_total: 'The app found no total in it.', locked: 'It is locked with a password, so the app could not read it.', unreadable: 'The app could not read it.', too_big: 'It is too big for the app to read.',
}
export const Files = ({ email, files }: { email: string; files?: InvoiceFile[] }) => files?.length ? <ul className="files">{files.map((f) => <li key={f.sha256}>
  <a className="button" href={`/api/invoices/${email}/files/${f.sha256}`} download={f.name}><FilePdf size={20} aria-hidden="true" /><span>{f.name}</span></a>
  {FILE_STATES[f.state] && <small>{FILE_STATES[f.state]}</small>}</li>)}</ul> : null

export function ShowEmail({ id, label = 'Show the email' }: { id: string; label?: string }) {
  const [open, setOpen] = useState(false)
  return <div className="peek"><button type="button" className="plain" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide the email' : label}</button>{open && <EmailText id={id} />}</div>
}

const ACTIONS: Record<string, string> = { entry_added: 'Added', entry_changed: 'Changed', entry_removed: 'Removed', entry_put_back: 'Put back',
  entry_matched: 'Matched to an email', entry_paired: 'Matched as a transfer', entry_sorted: 'Sorted', match_refused: 'Match taken off', invoice_linked: 'Linked to an invoice',
  entry_split: 'Split', entry_unsplit: 'Split taken off', entry_pays_back: 'Linked as paying back', not_paid_back: 'No longer paying back',
  bill_added: 'Bill added', bill_removed: 'Bill removed', entry_corrected: 'Corrected', entry_joined: 'Joined with the one added by hand', not_double: 'Kept as a payment of its own', entry_confirmed: 'Confirmed by a statement', no_bill: 'Marked as having no bill' }
function said(detail: Record<string, unknown>) {
  const change = (name: string) => { const pair = detail[name]; return Array.isArray(pair) && `${name} from “${pair[0] || 'empty'}” to “${pair[1] || 'empty'}”` }
  return [typeof detail.named === 'string' && `the statement calls it “${detail.named}”`, detail.source === 'statement' && 'from a statement', detail.by_note === true && 'from your note', detail.own === 'account' && 'paid to yourself', detail.own === 'investment' && 'put into funds or shares', typeof detail.was === 'string' && `it was called “${detail.was}” by mistake`, typeof detail.shop === 'string' && detail.shop, typeof detail.other === 'string' && detail.other, typeof detail.file === 'string' && detail.file, detail.others !== null && typeof detail.others === 'object' && `with ${Object.keys(detail.others).join(', ')}`, change('category'), typeof detail.payee === 'string' && `name to “${detail.payee}”`, change('note'), detail.remembered === true && 'remembered for next time',
    typeof detail.reason === 'string' && detail.reason].filter(Boolean).join(', ')
}

/** With `next`, saving goes on to another entry instead of closing, so a pile can be sorted in one go. `left` counts this one too. */
export function EntrySheet({ id, lists, next, left, more, onClose, onChange }: { id: string; lists: Lists; next?: () => void; left?: number; more?: boolean; onClose: () => void; onChange: () => void }) {
  const load = useLoad<Detail>('entries/' + id)
  const e = load.data?.entry
  return <Sheet cat title={e?.payee ?? 'Payment'} about={e && <>{day(e.happened_on, true)}, {e.account}{!!left && <span role="status">{left} left to sort</span>}</>} onClose={onClose}><Loaded load={load}>{(detail) =>
    <EntryForm key={id + detail.entry.category_id} detail={detail} lists={lists} next={next} sorting={!!left} start={more} onClose={onClose} onChange={() => { void load.reload(); onChange() }} />}</Loaded></Sheet>
}

function EntryForm({ detail, lists, next, sorting, start, onClose, onChange }: { detail: Detail; lists: Lists; next?: () => void; sorting?: boolean; start?: boolean; onClose: () => void; onChange: () => void }) {
  const { entry, hidden, lines, proof, move, history } = detail
  const [payee, setPayee] = useState(entry.payee)
  const [category, setCategory] = useState(entry.category_id ?? '')
  const [note, setNote] = useState(entry.note)
  const [remember, setRemember] = useState(entry.to_sort)
  const [removing, setRemoving] = useState(false)
  // Everything beyond the one question stays shut until it is asked for, or has something in it.
  const [noting, setNoting] = useState(!!entry.note)
  const [naming, setNaming] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [more, setMore] = useState(!!start)
  const options = likely(lists.categories, entry.category_kind ?? 'spending', entry.category_id)
  const [picking, setPicking] = useState(false)
  const shared = !!detail.split || !!detail.paid_back || sharing
  const [reason, setReason] = useState('')
  const { busy, error, run } = useAction()
  const save = () => run(async () => {
    await call(`entries/${entry.id}`, {
      payee: payee !== entry.payee || (remember && !entry.payee_known) ? payee : null, category_id: category && (category !== entry.category_id || remember) ? category : null, note, remember,
    }, 'PATCH')
    onChange()
    ;(next ?? onClose)()
  })
  const undo = (path: string, body: unknown) => run(async () => { await call(`entries/${entry.id}/${path}`, body); onChange(); onClose() })
  return <>
    <p className="total"><span className={tone(entry)}>{paid(entry)}</span></p>
    {entry.state === 'removed' ? <>
      <p>Removed: {entry.removed_reason}</p><Problem>{error}</Problem>
      <button disabled={busy} onClick={() => run(async () => { await call(`entries/${entry.id}/put-back`, {}); onChange(); onClose() })}>Put back</button>
    </> : <form onSubmit={submit(save)}>
      {entry.category_id && <><h3>What was this for?</h3>
        <Chips options={options} value={category} autoFocus={sorting} onPick={(id) => { setCategory(id); setPicking(false) }} onElse={() => setPicking(true)} />
        {picking && <Field label="Category">{(fid) => <CategorySelect id={fid} autoFocus value={category} onChange={setCategory} categories={lists.categories} />}</Field>}</>}
      {naming && <Field label="Name">{(fid) => <input id={fid} list="payees" autoFocus value={payee} maxLength={120} required onChange={(e) => setPayee(e.target.value)} />}</Field>}
      {noting && <Field label="Note" hint={entry.to_sort && (entry.paise ?? 0) < 0 ? 'Say what it was for, such as “milk”, or write the name of a category. The app then sorts it within a minute, with later payments to this payee.' : undefined}>{(fid, hint) =>
        <textarea id={fid} aria-describedby={hint} autoFocus={!entry.note} rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>}
      <label className="check"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
        <span>Always for {payee || 'this payee'}<small>Later payments too, and earlier ones still to sort</small></span></label>
      {hidden && <p className="quiet">The bank hides who this was, and many shops share what is left of the address. The app cannot recognise the next payment by it, only this one is saved.</p>}
      <Problem>{error}</Problem>
      <div className="actions"><button className="main" disabled={busy}>{next ? 'Save and show next' : 'Save'}</button>{next && <button type="button" disabled={busy} onClick={next}>Skip</button>}</div>
      <div className="doors">{!noting && <button type="button" className="plain" onClick={() => setNoting(true)}>Add a note</button>}
        {!naming && <button type="button" className="plain" onClick={() => setNaming(true)}>Rename</button>}
        {!shared && !!entry.paise && <button type="button" className="plain" onClick={() => setSharing(true)}>{entry.paise < 0 ? 'Split it' : 'Paid back'}</button>}
        <button type="button" className="plain" aria-expanded={more} onClick={() => setMore(!more)}>{more ? 'Less' : 'More'}</button></div>
    </form>}
    {shared && <SharedPart detail={detail} start={sharing && (entry.paise ?? 0) < 0 && entry.category_kind === 'spending' ? 'split' : undefined} onChange={onChange} />}
    {(more || entry.state === 'removed') && <>
    <Bills detail={detail} onChange={onChange} />
    <h3>Where the money moved</h3>
    <p className="quiet">{KINDS[entry.kind]}{entry.happened_at && ` at ${time(entry.happened_at)}`}</p>
    {lines.length ? <dl className="lines">{lines.map((l, i) => <div key={i}><dt>{l.name}</dt><dd>{signed(l.paise)}</dd></div>)}</dl>
      : <p className="quiet">The bank gave the amount in {entry.foreign_currency}. It counts once the statement gives the rupee amount.</p>}
    <h3>Where it came from</h3>
    {proof.length ? proof.map((p) => <div key={p.email_id} className="proof">
      <p>{p.subject}<br /><small>{p.sender}, {moment(p.arrived)}</small></p>
      {p.inferred?.map((i) => <p key={i} className="quiet">Worked out by the app: {i}</p>)}
      {p.shop && <p className="quiet">Matched by amount and time: {p.shop}</p>}
      <Files email={p.email_id} files={p.files} />
      <ShowEmail id={p.email_id} />
      {p.shop && <button type="button" className="plain" disabled={busy} onClick={() => undo('not-this-email', { email_id: p.email_id })}>This email is about something else</button>}
    </div>) : <p className="quiet">Added by hand.</p>}
    {move && <div className="proof"><p>The other side of this transfer<br /><small>{signed(move.paise ?? 0)}, {move.account}, {day(move.happened_on)}</small></p>
      <p className="quiet">Matched by amount and time.</p>
      <button type="button" className="plain" disabled={busy} onClick={() => undo('not-a-transfer', {})}>This is not a transfer</button></div>}
    {entry.reference && <p className="quiet">Bank reference {entry.reference}</p>}
    <h3>History</h3>
    <ul className="history">{history.map((h, i) => <li key={i}>
      {ACTIONS[h.action] ?? h.action} by {h.actor === 'rules' ? 'the app' : h.actor}, {moment(h.at)}{said(h.detail) && <small>{said(h.detail)}</small>}
    </li>)}</ul>
    {entry.state === 'seen' && (removing ? <form onSubmit={submit(() => run(async () => { await call(`entries/${entry.id}/remove`, { reason }); onChange(); onClose() }))}>
      <Field label="Why is this not a payment?" hint="It stays in the ledger as removed, and you can put it back.">{(fid, hint) =>
        <input id={fid} aria-describedby={hint} value={reason} maxLength={300} required autoFocus onChange={(e) => setReason(e.target.value)} />}</Field>
      <div className="actions"><button className="danger" disabled={busy}>Remove entry</button><button type="button" onClick={() => setRemoving(false)}>Keep it</button></div>
    </form> : <button type="button" className="plain danger" onClick={() => setRemoving(true)}>This is not a payment</button>)}
    </>}
  </>
}

const accountFor = (s: Suggestion | null, lists: Lists) => {
  const open = lists.accounts.filter((a) => !a.closed && s?.last4 && a.numbers.includes(s.last4))
  return open.find((a) => a.bank === s?.bank) ?? (open.length === 1 ? open[0] : undefined)
}
const decimal = (minor: number) => (minor / 100).toFixed(2)
const now = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

/** Two entries that look like one payment. Which is which is for the person to say. */
export function DoubleCard({ pair, onOpen, onDone }: { pair: { keep: Entry; drop: Entry }; onOpen: (id: string) => void; onDone: () => void }) {
  const { busy, error, run } = useAction()
  const answer = (what: string) => run(async () => { await call('doubles/' + what, { keep: pair.keep.id, drop: pair.drop.id }); onDone() })
  return <li className="ask"><h3>Is this the same payment twice?</h3><ul className="plainlist">{([[pair.keep, 'From the bank'], [pair.drop, 'Added by hand']] as const).map(([e, from]) => <li key={e.id}>
    <span><button type="button" className="plain" onClick={() => onOpen(e.id)}>{e.payee}</button><small>{from}, {day(e.happened_on)}, {e.account}</small></span><span className={tone(e)}>{amountOf(e)}</span></li>)}</ul>
    <Problem>{error}</Problem><div className="actions"><button disabled={busy} onClick={() => answer('same')}>Yes, keep one</button><button disabled={busy} onClick={() => answer('different')}>No, two payments</button></div></li>
}

/** One payment and its likely answers. An answer is saved with one tap, and holds for the payee unless the tick is taken off. */
export function SortCard({ entry: e, lists, onOpen, onDone }: { entry: Entry; lists: Lists; onOpen: () => void; onDone: (said: string) => Promise<unknown> }) {
  const [always, setAlways] = useState(true)
  const { busy, error, run } = useAction()
  const pick = (category_id: string) => run(async () => {
    await call(`entries/${e.id}`, { payee: always && !e.payee_known ? e.payee : null, category_id, note: e.note, remember: always }, 'PATCH')
    await onDone(lists.categories.find((c) => c.id === category_id)!.name)
  })
  return <div className="sort"><div className="one"><span className="who"><b>{e.payee}</b><small>{day(e.happened_on, true)}, {e.account}</small></span><span className="big">{paid(e)}</span></div>
    <Chips options={likely(lists.categories, e.category_kind ?? 'spending')} disabled={busy} onPick={pick} onElse={onOpen} />
    <label className="check"><input type="checkbox" checked={always} onChange={(event) => setAlways(event.target.checked)} /><span>Always for {e.payee}</span></label>
    <Problem>{error}</Problem></div>
}

export function PaymentSheet({ question, lists, onClose, onDone }: { question?: Question; lists: Lists; onClose: () => void; onDone: () => void }) {
  const s = question?.suggestion ?? null
  const accounts = lists.accounts.filter((a) => !a.closed)
  const holding = (direction: string) => lists.categories.find((c) => c.to_sort && c.kind === (direction === 'credit' ? 'income' : 'spending'))?.id ?? ''
  const [form, setForm] = useState(() => ({
    account_id: accountFor(s, lists)?.id ?? (accounts.length === 1 ? accounts[0]!.id : ''), direction: s?.direction ?? 'debit' as 'debit' | 'credit',
    amount: s?.minor ? decimal(s.minor) : '', currency: s?.currency ?? 'INR', day: s?.day ?? now(), payee: s?.payee ?? '', category_id: holding(s?.direction ?? 'debit'), note: '',
  }))
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part })
  const { busy, error, run } = useAction()
  return <Sheet title={question ? 'Add from this email' : 'Add an entry'} onClose={onClose}>
    {question && <ShowEmail id={question.email_id} />}
    {!accounts.length && <p>Add an account in Settings first.</p>}
    <form onSubmit={submit(() => run(async () => { await call(question ? `emails/${question.email_id}/payment` : 'entries', form); onDone(); onClose() }))}>
      <Choice legend="Direction" value={form.direction} options={[['debit', 'Money out'], ['credit', 'Money in']]} onChange={(direction) => set({ direction, category_id: holding(direction) })} />
      <Field label={form.currency === 'INR' ? 'Amount in rupees' : `Amount in ${form.currency}`}>{(id) => <input id={id} inputMode="decimal" required pattern="[0-9][0-9,]*(\.[0-9]{1,2})?" title="Digits, with up to two after the point"
        value={form.amount} onChange={(e) => set({ amount: e.target.value })} />}</Field>
      <Field label="Date">{(id) => <input id={id} type="date" required max={now()} value={form.day} onChange={(e) => set({ day: e.target.value })} />}</Field>
      <Field label="Account">{(id) => <select id={id} required value={form.account_id} onChange={(e) => set({ account_id: e.target.value })}>
        {!form.account_id && <option value="">Choose</option>}{accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>}</Field>
      <Field label={form.direction === 'debit' ? 'Paid to' : 'Received from'}>{(id) => <input id={id} list="payees" required maxLength={120} value={form.payee} onChange={(e) => set({ payee: e.target.value })} />}</Field>
      <Field label="Category">{(id) => <CategorySelect id={id} value={form.category_id} onChange={(category_id) => set({ category_id })} categories={lists.categories} />}</Field>
      <Field label="Note">{(id) => <textarea id={id} rows={2} maxLength={2000} value={form.note} onChange={(e) => set({ note: e.target.value })} />}</Field>
      <Problem>{error}</Problem>
      <button className="main" disabled={busy}>Add to ledger</button>
    </form>
  </Sheet>
}

export function QuestionCard({ question: q, lists, onDone }: { question: Question; lists: Lists; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const { busy, error, run } = useAction()
  const s = q.suggestion
  const account = accountFor(s, lists)
  const dismiss = () => run(async () => { await call(`emails/${q.email_id}/not-a-payment`, {}); onDone() })
  const amount = s?.minor && s.currency ? (s.currency === 'INR' ? money(s.minor) : foreign(s.minor, s.currency)) : null
  const add = () => run(async () => {
    await call(`emails/${q.email_id}/payment`, {
      account_id: account!.id, direction: s!.direction, amount: decimal(s!.minor!), currency: s!.currency, day: s!.day, payee: s!.payee, note: '',
      category_id: lists.categories.find((c) => c.to_sort && c.kind === (s!.direction === 'credit' ? 'income' : 'spending'))!.id,
    })
    onDone()
  })
  if (q.result === 'suspicious') return <li className="ask bad alarm">
    <Alert>Suspicious email</Alert>
    <p>“{q.subject}” names {q.sender}, but your mail provider says it did not come from there. Nothing was entered. Do not open its links.</p>
    <Problem>{error}</Problem>
    <div className="actions"><button disabled={busy} onClick={dismiss}>Dismiss</button><ShowEmail id={q.email_id} label="Show its text" /></div>
  </li>
  return <li className="ask">
    <h3>{amount ? `${amount} ${s?.direction === 'credit' ? 'from' : 'to'} ${s?.payee || 'an unknown name'}` : q.subject || 'Email without a subject'}</h3>
    <p>{REASONS[q.reason] ?? 'The app could not read this one'}. {s?.last4 && <>{s.bank ?? 'Number'} ending {s.last4}. </>}<small>{q.sender}{q.arrived && ', ' + moment(q.arrived)}</small></p>
    <Problem>{error}</Problem>
    <div className="actions">
      {account && s?.payee && s.minor && s.direction && s.day && <button className="main" disabled={busy} onClick={add}>Add to ledger</button>}
      <button onClick={() => setOpen(true)}>{amount ? 'Change details' : 'Fill in details'}</button>
      <button disabled={busy} onClick={dismiss}>Not a payment</button>
      <ShowEmail id={q.email_id} />
    </div>
    {open && <PaymentSheet question={q} lists={lists} onClose={() => setOpen(false)} onDone={onDone} />}
  </li>
}
