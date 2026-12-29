import { useState } from 'react'
import { call, day, money, typed, type Balances, type Choices, type Detail, type Entry, type Lists, type Other, type SharedItem, type SharedWith } from './api'
import { EntrySheet } from './entries'
import { CaretRight, Money, Plus } from './icons'
import { Choice, Face, Field, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

const now = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
/** Rupees as typed, in paise. Nothing if it is not an amount. */
const paiseOf = (text: string) => { const found = /^(\d{1,12})(?:\.(\d{1,2}))?$/.exec(text.replaceAll(',', '').trim()); return found ? Number(found[1]) * 100 + Number((found[2] ?? '').padEnd(2, '0')) : null }
const AMOUNT = { inputMode: 'decimal', pattern: '[0-9][0-9,]*(\\.[0-9]{1,2})?', title: 'Digits, with up to two after the point' } as const
export const standing = (paise: number) => (paise > 0 ? 'owes you' : paise < 0 ? 'you owe' : 'settled up')
const tone = (paise: number) => (paise > 0 ? 'amount in' : 'amount')
const face = (o: { name: string; color: string | null }) => ({ name: o.name, color: o.color ?? '' })

/** Who a payment is split with, by a key that a new name has too. */
type Pick = { key: string; name: string; send: { person_id?: string; guest_id?: string; name?: string } }

function SplitForm({ entry, split, choices, onDone, onCancel }: { entry: Entry; split: Detail['split']; choices: Choices; onDone: () => void; onCancel: () => void }) {
  const total = -(entry.paise ?? 0)
  const [added, setAdded] = useState<Pick[]>([])
  const before = (split?.shares ?? []).map((s) => (s.person_id ? { key: s.person_id, name: s.name, send: { person_id: s.person_id } } : { key: s.guest_id!, name: s.name, send: { guest_id: s.guest_id! } }))
  const people: Pick[] = [...choices.people.map((p) => ({ key: p.id, name: p.name, send: { person_id: p.id } })), ...choices.guests.map((g) => ({ key: g.id, name: g.name, send: { guest_id: g.id } }))]
  const all = [...people, ...before.filter((b) => !people.some((p) => p.key === b.key)), ...added]
  const [chosen, setChosen] = useState(() => new Set(before.map((b) => b.key)))
  const mineBefore = entry.my_share ?? 0
  const [me, setMe] = useState(!split || mineBefore > 0)
  const with_ = all.filter((p) => chosen.has(p.key))
  const each = Math.floor(total / Math.max(1, with_.length + (me ? 1 : 0)))
  const wasEven = !split || split.shares.every((s) => Math.abs(s.paise - split.shares[0]!.paise) <= 100 && (!mineBefore || Math.abs(s.paise - mineBefore) <= 100))
  const [way, setWay] = useState<'even' | 'exact'>(wasEven ? 'even' : 'exact')
  const [amounts, setAmounts] = useState<Record<string, string>>(() => Object.fromEntries((split?.shares ?? []).map((s) => [s.person_id ?? s.guest_id!, typed(s.paise)])))
  const [name, setName] = useState('')
  const { busy, error, run } = useAction()
  // The paise that do not divide stay with the payer, or go to the first one when the payer has no share.
  const shares = with_.map((p, i) => (way === 'even' ? each + (!me && i === 0 ? total - each * with_.length : 0) : paiseOf(amounts[p.key] ?? '') ?? 0))
  const mine = total - shares.reduce((sum, s) => sum + s, 0)
  const toggle = (keys: string[], on: boolean) => setChosen((old) => { const next = new Set(old); keys.forEach((k) => (on ? next.add(k) : next.delete(k))); return next })
  const add = () => {
    const clean = name.trim().replace(/\s+/g, ' ')
    if (!clean) return
    const there = all.find((p) => !p.send.person_id && p.name.toLowerCase() === clean.toLowerCase())
    if (!there) setAdded([...added, { key: 'new ' + clean, name: clean, send: { name: clean } }])
    toggle([there?.key ?? 'new ' + clean], true)
    setName('')
  }
  const problem = !with_.length ? '' : shares.some((s) => s <= 0) ? 'Everybody you ticked needs an amount.' : mine < 0 ? `The shares are ${money(mine)} more than the payment.` : !me && way === 'exact' && mine > 0 ? `${money(mine)} is not shared out yet.` : ''
  return <form className="splitter" onSubmit={submit(() => run(async () => {
    await call(`shared/entries/${entry.id}/split`, { mine, shares: with_.map((p, i) => ({ ...p.send, paise: shares[i] })) })
    onDone()
  }))}>
    {choices.groups.length > 0 && <div className="actions" role="group" aria-label="Tick everybody in a group">{choices.groups.map((g) => <button key={g.id} type="button" onClick={() => toggle(g.people, true)}>Everybody in {g.name}</button>)}</div>}
    <fieldset className="picks"><legend>Split with</legend>
      {all.map((p) => <label className="check" key={p.key}><input type="checkbox" checked={chosen.has(p.key)} onChange={(e) => toggle([p.key], e.target.checked)} /><span>{p.name}{!p.send.person_id && <small> guest</small>}</span></label>)}
      {!all.length && <p className="quiet">Nobody yet. Type a name below, or invite people to a group under Settings.</p>}</fieldset>
    <div className="inline"><Field label="Someone without an account" hint="Any name. Only you see your guests.">{(id, hint) => <input id={id} aria-describedby={hint} maxLength={60} autoComplete="off" value={name} onChange={(e) => setName(e.target.value)}
      onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }} />}</Field><button type="button" disabled={!name.trim()} onClick={add}><Plus size={18} weight="bold" aria-hidden="true" /> Add guest</button></div>
    <label className="check"><input type="checkbox" checked={me} onChange={(e) => setMe(e.target.checked)} /><span>Part of it was for me</span></label>
    <Choice legend="How" value={way} onChange={setWay} options={[['even', 'Equally'], ['exact', 'Exact amounts']]} />
    {with_.length > 0 && <dl className="lines">{with_.map((p, i) => <div key={p.key}><dt>{way === 'exact' ? <label htmlFor={'share ' + p.key}>{p.name}</label> : p.name}</dt>
      <dd>{way === 'exact' ? <input id={'share ' + p.key} {...AMOUNT} required placeholder="0" value={amounts[p.key] ?? ''} onChange={(e) => setAmounts({ ...amounts, [p.key]: e.target.value })} /> : money(shares[i]!)}</dd></div>)}
      {(me || mine < 0) && <div><dt>You</dt><dd>{mine < 0 ? 'Nothing left' : money(mine)}</dd></div>}</dl>}
    <p className="quiet">Only your own part counts as your spending. People with an account see the shop, the date, the total and their share.</p>
    <Problem>{error || problem}</Problem>
    <div className="actions"><button className="main" disabled={busy || !with_.length || !!problem}>{split ? 'Save split' : 'Split payment'}</button><button type="button" onClick={onCancel}>Cancel</button></div>
  </form>
}

