import { useState } from 'react'
import { call, date, dateBlock, day, moment, nextDay, typed, weekday, whole, type Ahead, type AheadAccount, type Item, type Limits, type Line, type Lists, type Plan } from './api'
import { Plus } from './icons'
import { LimitCards } from './limits'
import { BalanceLine } from './line'
import { Amount } from './month'
import { Alert, Choice, Field, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

const KINDS: [string, string][] = [['bill', 'A bill or regular payment'], ['card', 'A card bill'], ['loan', 'A loan instalment'], ['in', 'Money coming in'], ['move', 'A move between my accounts'],
  ['everyday', 'Everyday spending, a month'], ['date', 'Only a date to remember']]
const EVERY: [string, string][] = [['once', 'Once'], ['week', 'Every week'], ['month', 'Every month'], ['quarter', 'Every three months'], ['year', 'Every year']]
const often = (every: string) => EVERY.find(([key]) => key === every)![1]
const MONEY = '[0-9][0-9,]*([.][0-9]{1,2})?'

export function PlanSheet({ plan, accounts, today, onClose, onDone }: { plan?: Plan; accounts: AheadAccount[]; today: string; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({
    name: plan?.name ?? '', kind: plan?.kind ?? 'bill', account_id: plan ? plan.account_id ?? '' : accounts[0]?.id ?? '', to_account_id: plan?.to_account_id ?? '', amount: typed(plan?.paise ?? null), careful: typed(plan?.careful_paise ?? null),
    every: plan?.every ?? 'month', first_on: plan?.first_on ?? today, last_on: plan?.last_on ?? '', weekend: plan?.weekend ?? 'same', remind_days: String(plan?.remind_days ?? 3), note: plan?.note ?? '',
  })
  const { busy, error, run } = useAction()
  const set = (change: Partial<typeof form>) => setForm({ ...form, ...change })
  const money = form.kind !== 'date', everyday = form.kind === 'everyday', income = form.kind === 'in'
  const save = () => run(async () => {
    const body = { ...form, account_id: form.account_id || null, to_account_id: form.kind === 'move' ? form.to_account_id || null : null, amount: money ? form.amount : null, careful: money && form.careful ? form.careful : null,
      last_on: form.last_on || null, remind_days: Number(form.remind_days) || 0 }
    await call(plan ? 'plans/' + plan.id : 'plans', body, plan ? 'PUT' : 'POST')
    onDone(); onClose()
  })
  const choose = (label: string, value: string, change: (id: string) => void, none?: string) => <Field label={label}>{(id) => <select id={id} value={value} required={!none} onChange={(e) => change(e.target.value)}>
    {none ? <option value="">{none}</option> : !value && <option value="">Choose</option>}{accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>}</Field>
  return <Sheet title={plan ? 'Change every time' : 'Add a date'} onClose={onClose}><form onSubmit={submit(save)}>
    <Field label="What is it?">{(id) => <select id={id} value={form.kind} onChange={(e) => set({ kind: e.target.value })}>{KINDS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>}</Field>
    <Field label="Name">{(id) => <input id={id} required maxLength={120} value={form.name} onChange={(e) => set({ name: e.target.value })} />}</Field>
    {money && <>
      <Field label={everyday ? 'Rupees a month' : 'Usual amount in rupees'}>{(id) => <input id={id} required inputMode="decimal" pattern={MONEY} value={form.amount} onChange={(e) => set({ amount: e.target.value })} />}</Field>
      <Field label={income ? 'Careful amount, if it could be less' : 'Careful amount, if it could be more'} hint={income ? 'The careful line counts this instead. Use 0 for money that may not come.' : 'The careful line counts this instead.'}>
        {(id, hint) => <input id={id} aria-describedby={hint} inputMode="decimal" pattern={MONEY} value={form.careful} onChange={(e) => set({ careful: e.target.value })} />}</Field>
      {choose(form.kind === 'move' ? 'From' : income ? 'Arrives in' : 'Paid from', form.account_id, (account_id) => set({ account_id }), form.kind === 'move' ? undefined : 'Not decided, leave it out of the line')}
      {form.kind === 'move' && choose('To', form.to_account_id, (to_account_id) => set({ to_account_id }))}</>}
    {!everyday && <Field label="How often">{(id) => <select id={id} value={form.every} onChange={(e) => set({ every: e.target.value })}>{EVERY.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>}</Field>}
    <Field label={form.every === 'once' && !everyday ? 'Day' : 'First day'} hint={everyday ? undefined : form.every === 'month' ? 'Pick the 31st for the last day of every month.' : undefined}>
      {(id, hint) => <input id={id} aria-describedby={hint} type="date" required value={form.first_on} onChange={(e) => set({ first_on: e.target.value })} />}</Field>
    {(form.every !== 'once' || everyday) && <Field label="Last day, if it ends">{(id) => <input id={id} type="date" min={form.first_on} value={form.last_on} onChange={(e) => set({ last_on: e.target.value })} />}</Field>}
    {!everyday && <><Field label="If it falls on a weekend">{(id) => <select id={id} value={form.weekend} onChange={(e) => set({ weekend: e.target.value })}><option value="same">Keep the day</option><option value="before">Friday before</option><option value="after">Monday after</option></select>}</Field>
      <Field label="Show it on Today this many days before">{(id) => <input id={id} type="number" min={0} max={90} required value={form.remind_days} onChange={(e) => set({ remind_days: e.target.value })} />}</Field></>}
    <Field label="Note">{(id) => <textarea id={id} rows={2} maxLength={2000} value={form.note} onChange={(e) => set({ note: e.target.value })} />}</Field>
    <Problem>{error}</Problem><button className="main" disabled={busy}>{plan ? 'Save changes' : 'Add'}</button>
    {plan && <div><button type="button" className="plain danger" disabled={busy} onClick={() => run(async () => { await call(`plans/${plan.id}/remove`, {}); onDone(); onClose() })}>Remove every time</button></div>}
  </form></Sheet>
}

function ItemSheet({ item, today, where, onEvery, onClose, onDone }: { item: Item; today: string; where?: string; onEvery: () => void; onClose: () => void; onDone: () => void }) {
  const [amount, setAmount] = useState(typed(item.paise))
  const [on, setOn] = useState(item.day)
  const [paidOn, setPaidOn] = useState(item.late ? item.day : today)
  const { busy, error, run } = useAction()
  const mark = (state: Item['state'], when: string | null) => run(async () => { await call(`plans/${item.plan_id}/mark`, { due_on: item.due_on, state, amount: amount || null, day: when }); onDone(); onClose() })
  const open = item.state === 'open', only = item.kind === 'date'
  return <Sheet title={item.name} onClose={onClose}>
    <p>{day(item.day, true)}. {often(item.every)}{where && `, ${where}`}.</p>{item.note && <p className="quiet">{item.note}</p>}
    {item.state === 'seen' && <p>The ledger has a payment that matches this one.</p>}
    {!open && item.state !== 'seen' && <><p>You said this {item.state === 'paid' ? (only ? 'is done' : `was ${item.kind === 'in' ? 'received' : 'paid'}`) : 'will not happen'}.</p><Problem>{error}</Problem><button disabled={busy} onClick={() => mark('open', null)}>Undo</button></>}
    {open && <><h3>{only ? 'Done?' : item.kind === 'in' ? 'Has it arrived?' : 'Already paid?'}</h3>
      <form className="inline" onSubmit={submit(() => mark('paid', paidOn))}><Field label="On">{(id) => <input id={id} type="date" required max={today} value={paidOn} onChange={(e) => setPaidOn(e.target.value)} />}</Field><button className="main" disabled={busy}>{only ? 'Done' : item.kind === 'in' ? 'It arrived' : 'Paid'}</button></form>
      <h3>This time only</h3><form onSubmit={submit(() => mark('open', on))}>
        {!only && <Field label="Amount in rupees">{(id) => <input id={id} required inputMode="decimal" pattern={MONEY} value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>}
        <Field label="Day">{(id) => <input id={id} type="date" required value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
        <Problem>{error}</Problem><div className="actions"><button disabled={busy}>Save this time</button><button type="button" disabled={busy} onClick={() => mark('skipped', null)}>It will not happen</button></div></form></>}
    <button className="plain" onClick={onEvery}>Change every time</button>
  </Sheet>
}

function BalancesSheet({ accounts, onClose, onDone }: { accounts: AheadAccount[]; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState(() => Object.fromEntries(accounts.map((a) => [a.id, { balance: '', floor: typed(a.floor) }])))
  const { busy, error, run } = useAction()
  const set = (id: string, change: { balance?: string; floor?: string }) => setForm({ ...form, [id]: { ...form[id]!, ...change } })
  const save = () => run(async () => {
    for (const a of accounts) {
      const { balance, floor } = form[a.id]!
      if (balance) await call(`accounts/${a.id}/balance`, { amount: balance })
      if (floor && floor !== typed(a.floor)) await call(`accounts/${a.id}/floor`, { amount: floor })
    }
    onDone(); onClose()
  })
  return <Sheet title="Balances today" onClose={onClose}><p className="quiet">Read them from your bank apps. Leave one empty to keep it as it is. Put a minus in front if the account is overdrawn.</p><form onSubmit={submit(save)}>
    {accounts.map((a) => <fieldset className="pair" key={a.id}><legend>{a.name}</legend>
      <Field label="Balance now" hint={a.counted_at ? `Last typed ${moment(a.counted_at)}: ${whole(a.counted!)}` : undefined}>{(id, hint) => <input id={id} aria-describedby={hint} inputMode="text" pattern={'-?' + MONEY} value={form[a.id]!.balance} onChange={(e) => set(a.id, { balance: e.target.value })} />}</Field>
      <Field label="Keep at least">{(id) => <input id={id} inputMode="decimal" pattern={MONEY} value={form[a.id]!.floor} onChange={(e) => set(a.id, { floor: e.target.value })} />}</Field></fieldset>)}
    <Problem>{error}</Problem><button className="main" disabled={busy}>Save balances</button></form></Sheet>
}

/** What to do about a low day, in one sentence a person can act on. */
export function shortfall(account: { name: string } & Partial<Pick<Line, 'short_on' | 'short_by' | 'lowest' | 'dip' | 'floor'>>, today: string) {
  const { short_on, short_by, lowest, dip, floor } = account
  if (!short_on || !lowest || !dip) return undefined
  const until = short_on <= today ? 'now' : `by ${date(nextDay(short_on, -1))}`
  return { title: short_on <= today ? `${account.name} is under ${whole(floor!)} already` : `${account.name} goes under ${whole(floor!)} on ${date(short_on)}`,
    text: `By the careful line it falls to ${whole(dip.paise)} on ${date(dip.day)}. ${whole(short_by!)} more ${until} would cover that.${lowest.paise < dip.paise ? ` It goes lower again, to ${whole(lowest.paise)}, on ${date(lowest.day)}.` : ''}` }
}

/** With `today`, the day is written out under the name, for a short list with nothing to line it up with. */
export function ItemRow({ item, names, today, onOpen, onDone }: { item: Item; today?: string; names: Map<string, string>; onOpen: (item: Item) => void; onDone: () => void }) {
  const { busy, error, run } = useAction()
  const over = item.state !== 'open'
  const [on, dow] = dateBlock(item.day)
  const said = { seen: 'Paid, seen in the ledger', paid: item.kind === 'date' ? 'Done' : item.kind === 'in' ? 'Arrived' : 'Paid', skipped: 'Not happening', open: '' }[item.state]
  const detail = [today && dueWords(item, today).replace(/^on /, '').replace(/^t/, 'T'), said || (item.late ? 'Past its day' : ''), !today && item.account_id && names.get(item.account_id), item.changed && 'amount set for this time'].filter(Boolean).join(', ')
  // One tap when it is due about now. A late one opens, because the day it was paid matters.
  const tick = () => (item.late ? onOpen(item) : run(async () => { await call(`plans/${item.plan_id}/mark`, { due_on: item.due_on, state: 'paid', amount: item.changed ? typed(item.paise) : null }); onDone() }))
  return <li className={over ? 'over' : undefined}><button className="link" onClick={() => onOpen(item)}>{!today && <span className="on"><b>{on}</b><small>{dow}</small></span>}<span><b>{item.name}</b>{detail && <small className={item.late && !over ? 'mark' : undefined}>{detail}</small>}</span>
    {item.paise !== null && <span className={item.kind === 'in' ? 'amount in' : 'amount'}>{item.kind === 'in' && '+'}{whole(item.paise)}</span>}</button>
    {!over && (item.late || item.soon) && <button disabled={busy} onClick={tick} aria-label={`${item.kind === 'in' ? 'Arrived' : item.kind === 'date' ? 'Done' : 'Paid'}: ${item.name}`}>{item.kind === 'in' ? 'Arrived' : item.kind === 'date' ? 'Done' : 'Paid'}</button>}<Problem>{error}</Problem></li>
}

/** Opens the right sheet for one time or for every time, wherever the item is shown. */
export function useItemSheets(data: Ahead | undefined, names: Map<string, string>, onDone: () => void) {
  const [item, setItem] = useState<Item>()
  const [plan, setPlan] = useState<string>()
  const chosen = data?.plans.find((p) => p.id === plan)
  const sheets = data && <>{item && <ItemSheet item={item} today={data.today} where={item.account_id ? names.get(item.account_id) : undefined} onEvery={() => { setPlan(item.plan_id); setItem(undefined) }} onClose={() => setItem(undefined)} onDone={onDone} />}
    {chosen && <PlanSheet plan={chosen} accounts={data.accounts} today={data.today} onClose={() => setPlan(undefined)} onDone={onDone} />}</>
  return { openItem: setItem, openPlan: setPlan, sheets }
}

export const accountNames = (lists: Lists) => new Map(lists.accounts.map((a) => [a.id, a.name]))

export function AheadPage({ lists }: { lists: Lists }) {
  const [days, setDays] = useState('45')
  const load = useLoad<Ahead>('ahead?days=' + days, 60)
  const [chosen, setChosen] = useState('')
  const [adding, setAdding] = useState(false)
  const [balances, setBalances] = useState(false)
  const names = accountNames(lists)
  const done = () => void load.reload()
  const limits = useLoad<Limits>('limits', 60)
  const { openItem, openPlan, sheets } = useItemSheets(load.data, names, done)
  return <>
    <div className="head far"><h1>Ahead</h1><Choice bare legend="How far" value={days} options={[['30', '30 days'], ['45', '45 days'], ['90', '90 days']]} onChange={setDays} />
      <button className="main" onClick={() => setAdding(true)}><Plus size={18} weight="bold" aria-hidden="true" /> Add a date</button></div>
    <Loaded load={load}>{(data) => {
      const lines = data.accounts.filter((a) => a.now !== null) as (AheadAccount & Line)[]
      // Start with the account that needs attention first.
      const worst = [...lines].sort((a, b) => (b.short_by - a.short_by) || (a.lowest.paise - b.lowest.paise))[0]
      const account = lines.find((a) => a.id === chosen)
      const together = chosen === 'all' && data.together
      const view = together ? { ...together, name: 'All accounts together' } : account ?? worst
      const mine = view && data.items.filter((i) => (together ? i.account_id && lines.some((l) => l.id === i.account_id) : i.account_id === (view as AheadAccount).id || i.to_account_id === (view as AheadAccount).id))
      const months = [...Map.groupBy(data.items, (i) => (i.late && i.state === 'open' ? 'late' : i.day.slice(0, 7)))].filter(([key]) => key === 'late' || key >= data.today.slice(0, 7))
      const everyday = data.plans.filter((p) => p.kind === 'everyday')
      const warnings = lines.map((a) => ({ id: a.id, ...shortfall(a, data.today) })).filter((w) => w.title)
      return <>
        {lines.length > 1 && <div className="controls"><Field label="Account">{(id) => <select id={id} value={together ? 'all' : (view as AheadAccount).id} onChange={(e) => setChosen(e.target.value)}>{lines.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}<option value="all">All together</option></select>}</Field></div>}
        {view ? <section className="panel" aria-label={view.name}><div className="sum"><p>{view.name}, lowest on {date(view.lowest.day)}</p><p className="grand">{view.lowest.paise < 0 && '−'}<Amount paise={view.lowest.paise} /></p>
          <dl><div><dt>Now</dt><dd>{whole(view.now)}</dd></div><div><dt>Likely lowest</dt><dd>{whole(view.likely_lowest.paise)}</dd></div></dl></div><BalanceLine line={view} items={mine!} name={view.name} /></section>
          : <section className="panel start"><div><h2>Start with today’s balances</h2><p>Type what each account holds now. The app adds your pay, bills and instalments day by day and shows the tightest day before it comes.</p>
            {data.accounts.length ? <button className="main" onClick={() => setBalances(true)}>Type balances</button> : <a className="button main" href="#/settings/accounts">Add an account first</a>}</div></section>}
        <div className="split"><div>
          {warnings.length > 0 && <section aria-label="Low days"><ul className="asks">{warnings.map((w) => <li className="ask bad" key={w.id}><Alert>{w.title}</Alert><p>{w.text}</p></li>)}</ul></section>}
          <section className="card pad"><h2>Coming up</h2>{months.length ? months.map(([key, items]) => <div className="day" key={key}><header><h3>{key === 'late' ? 'Past its day' : new Date(key + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })}</h3></header>
            <ul className="due">{items.map((i) => <ItemRow key={i.plan_id + i.due_on} item={i} names={names} onOpen={openItem} onDone={done} />)}</ul></div>) : <p className="quiet">Nothing typed in yet. Add your pay, rent, card bills, instalments and renewals.</p>}</section>
        </div><aside>
          {limits.data && limits.data.limits.length > 0 && limits.data.started && <LimitCards data={limits.data} />}
          <section className="card pad"><div className="head"><h2>Balances</h2>{data.accounts.length > 0 && <button onClick={() => setBalances(true)}>Update</button>}</div><ul className="plainlist">{data.accounts.map((a) => <li key={a.id}><span><b>{a.name}</b>
            <small>{a.counted_at ? `Typed ${moment(a.counted_at)}${a.followed ? ', kept up by bank emails' : ''}` : 'No balance typed, not in the line'}</small></span>{a.now !== null && <span className="amount">{whole(a.now)}</span>}</li>)}</ul></section>
          {everyday.length > 0 && <section className="card pad"><h2>Everyday spending</h2><ul className="due">{everyday.map((p) => <li key={p.id}><button className="link" onClick={() => openPlan(p.id)}><span><b>{p.name}</b><small>A month, spread over its days</small></span><span className="amount">{whole(p.paise!)}</span></button></li>)}</ul></section>}
          {data.later.length > 0 && <section className="card pad"><h2>Later</h2><ul className="due">{data.later.map((l) => <li key={l.plan_id}><button className="link" onClick={() => openPlan(l.plan_id)}><span><b>{l.name}</b><small>{day(l.day)}{l.every !== 'once' && `, ${often(l.every).toLowerCase()}`}</small></span>
            {l.paise !== null && <span className="amount">{whole(l.paise)}</span>}</button></li>)}</ul></section>}
        </aside></div>
        {adding && <PlanSheet accounts={data.accounts} today={data.today} onClose={() => setAdding(false)} onDone={done} />}
        {balances && <BalancesSheet accounts={data.accounts} onClose={() => setBalances(false)} onDone={done} />}
        {sheets}
      </>
    }}</Loaded>
  </>
}

export const dueWords = (item: Item, today: string) => (item.day === today ? 'today' : item.day === nextDay(today) ? 'tomorrow' : `on ${weekday(item.day)}, ${date(item.day)}`)
