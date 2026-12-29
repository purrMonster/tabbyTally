import { useRef, useState } from 'react'
import { call, date, Failure, moment, whole, type Detail, type Lists, type Ping, type Reminders } from './api'
import { EntryList, EntrySheet } from './entries'
import { FilePdf, Paperclip } from './icons'
import { Field, Heading, Loaded, Problem, submit, useAction, useLoad } from './ui'

const BIGGEST = 10 * 1024 * 1024

async function send(entry: string, file: File) {
  if (file.size > BIGGEST) throw new Failure('That file is over 10 MB. Take a smaller photo.', 413)
  let response: Response
  try {
    response = await fetch(`/api/entries/${entry}/bills`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-File-Name': encodeURIComponent(file.name) }, body: file })
  } catch {
    throw new Failure('The file did not arrive. Check the connection and try again.', 0)
  }
  if (response.ok) return
  if (response.status === 401) window.dispatchEvent(new Event('signed-out'))
  const data = await response.json().catch(() => null)
  throw new Failure(typeof data?.detail === 'string' ? data.detail : 'That did not work. Try again.', response.status)
}

/** The bills of one payment. Adding one is never required. */
export function Bills({ detail, onChange }: { detail: Detail; onChange: () => void }) {
  const { entry, bills } = detail
  const input = useRef<HTMLInputElement>(null)
  const [removing, setRemoving] = useState<string>()
  const { busy, error, run } = useAction()
  const add = (files: File[]) => files.length > 0 && run(async () => { try { for (const file of files) await send(entry.id, file) } finally { onChange() } })
  return <section aria-label="Bill" className="bill"><h3>Bill</h3>
    {detail.wants_bill && <p className="quiet">No bill or note yet. Add either one, or say that there is none.</p>}
    {bills.length > 0 && <ul className="files">{bills.map((b) => <li key={b.id}>
      {b.kind === 'application/pdf' ? <a className="button" href={`/api/bills/${b.id}`} download={b.name}><FilePdf size={20} aria-hidden="true" /><span>{b.name}</span></a>
        : <a className="photo" href={`/api/bills/${b.id}`} target="_blank" rel="noreferrer"><img src={`/api/bills/${b.id}`} alt={`Bill: ${b.name}`} /></a>}
      <small>Added {moment(b.added_at)}</small>
      {removing === b.id ? <div className="actions"><button className="danger" disabled={busy} onClick={() => run(async () => { await call(`bills/${b.id}/remove`, {}); setRemoving(undefined); onChange() })}>Delete this bill</button>
        <button onClick={() => setRemoving(undefined)}>Keep it</button></div> : <button className="plain" aria-label={`Remove ${b.name}`} onClick={() => setRemoving(b.id)}>Remove</button>}</li>)}</ul>}
    <Problem>{error}</Problem>
    <input ref={input} type="file" hidden multiple accept="image/jpeg,image/png,image/webp,application/pdf" onChange={(e) => { /* A copy: clearing the field also empties its own list. */ const files = [...e.target.files ?? []]; e.target.value = ''; void add(files) }} />
    <div className="actions"><button disabled={busy} onClick={() => input.current?.click()}><Paperclip size={18} aria-hidden="true" /> {busy ? 'Working…' : bills.length ? 'Add another' : 'Add a photo or PDF'}</button>
      {detail.wants_bill && <button disabled={busy} onClick={() => run(async () => { await call(`entries/${entry.id}/no-bill`, {}); onChange() })}>There is no bill</button>}</div>
  </section>
}

export function RemindersPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const load = useLoad<Reminders>('reminders', 30)
  const [entry, setEntry] = useState<string>()
  return <><div className="head"><h1>Reminders</h1><a href="#/settings/reminders">Messages through meowGram</a></div>
    <Loaded load={load}>{(r) => <div className="split pages"><section className="card pad"><h2>Payments without a bill or a note</h2>
        <p className="quiet">From the last {r.days} days. Open one to add either.</p>
        {r.payments.length ? <EntryList entries={r.payments} onOpen={setEntry} /> : <p>Nothing is missing.</p>}</section>
      <aside>
      {r.limits.length > 0 && <section className="card pad"><h2>Limits passed</h2><ul className="plainlist">{r.limits.map((l) => <li key={l.id}><span><b>{l.name}</b><small>{whole(l.used)} spent of {whole(l.share)} until {date(l.last)}</small></span>
        <span className="amount">{whole(l.used - l.share)} over</span></li>)}</ul></section>}
      <section className="card pad"><h2>How it works</h2><p className="quiet">A bill is a photo or a PDF. If there is none, say so in the payment. You can also leave it: after {r.days} days it goes from this list.</p></section></aside></div>}</Loaded>
    {entry && <EntrySheet more id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={() => { void load.reload(); reloadLists() }} />}</>
}