/** On the page of a payment: who it is split with, or whom it pays back. */
export function SharedPart({ detail, start, onChange }: { detail: Detail; start?: 'split'; onChange: () => void }) {
  const { entry, split, paid_back } = detail
  const [open, setOpen] = useState<'split' | 'back' | undefined>(start)
  const choices = useLoad<Choices>(open === 'split' ? 'shared/choices' : null)
  const { busy, error, run } = useAction()
  if (!entry.paise || entry.state === 'removed' || entry.state === 'closed') return null
  const done = () => { setOpen(undefined); onChange() }
  const undo = (path: string) => run(async () => { await call('shared/' + path, {}); onChange() })
  return <section className="shared"><h3>Shared costs</h3>
    {open === 'split' ? <Loaded load={choices}>{(c) => <SplitForm entry={entry} split={split} choices={c} onDone={done} onCancel={() => setOpen(undefined)} />}</Loaded>
      : open === 'back' ? <Repay entry={entry} onDone={done} onCancel={() => setOpen(undefined)} />
        : split ? <><dl className="lines">{split.shares.map((s) => <div key={s.person_id ?? s.guest_id}><dt>{s.name}{s.guest_id && <small> guest</small>}</dt><dd>{money(s.paise)}</dd></div>)}<div><dt>You</dt><dd>{money(entry.my_share ?? 0)}</dd></div></dl>
          <Problem>{error}</Problem><div className="actions"><button type="button" onClick={() => setOpen('split')}>Change split</button><button type="button" disabled={busy} onClick={() => undo(`splits/${split.id}/remove`)}>Take split off</button></div></>
          : paid_back ? <><p>{entry.paise > 0 ? `${paid_back.name} paid you back with this.` : `This paid ${paid_back.name} back.`}</p><Problem>{error}</Problem>
            <button type="button" disabled={busy} onClick={() => undo(`paid-back/${paid_back.id}/remove`)}>It was for something else</button></>
            : <div className="actions">{entry.paise < 0 && entry.category_kind === 'spending' && <button type="button" onClick={() => setOpen('split')}>Split this payment</button>}
              <button type="button" onClick={() => setOpen('back')}>{entry.paise > 0 ? 'Someone paid me back' : 'I paid someone back'}</button></div>}
  </section>
}

