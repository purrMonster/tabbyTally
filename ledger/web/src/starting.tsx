import { useState } from 'react'
import { call, whole, type Lists } from './api'
import { CaretLeft, Plus } from './icons'
import { Field, Loaded, Problem, submit, useAction, useLoad } from './ui'

type Payee = { key: string; name: string; n: number; paise: number }
type Proposal = { done: boolean; reading: boolean; nameless: number; unplaced: Payee[]; unused: string[]; groups: { key: string; name: string; category_id: string | null; payees: Payee[] }[] }
type Group = { key: string; name: string; category_id: string | null; on: boolean }

const payments = (n: number) => `${n.toLocaleString('en-IN')} payment${n === 1 ? '' : 's'}`
const FIRST = 12

/** Categories worked out from past payments. Nothing is saved until the button at the end. */
export function StartingPage({ lists, reloadLists }: { lists: Lists; reloadLists: () => void }) {
  const load = useLoad<Proposal>('starting')
  const [done, setDone] = useState<{ categories: number; payments: number; removed: number }>()
  if (done) return <><div className="head"><h1>Your categories are ready</h1></div>
    <div className="card pad" role="status"><p>{payments(done.payments)} sorted. {done.categories === 1 ? '1 new category' : `${done.categories} new categories`}{done.removed > 0 && `, ${done.removed} unused removed`}.</p>
      <p>The next payment to any of these names is sorted by itself. You can still change each one in the ledger.</p>
      <div className="actions"><a className="button main" href="#/ledger">Open the ledger</a><a className="button" href="#/ledger/sort">See what is still to sort</a></div></div></>
  return <><a className="to-list" href="#/settings/categories"><CaretLeft size={16} weight="bold" aria-hidden="true" />Categories</a><div className="head"><h1>Categories from your payments</h1></div>
    <Loaded load={load}>{(data) => <Review data={data} lists={lists} onDone={(result) => { setDone(result); reloadLists(); scrollTo(0, 0) }} />}</Loaded></>
}

