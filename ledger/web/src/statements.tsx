import { useState } from 'react'
import { Failure, call, day, money } from './api'
import { Field, Heading, Loaded, Problem, submit, useAction, useLoad } from './ui'

type Waiting = { email_id: string; subject: string; sender: string; arrived: string }
type Added = { id: string; name: string; account: string; first_day: string; last_day: string; closing: number; lines: number; added: number }
type Line = { id?: string; day: string; payee: string; paise: number }
type Source = { email_id?: string; name?: string; data?: string; password: string }
type Look = { locked: true } | {
  locked: false; name: string; bank: string; product: 'card' | 'account'; last4: string; first: string; last: string; opening: number; closing: number; account: { id: string; name: string } | null
  already: boolean; lines: number; known: number; found: number; completed: number; named: number; new: Line[]; extra: Line[] }
type Open = Exclude<Look, { locked: true }> & { source: Source; key: string }

const several = (n: number, one: string, many = one + 's') => `${n.toLocaleString('en-IN')} ${n === 1 ? one : many}`
const base64 = (file: File) => new Promise<string>((done, fail) => { const r = new FileReader(); r.onload = () => done(String(r.result).replace(/^[^,]*,/, '')); r.onerror = () => fail(new Failure('That file could not be read.', 0)); r.readAsDataURL(file) })
const Lines = ({ rows }: { rows: Line[] }) => <ul className="plainlist">{rows.map((l, n) => <li key={n}><span><b>{l.payee}</b><small>{day(l.day)}</small></span><span className={l.paise > 0 ? 'amount in' : 'amount'}>{money(l.paise)}</span></li>)}</ul>

function Preview({ s, onAdd, onLeave, busy }: { s: Open; onAdd: () => void; onLeave: () => void; busy: boolean }) {
  return <li className="ask"><h3>{s.account?.name ?? `${s.bank} ${s.product} ${s.last4}`}</h3><p className="quiet">{day(s.first)} to {day(s.last)}. Its {several(s.lines, 'line')} add up to the bank’s own total.</p>
    {s.already ? <p>This statement is in the app already.</p> : <><ul className="facts">
      {s.found > 0 && <li>{several(s.found, 'payment')} the app has will be confirmed{s.named > 0 && `, and ${several(s.named, 'of them gets', 'of them get')} the shop’s name`}.</li>}
      {s.completed > 0 && <li>{several(s.completed, 'payment')} in another currency will get the amount in rupees.</li>}
      {s.new.length > 0 && <li>{several(s.new.length, 'payment')} will be added, because no email told of {s.new.length === 1 ? 'it' : 'them'}.</li>}
      {s.known > 0 && <li>{several(s.known, 'line')} came with another statement already.</li>}
      {!s.account && <li>This account is new here and will be added.</li>}</ul>
      {s.new.length > 0 && <details><summary>See what will be added</summary><Lines rows={s.new} /></details>}
      {s.extra.length > 0 && <details><summary>{several(s.extra.length, 'payment')} in the app, but not on this statement</summary><p className="quiet">These stay as they are. One from the last days may come with the next statement, and one that was cancelled may never come.</p><Lines rows={s.extra} /></details>}</>}
    <div className="actions">{!s.already && <button className="main" disabled={busy} onClick={onAdd}>Add this statement</button>}<button disabled={busy} onClick={onLeave}>{s.already ? 'Close' : 'Not now'}</button></div></li>
}