/** Says whom a payment in the ledger pays back. */
function Repay({ entry, onDone, onCancel }: { entry: Entry; onDone: () => void; onCancel: () => void }) {
  const load = useLoad<Balances>('shared')
  const { busy, error, run } = useAction()
  const pay = (o: Other) => run(async () => { await call(`shared/entries/${entry.id}/paid-back`, o.guest ? { guest_id: o.id } : { person_id: o.id }); onDone() })
  return <><p className="quiet">{(entry.paise ?? 0) > 0 ? 'Who paid you back? It then no longer counts as income.' : 'Whom did you pay back? It stays in your spending, because it is your share of what they paid.'}</p><Problem>{error}</Problem>
    <Loaded load={load}>{({ people }) => people.length ? <ul className="plainlist">{people.map((p) => <li key={p.id}><span><b>{p.name}</b><small>{p.paise ? `${standing(p.paise)} ${money(p.paise)}` : 'settled up'}</small></span>
      <button type="button" disabled={busy} aria-label={'Choose ' + p.name} onClick={() => pay(p)}>Choose</button></li>)}</ul> : <p>You have not shared a cost with anybody yet.</p>}</Loaded>
    <button type="button" onClick={onCancel}>Cancel</button></>
}

function SettleForm({ other, paise, onDone }: { other: Other; paise: number; onDone: () => void }) {
  const [form, setForm] = useState({ way: paise < 0 ? 'me' : 'them' as 'me' | 'them', amount: paise ? typed(Math.abs(paise)) : '', day: now() })
  const [twice, setTwice] = useState(false)
  const { busy, error, run } = useAction()
  const save = (another: boolean) => run(async () => {
    try {
      await call('shared/paid-back', { ...(other.guest ? { guest_id: other.id } : { person_id: other.id }), paise: paiseOf(form.amount), they_paid: form.way === 'them', day: form.day, another })
    } catch (problem) { setTwice((problem as { status?: number }).status === 409); throw problem }
    onDone()
  })
  return <form onSubmit={submit(() => save(false))}>
    <Choice legend="Who paid" value={form.way} onChange={(way) => setForm({ ...form, way })} options={[['them', `${other.name} paid me`], ['me', `I paid ${other.name}`]]} />
    <Field label="Amount in rupees">{(id) => <input id={id} {...AMOUNT} required value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />}</Field>
    <Field label="Date">{(id) => <input id={id} type="date" required max={now()} value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} />}</Field>
    <p className="quiet">This is for cash. If the bank reported the payment, open it in the Ledger and choose who it pays back, so that it is not counted twice.</p>
    <Problem>{error}</Problem><div className="actions"><button className="main" disabled={busy}>Record it</button>{twice && <button type="button" disabled={busy} onClick={() => save(true)}>This is another one</button>}</div>
  </form>
}

function itemText(i: SharedItem, name: string) {
  if (i.what === 'paid_back') return i.paise < 0 ? `${name} paid you back` : `You paid ${name} back`
  return i.title ?? 'Unknown'
}
function PersonSheet({ id, onClose, onChange, onEntry }: { id: string; onClose: () => void; onChange: () => void; onEntry: (id: string) => void }) {
  const load = useLoad<SharedWith>('shared/with/' + id)
  const [open, setOpen] = useState<'settle' | 'name'>()
  const [name, setName] = useState('')
  const { busy, error, run } = useAction()
  const refresh = () => { setOpen(undefined); void load.reload(); onChange() }
  return <Sheet title={load.data?.other.name ?? 'Shared costs'} onClose={onClose}><Loaded load={load}>{({ other, paise, items, more }) => <>
    <p className="total"><span className={tone(paise)}>{money(paise)}</span></p>
    <p className="quiet">{paise > 0 ? `${other.name} owes you this.` : paise < 0 ? `You owe ${other.name} this.` : 'You are settled up.'}{other.guest && ' A guest, on your list only.'}</p>
    {open === 'settle' ? <SettleForm other={other} paise={paise} onDone={refresh} />
      : open === 'name' ? <form onSubmit={submit(() => run(async () => { await call('shared/guests/' + other.id, { name }, 'PATCH'); refresh() }))}><Field label="Name">{(fid) => <input id={fid} required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />}</Field><button className="main" disabled={busy}>Save</button></form>
        : <div className="actions"><button className="main" onClick={() => setOpen('settle')}>Settle up</button>{other.guest && <button onClick={() => { setName(other.name); setOpen('name') }}>Rename</button>}
          {other.guest && !items.length && <button disabled={busy} onClick={() => run(async () => { await call(`shared/guests/${other.id}/remove`, {}); onChange(); onClose() })}>Remove guest</button>}</div>}
    <Problem>{error}</Problem>
    <h3>What it is made of</h3>
    <ul className="plainlist">{items.map((i) => <li key={i.id}>
      <span><b>{itemText(i, other.name)}</b><small>{day(i.day)}{i.what === 'split' && `, ${money(i.total)} in all, ${i.paise > 0 ? 'paid by you' : `paid by ${other.name}`}`}{i.what === 'paid_back' && !i.mine && `, recorded by ${other.name}`}</small></span>
      <span className={tone(i.paise)}>{i.paise > 0 ? '+' : '−'}{money(i.paise)}</span>
      {i.entry_id ? <button className="plain" onClick={() => onEntry(i.entry_id!)}>See payment</button>
        : i.mine && <button className="plain" disabled={busy} aria-label={`Remove: ${itemText(i, other.name)}, ${money(i.paise)}`} onClick={() => run(async () => { await call(`shared/${i.what === 'split' ? 'splits' : 'paid-back'}/${i.id}/remove`, {}); refresh() })}>Remove</button>}
    </li>)}</ul>
    {!items.length && <p className="quiet">Nothing yet.</p>}
    {more && <p className="quiet">Older ones are not listed, but they are in the balance.</p>}
  </>}</Loaded></Sheet>
}