function Review({ data, lists, onDone }: { data: Proposal; lists: Lists; onDone: (result: { categories: number; payments: number; removed: number }) => void }) {
  const [groups, setGroups] = useState<Group[]>(data.groups.map(({ key, name, category_id }) => ({ key, name, category_id, on: true })))
  // Where each payee goes: the key of a group, or '' for staying in To sort.
  const [where, setWhere] = useState<Record<string, string>>(Object.fromEntries(data.groups.flatMap((g) => g.payees.map((p) => [p.key, g.key]))))
  const [remove, setRemove] = useState(true)
  const [all, setAll] = useState(false)
  const { busy, error, run } = useAction()
  const payees = [...data.groups.flatMap((g) => g.payees), ...data.unplaced]
  if (!payees.length) return <div className="card pad"><p>There is nothing to work with yet. Every payment is sorted, or none has been read.</p><div className="actions"><a className="button" href="#/settings/categories">Back to categories</a></div></div>
  const others = lists.categories.filter((c) => c.kind === 'spending' && !c.to_sort && !groups.some((g) => g.category_id === c.id))
  const change = (key: string, part: Partial<Group>) => setGroups(groups.map((g) => (g.key === key ? { ...g, ...part } : g)))
  const move = (keys: string[], to: string) => {
    const chosen = others.find((c) => c.id === to)
    if (chosen) setGroups([...groups, { key: chosen.id, name: chosen.name, category_id: chosen.id, on: true }])
    setWhere({ ...where, ...Object.fromEntries(keys.map((k) => [k, to])) })
  }
  const add = () => {
    const key = 'new' + Date.now()
    setGroups([...groups, { key, name: '', category_id: null, on: true }])
    requestAnimationFrame(() => document.getElementById('name-' + key)?.focus())
  }
  const inside = (key: string) => payees.filter((p) => where[p.key] === key)
  const count = (some: Payee[]) => some.reduce((n, p) => n + p.n, 0)
  const sum = (some: Payee[]) => some.reduce((n, p) => n + p.paise, 0)
  const used = groups.filter((g) => g.on && inside(g.key).length)
  const sorted = count(used.flatMap((g) => inside(g.key)))
  const unused = data.unused.filter((name) => !used.some((g) => g.name.trim().toLowerCase() === name.toLowerCase()))
  const label = (g: Group) => g.name.trim() || 'New category'
  const options = (skip?: string) => <>{groups.filter((g) => g.key !== skip).map((g) => <option key={g.key} value={g.key}>{label(g)}</option>)}
    {others.length > 0 && <optgroup label="Your other categories">{others.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>}</>
  const row = (p: Payee) => <li key={p.key}><span><b>{p.name}</b><small>{payments(p.n)}, {whole(p.paise)}</small></span>
    <select aria-label={`Category for ${p.name}`} value={where[p.key] ?? ''} onChange={(e) => move([p.key], e.target.value)}><option value="">Leave in To sort</option>{options()}</select></li>
  // What starts without a place keeps its row when it gets one, so that the list does not jump under the finger.
  const loose = [...data.unplaced, ...data.groups.flatMap((g) => g.payees).filter((p) => !where[p.key])]
  const shown = all ? loose : loose.slice(0, FIRST)
  return <form className="starting" onSubmit={submit(() => run(async () => onDone(await call('starting', {
    groups: used.map((g) => ({ name: g.name, category_id: g.category_id, payees: inside(g.key).map((p) => p.key) })), remove_unused: remove && unused.length > 0 }))))}>
    <p>These fit what you have paid for so far. Rename them, untick what you do not want, and move a payee that is in the wrong place. Nothing changes until you apply it.</p>
    {data.reading && <p className="mark" role="status">Your mail is still being read. Wait until it is done, so that all your payments count.</p>}
    <section aria-labelledby="proposed"><div className="head"><h2 id="proposed">Proposed categories</h2><button type="button" onClick={add}><Plus size={18} weight="bold" aria-hidden="true" /> Add a category</button></div>
      <ul className="groups">{groups.map((g) => { const some = inside(g.key)
        return <li className={g.on ? 'card pad' : 'card pad off'} key={g.key}>
          <div className="top-line"><label className="check"><input type="checkbox" checked={g.on} onChange={(e) => change(g.key, { on: e.target.checked })} /><span className="sr">Use {label(g)}</span></label>
            {g.category_id ? <h3>{g.name}<small>You have this one already</small></h3>
              : <input id={'name-' + g.key} aria-label="Name of the category" placeholder="Name" required={g.on && some.length > 0} disabled={!g.on} maxLength={60} value={g.name} onChange={(e) => change(g.key, { name: e.target.value })} />}
            <p><b className="amount">{whole(sum(some))}</b><small>{payments(count(some))}</small></p></div>
          {some.length > 0 ? <details><summary>{some.length === 1 ? '1 payee' : `${some.length} payees`}<span className="quiet">{some.slice(0, 3).map((p) => p.name).join(', ')}{some.length > 3 && ` and ${some.length - 3} more`}</span></summary>
            <Field label="Move all of them">{(id) => <select id={id} value="" onChange={(e) => move(some.map((p) => p.key), e.target.value)}><option value="" disabled>Choose where</option>{options(g.key)}</select>}</Field>
            <ul className="plainlist">{some.map(row)}</ul></details> : <p className="quiet">No payees yet. Choose this category beside one of them.</p>}</li> })}</ul>
      {!groups.length && <p className="quiet">None of the names says what it was for. Add a category, then choose it beside the payees below.</p>}</section>
    {loose.length > 0 && <section aria-labelledby="loose"><h2 id="loose">Not sure about these</h2><p className="quiet">The name does not say what it was for. What you leave here stays in To sort.</p>
      <ul className="plainlist card">{shown.map(row)}</ul>{loose.length > shown.length && <button type="button" onClick={() => setAll(true)}>Show {loose.length - shown.length} more</button>}</section>}
    {data.nameless > 0 && <p className="quiet">{payments(data.nameless)} without any name {data.nameless === 1 ? 'stays' : 'stay'} in To sort.</p>}
    <section aria-labelledby="apply"><h2 id="apply">Apply</h2>
      {unused.length > 0 && <label className="check"><input type="checkbox" checked={remove} onChange={(e) => setRemove(e.target.checked)} />
        <span>Remove the starting categories you have not used: {unused.join(', ')}<small>A new kind of shop then waits in To sort until you choose.</small></span></label>}
      <Problem>{error}</Problem>
      <div className="actions"><button className="main" disabled={busy || !used.length}>{busy ? 'Sorting…' : `Apply and sort ${payments(sorted)}`}</button>
        {!data.done && <button type="button" disabled={busy} onClick={() => run(async () => { await call('starting/skip', {}); location.hash = '#/today' })}>No, thanks</button>}</div></section>
  </form>
}
