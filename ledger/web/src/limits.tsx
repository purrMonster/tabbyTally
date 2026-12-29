import { useState } from 'react'
import { call, date, moment, typed, weekday, whole, type Backups, type Limit, type Limits, type Lists } from './api'
import { CaretRight, Plus } from './icons'
import { Alert, Choice, Field, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

/** What the number means for the next few days, with one thing to do. */
function advice(l: Limit, today: string) {
  const days = Math.round((Date.parse(l.last) - Date.parse(today)) / 86400000) + 1
  const until = days === 1 ? 'today' : `the next ${days} days`
  if (l.every === 'year') return l.state === 'over' ? `The year’s ${whole(l.paise)} is spent. Raise it, or wait for January.` : l.state === 'close' ? `Ahead of an even pace, which would be ${whole(l.even!)} by now.` : `${whole(l.used)} of ${whole(l.paise)} spent this year.`
  const next = l.following ? `${l.every === 'week' ? 'Next week starts again with' : 'The week after gets'} ${whole(l.following)}.` : ''
  if (l.every === 'month' && l.period >= l.paise) return `This month’s ${whole(l.paise)} is spent${l.period > l.paise ? `, and ${whole(l.period - l.paise)} more` : ''}. ${l.following ? `The next days get ${whole(l.following)}.` : 'Nothing is left until the month ends.'}`
  if (l.state === 'over') return `Skip it for ${until}. ${next}`
  return l.state === 'close' ? `Almost all of ${whole(l.share)} is used. Make it last for ${until}.` : `${whole(l.used)} of ${whole(l.share)} used.`
}

/** Today says one thing about limits, and only when there is something to say. */
export function LimitNote({ data }: { data: Limits }) {
  // A month can be used up while this week, which then gets nothing, still looks fine.
  const spent = (l: Limits['limits'][number]) => l.every === 'month' && l.period >= l.paise
  const tight = data.started ? data.limits.filter((l) => l.state !== 'fine' || spent(l)).sort((a, b) => Number(b.state === 'over') - Number(a.state === 'over') || a.left - b.left) : []
  const l = tight[0]
  if (!l) return null
  const until = l.every === 'year' ? 'until 31\u00a0December' : l.last === data.today ? 'for today' : `until ${weekday(l.last)}`
  const title = spent(l) ? 'has used up its month' : l.state === 'over' ? 'is over its limit' : l.every === 'year' ? 'is going faster than planned' : 'is nearly at its limit'
  return <a className="note" href="#/ahead"><b>{l.name} {title}.</b><span>{spent(l) ? `${whole(l.period - l.paise)} more than the ${whole(l.paise)} planned.` : l.left < 0 ? `${whole(-l.left)} too much so far.` : `${whole(l.left)} left ${until}.`}{tight.length > 1 && ` ${tight.length - 1} more in Ahead.`}</span></a>
}

export function LimitCards({ data }: { data: Limits }) {
  const most = (l: Limit) => Math.max(1, ...l.weeks.map((w) => w.paise))
  return <section className="card pad" aria-labelledby="weekly"><div className="head"><h2 id="weekly">Left to spend</h2><a href="#/settings/limits">Change limits</a></div>
    <ul className="limits">{data.limits.map((l) => <li key={l.id} className={l.state}>
      <div className="left"><h3>{l.name}</h3><p><b>{whole(Math.abs(l.left))}</b> {l.left < 0 ? 'over' : 'left'}</p></div>
      <div className="gauge" aria-hidden="true"><i style={{ width: `${l.share > 0 ? Math.min(100, Math.max(0, (l.used / l.share) * 100)) : l.used > 0 ? 100 : 0}%` }} /></div>
      <p className="advice">{l.every === 'year' ? 'Until 31\u00a0December' : l.last === data.today ? 'For today' : `Until ${weekday(l.last)}`}. {advice(l, data.today)}</p>
      {l.every !== 'year' && l.weeks.some((w) => w.paise > 0) && <div className="weeks" role="img" aria-label={`Last four weeks: ${l.weeks.map((w) => whole(w.paise)).join(', ')}`}>{l.weeks.map((w) => <span key={w.first} title={`Week of ${date(w.first)}: ${whole(w.paise)}`}><i style={{ height: `${Math.max(3, (Math.max(0, w.paise) / most(l)) * 100)}%` }} /></span>)}<small>Last four weeks, most recent {whole(l.weeks[3]!.paise)}</small></div>}
    </li>)}</ul>
    {data.unsorted.n > 0 && <p className="advice">{data.unsorted.n} {data.unsorted.n === 1 ? 'payment' : 'payments'} this week, {whole(data.unsorted.paise)}, {data.unsorted.n === 1 ? 'is' : 'are'} still to sort and not counted here.</p>}
  </section>
}

function LimitSheet({ limit, lists, taken, onClose, onDone }: { limit?: Limit; lists: Lists; taken: Map<string, string>; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({ name: limit?.name ?? '', amount: typed(limit?.paise ?? null), every: limit?.every ?? 'month' as Limit['every'], category_ids: limit?.category_ids ?? [] })
  const { busy, error, run } = useAction()
  const toggle = (id: string) => setForm({ ...form, category_ids: form.category_ids.includes(id) ? form.category_ids.filter((c) => c !== id) : [...form.category_ids, id] })
  return <Sheet title={limit ? 'Change this limit' : 'Add a limit'} onClose={onClose}><form onSubmit={submit(() => run(async () => { await call(limit ? 'limits/' + limit.id : 'limits', form, limit ? 'PUT' : 'POST'); onDone(); onClose() }))}>
    <Field label="Name">{(id) => <input id={id} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
    <Field label="Rupees">{(id) => <input id={id} required inputMode="decimal" pattern="[0-9][0-9,]*([.][0-9]{1,2})?" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />}</Field>
    <Choice legend="For each" value={form.every} options={[['week', 'Week'], ['month', 'Month'], ['year', 'Year']]} onChange={(every) => setForm({ ...form, every })} />
    <p className="quiet">{form.every === 'month' ? 'Shared out week by week. A heavy week makes the next one smaller, so the month still fits.' : form.every === 'week' ? 'The same amount every week, Monday to Sunday.' : 'One pot for the year. Good for costs that come in lumps, such as the vet.'}</p>
    <fieldset className="picks"><legend>Categories that count</legend>{lists.categories.filter((c) => c.kind === 'spending' && !c.to_sort).map((c) => { const other = taken.get(c.id)
      return <label className="check" key={c.id}><input type="checkbox" disabled={!!other} checked={form.category_ids.includes(c.id)} onChange={() => toggle(c.id)} /><span>{c.name}{other && <small> counts towards {other}</small>}</span></label> })}</fieldset>
    <Problem>{error}</Problem><button className="main" disabled={busy || !form.category_ids.length}>{limit ? 'Save changes' : 'Add limit'}</button>
    {limit && <div><button type="button" className="plain danger" disabled={busy} onClick={() => run(async () => { await call(`limits/${limit.id}/remove`, {}); onDone(); onClose() })}>Remove this limit</button></div>}
  </form></Sheet>
}

export function LimitSettings({ lists }: { lists: Lists }) {
  const load = useLoad<Limits>('limits')
  const [open, setOpen] = useState<Limit | 'new'>()
  const every = { week: 'a week', month: 'a month', year: 'a year' }
  return <><div className="head"><h2>Limits</h2><button onClick={() => setOpen('new')}><Plus size={18} weight="bold" aria-hidden="true" /> Add a limit</button></div>
    <p className="quiet">Ahead shows what is left of each one, and Today tells you when one is nearly used up. They count your own payments only.</p>
    <Loaded load={load}>{(data) => <>{data.limits.length ? <ul className="card links">{data.limits.map((l) => { const counts = l.category_ids.map((id) => lists.categories.find((c) => c.id === id)?.name).filter(Boolean).join(', ')
      return <li key={l.id}><button className="link" onClick={() => setOpen(l)}><span><b>{l.name}</b>{counts !== l.name && <small>{counts}</small>}</span><span className="amount">{whole(l.paise)} {every[l.every]}</span><CaretRight size={16} aria-hidden="true" /></button></li> })}</ul> : <p>No limits yet. Start with the one or two groups that run over most often.</p>}
      {open && <LimitSheet limit={open === 'new' ? undefined : open} lists={lists} taken={new Map(data.limits.filter((l) => l !== open).flatMap((l) => l.category_ids.map((id) => [id, l.name])))} onClose={() => setOpen(undefined)} onDone={() => void load.reload()} />}</>}</Loaded></>
}

const size = (bytes: number) => (bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1e6).toFixed(1)} MB`)

export function BackupSettings() {
  const load = useLoad<Backups>('backups', 60)
  if (load.data?.elsewhere) return <><h2>Backups</h2><p>Copies of your records are made outside the app, by {load.data.elsewhere}. The app cannot see whether they worked, so check them there.</p><p className="quiet">Mailbox passwords are sealed inside them. After a restore on another computer they are typed in again.</p></>
  return <><h2>Backups</h2><p className="quiet">Every night this Mac saves a copy of your records, then opens it again to check that it works. If the Mac is asleep, the copy is made after it wakes.</p>
    <Loaded load={load}>{(data) => <>{data.late && <div className="ask bad"><Alert>{data.copies.length ? 'The last good copy is more than two days old' : 'No copy yet'}</Alert><p>Turn nightly copies on with <code>nightly.sh on</code> in the app’s ledger folder.</p></div>}
      {data.copies.length > 0 && <ul className="plainlist card">{data.copies.map((c) => <li key={c.taken_at}><span><b>{moment(c.taken_at)}</b><small>{c.file}, {size(c.bytes)}</small></span><span className={c.checked ? 'quiet' : 'mark'}>{c.checked ? 'Opened and checked' : 'Could not be opened'}</span></li>)}</ul>}
      <p className="quiet">The copies stay on this Mac. If the disk fails, they are lost with it, so copy one to another disk now and then. Mailbox passwords are sealed inside them.</p></>}</Loaded></>
}