function GuestPaid({ guests, onClose, onDone }: { guests: { id: string; name: string }[]; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({ name: '', title: '', day: now(), total: '', mine: '' })
  const set = (part: Partial<typeof form>) => setForm({ ...form, ...part })
  const { busy, error, run } = useAction()
  return <Sheet title="A guest paid for me" onClose={onClose}>
    <p className="quiet">For people without an account. Someone with an account splits their own payment, and you see it here.</p>
    <datalist id="guests">{guests.map((g) => <option key={g.id} value={g.name} />)}</datalist>
    <form onSubmit={submit(() => run(async () => { await call('shared/guest-paid', { name: form.name, title: form.title, day: form.day, total: paiseOf(form.total), mine: paiseOf(form.mine) }); onDone(); onClose() }))}>
      <Field label="Who paid">{(id) => <input id={id} list="guests" required maxLength={60} autoComplete="off" value={form.name} onChange={(e) => set({ name: e.target.value })} />}</Field>
      <Field label="What for">{(id) => <input id={id} required maxLength={120} value={form.title} onChange={(e) => set({ title: e.target.value })} />}</Field>
      <Field label="Date">{(id) => <input id={id} type="date" required max={now()} value={form.day} onChange={(e) => set({ day: e.target.value })} />}</Field>
      <Field label="Whole amount in rupees">{(id) => <input id={id} {...AMOUNT} required value={form.total} onChange={(e) => set({ total: e.target.value })} />}</Field>
      <Field label="Your share in rupees">{(id) => <input id={id} {...AMOUNT} required value={form.mine} onChange={(e) => set({ mine: e.target.value })} />}</Field>
      <Problem>{error}</Problem><button className="main" disabled={busy}>Add</button></form>
  </Sheet>
}

export function SharedPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const load = useLoad<Balances>('shared', 30)
  const [person, setPerson] = useState<string>()
  const [entry, setEntry] = useState<string>()
  const [adding, setAdding] = useState(false)
  const done = () => { void load.reload(); reloadLists() }
  return <><div className="head"><h1>Shared costs</h1>
    <button className="main" onClick={() => setAdding(true)}><Plus size={18} weight="bold" aria-hidden="true" /> A guest paid for me</button></div>
    <Loaded load={load}>{({ people, owed, owing }) => <>
      <section className="panel sums" aria-label="Sums"><dl><div><dt>You are owed</dt><dd className="grand">{money(owed)}</dd></div><div><dt>You owe</dt><dd className="grand">{money(owing)}</dd></div></dl></section>
      <div className="split"><section className="card pad"><h2>Who owes whom</h2>
        {people.length ? <ul className="links">{people.map((p) => <li key={p.id}><button className="link" onClick={() => setPerson(p.id)}><Face person={face(p)} /><span><b>{p.name}</b><small>{p.guest ? 'Guest, ' : ''}{standing(p.paise)}</small></span>
          {p.paise !== 0 && <span className={tone(p.paise)}>{money(p.paise)}</span>}<CaretRight size={16} aria-hidden="true" /></button></li>)}</ul>
          : <p className="quiet"><Money size={20} aria-hidden="true" /> Nothing is shared yet.</p>}</section>
      <aside><section className="card pad"><h2>Split a payment</h2><p className="quiet">Open it in the <a href="#/ledger">Ledger</a> and choose Split it. Only your own part then counts as your spending.</p></section></aside></div>
      {adding && <GuestPaid guests={people.filter((p) => p.guest)} onClose={() => setAdding(false)} onDone={done} />}
    </>}</Loaded>
    {person && <PersonSheet id={person} onClose={() => setPerson(undefined)} onChange={done} onEntry={(id) => { setPerson(undefined); setEntry(id) }} />}
    {entry && <EntrySheet id={entry} lists={lists} onClose={() => setEntry(undefined)} onChange={done} />}
  </>
}