const PROBLEMS: Record<string, string> = {
  not_set_up: 'the address or the bot’s login is missing or not usable', refused: 'meowGram refused the bot’s login, or its bots are switched off', busy: 'meowGram asked to wait', no_answer: 'meowGram did not answer', not_accepted: 'meowGram did not accept the message',
  no_chat: 'meowGram has no chat with you. Open meowGram, and if you left the chat with the bot, start one with it. Then send this again', too_old: 'this meowGram cannot open private chats yet. It needs version 3.2.0',
}
const overdue = (p: Ping) => Date.now() - Date.parse(p.next_try) > 120_000
const state = (p: Ping) => p.state === 'sent' ? `Sent ${moment(p.sent_at!)}` : p.state === 'failed' ? `Not sent: ${PROBLEMS[p.problem!] ?? 'it did not work'}`
  : p.problem ? `Trying again ${moment(p.next_try)}: ${PROBLEMS[p.problem] ?? 'it did not work yet'}` : overdue(p) ? 'Not tried yet: the part of this app that sends messages is busy or not running' : 'On its way'

function LastMessages({ pings, onDone }: { pings: Ping[]; onDone: () => void }) {
  const { busy, error, run } = useAction()
  return <><h3>Last messages</h3><Problem>{error}</Problem><ul className="plainlist">{pings.map((p) => <li key={p.id}><span><b>{p.text.replace(/ https?:\S+$/, '')}</b><small>{state(p)}</small></span>
    {p.state !== 'sent' && p.problem && <button type="button" disabled={busy} onClick={() => run(async () => { await call(`pings/${p.id}/again`, {}); onDone() })}>{p.state === 'failed' ? 'Send again' : 'Try now'}</button>}</li>)}</ul></>
}

function PingForm({ data, onDone }: { data: Reminders; onDone: () => void }) {
  const [form, setForm] = useState({ bills: data.settings.bills, limits: data.settings.limits, evening: data.settings.evening_below ? String(data.settings.evening_below / 100) : '' })
  const [saved, setSaved] = useState(false)
  const set = (part: Partial<typeof form>) => { setForm({ ...form, ...part }); setSaved(false) }
  const { busy, error, run } = useAction()
  return <form className="card pad pings" onSubmit={submit(() => run(async () => { await call('pings', { bills: form.bills, limits: form.limits, evening_below: form.evening.trim() || null }, 'PUT'); setSaved(true); onDone() }))}>
    <label className="check"><input type="checkbox" checked={form.bills} onChange={(e) => set({ bills: e.target.checked })} /><span>When a payment has no bill or note. Again after one day and after three.</span></label>
    <label className="check"><input type="checkbox" checked={form.limits} onChange={(e) => set({ limits: e.target.checked })} /><span>When a spending limit is passed</span></label>
    <Field label="Hold payments under this many rupees for the evening" hint="Leave it empty to hear about every payment at once. Smaller ones come together at 9 pm.">{(id, hint) =>
      <input id={id} aria-describedby={hint} inputMode="decimal" pattern="[0-9][0-9,]*(\.[0-9]{1,2})?" title="Digits, with up to two after the point" value={form.evening} onChange={(e) => set({ evening: e.target.value })} />}</Field>
    <Problem>{error}</Problem>
    <div className="actions"><button className="main" disabled={busy}>Save</button><button type="button" disabled={busy} onClick={() => run(async () => { await call('pings/test', {}); onDone() })}>Send a test message</button></div>
    {saved && <p role="status">Saved.</p>}
  </form>
}

export function PingSettings() {
  const load = useLoad<Reminders>('reminders', 5)
  return <><Heading title="Reminders">Messages through meowGram. They carry your name and a count, never a shop or an amount. Nothing is sent between 11 pm and 8 am.</Heading>
    <p><a href="#/reminders">See what is missing now</a></p>
    <Loaded load={load}>{(data) => <>
      {data.possible && <p>{data.private ? 'Yours come in a private chat between you and the bot.' : 'Yours go to a room that others can read. To get them in a private chat, ask the person who runs this app to connect your account to the sign-in that meowGram uses.'}</p>}
      {data.possible ? <PingForm data={data} onDone={() => void load.reload()} />
        : <p className="card pad">This app is not connected to meowGram yet. The person who runs it can do that on the server: the app’s README says how. Until then, reminders are only on the Reminders page.</p>}
      {data.pings.length > 0 && <LastMessages pings={data.pings} onDone={() => void load.reload()} />}</>}</Loaded></>
}