/** Statements: opened here, shown, and used only when the person says so. */
export function Statements({ reloadLists }: { reloadLists: () => void }) {
  const load = useLoad<{ waiting: Waiting[]; statements: Added[] }>('statements')
  const [password, setPassword] = useState('')
  const [open, setOpen] = useState<Open[]>([])
  const [told, setTold] = useState('')
  const [back, setBack] = useState('')
  const { busy, error, run } = useAction()
  const read = async (sources: Source[]) => {
    const found: Open[] = [], problems: string[] = []
    let locked = 0
    for (const [n, source] of sources.entries()) {
      setTold(`Opening ${n + 1} of ${sources.length}…`)
      try {
        const look = await call<Look>('statements/look', source)
        if (look.locked) locked++
        else found.push({ ...look, source, key: source.email_id ?? source.name! })
      } catch (e) { problems.push(`${source.name ?? 'One statement'}: ${e instanceof Failure ? e.message : 'could not be read.'}`) }
    }
    // Oldest first, so that each one finds what the one before has added.
    setOpen((now) => [...now.filter((o) => !found.some((f) => f.key === o.key)), ...found].sort((a, b) => a.first.localeCompare(b.first)))
    setTold([found.length > 0 && `${several(found.length, 'statement')} opened.`, locked > 0 && `${several(locked, 'is', 'are')} locked with ${password ? 'another' : 'a'} password.`].filter(Boolean).join(' '))
    if (problems.length) throw new Failure(problems.join(' '), 400)
  }
  const add = (some: Open[]) => run(async () => {
    let added = 0, confirmed = 0
    for (const s of some) {
      const done = await call<{ added: number; found: number; completed: number }>('statements', { ...s.source, account_id: s.account?.id ?? null })
      added += done.added; confirmed += done.found + done.completed
      setOpen((now) => now.filter((o) => o.key !== s.key))
    }
    setTold(`${several(added, 'payment')} added and ${confirmed.toLocaleString('en-IN')} confirmed. Names and categories follow within a minute.`)
    void load.reload(); reloadLists()
  })
  const fresh = open.filter((o) => !o.already)
  return <><Heading title="Statements">A statement confirms what the app has read from alerts, adds what no email told of, and gives the shop’s name where the alert hid it. Nothing is ever added twice.</Heading>
    <Loaded load={load}>{({ waiting, statements }) => <>
      <div className="card pad"><Field label="Password of the statement" hint="Only for a locked PDF. The bank’s email says what it is made of. It is used once and not kept.">{(id, hint) => <input id={id} aria-describedby={hint} type="password" autoComplete="off" maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
        {waiting.length > 0 && <form className="apart" onSubmit={submit(() => run(() => read(waiting.map((w) => ({ email_id: w.email_id, password })))))}><button className="main" disabled={busy}>{waiting.length === 1 ? 'Open the emailed statement' : `Open the ${waiting.length} emailed statements`}</button></form>}
        <Field label="Or choose files" hint="Card statements from HDFC Bank, ICICI Bank and Axis Bank as PDF. HDFC Bank accounts as the text file from NetBanking, Axis Bank accounts as CSV.">{(id, hint) => <input id={id} aria-describedby={hint} type="file" multiple accept=".pdf,.txt,.csv,application/pdf,text/plain,text/csv" disabled={busy}
          onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ''; if (files.length) void run(async () => read(await Promise.all(files.map(async (f) => ({ name: f.name, data: await base64(f), password }))))) }} />}</Field>
        <p role="status">{told}</p><Problem>{error}</Problem></div>
      {open.length > 0 && <section aria-labelledby="opened"><h3 id="opened">Check before you add</h3>{fresh.length > 1 && <button disabled={busy} onClick={() => add(fresh)}>Add all {fresh.length}</button>}
        <ul className="asks">{open.map((s) => <Preview key={s.key} s={s} busy={busy} onAdd={() => add([s])} onLeave={() => setOpen((now) => now.filter((o) => o.key !== s.key))} />)}</ul></section>}
      {waiting.length > 0 && <section aria-labelledby="mailed"><h3 id="mailed">From your mailboxes</h3><ul className="plainlist">{waiting.map((w) => <li key={w.email_id}><span><b>{w.subject}</b><small>{day(w.arrived.slice(0, 10))}</small></span>
        <button disabled={busy} aria-label={`Leave out: ${w.subject}`} onClick={() => run(async () => { await call('statements/skip', { email_id: w.email_id }); void load.reload() })}>Leave out</button></li>)}</ul></section>}
      {statements.length > 0 && <section aria-labelledby="added"><h3 id="added">Added</h3><ul className="plainlist">{statements.map((s) => <li key={s.id}><span><b>{s.account}</b><small>{day(s.first_day)} to {day(s.last_day)}, {several(s.lines, 'line')}, {s.added} added</small></span>
        {back === s.id ? <span className="actions"><button disabled={busy} onClick={() => run(async () => { await call(`statements/${s.id}/undo`, {}); setBack(''); setTold('Taken back. What it had added is removed from the ledger.'); void load.reload(); reloadLists() })}>Yes, take it back</button><button onClick={() => setBack('')}>Keep</button></span>
          : <button disabled={busy} aria-label={`Take back: ${s.account}, ${day(s.first_day)}`} onClick={() => setBack(s.id)}>Take back</button>}</li>)}</ul></section>}
    </>}</Loaded></>
}
