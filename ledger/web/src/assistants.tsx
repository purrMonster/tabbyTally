import { useState } from 'react'
import { call, day, moment } from './api'
import { CaretRight, Robot } from './icons'
import { Choice, Field, Heading, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

type Key = { id: string; name: string; detail: 'totals' | 'payments'; created_at: string; expires_at: string; last_used_at: string | null; ended: boolean }
const READS = { totals: 'Totals only', payments: 'Totals and single payments' }

function Copy({ label, text }: { label: string; text: string }) {
  const [done, setDone] = useState('')
  return <div className="field"><span className="label">{label}</span><pre className="secret" tabIndex={0}>{text}</pre>
    <button type="button" onClick={() => navigator.clipboard.writeText(text).then(() => setDone('Copied'), () => setDone('Select the text and copy it yourself'))}>Copy {label.split(' ')[0]!.toLowerCase()}</button>
    <small role="status">{done}</small></div>
}

function NewKey({ onMade }: { onMade: (key: string) => void }) {
  const [form, setForm] = useState({ name: '', detail: 'totals' as Key['detail'], days: '90' })
  const { busy, error, run } = useAction()
  return <form autoComplete="off" onSubmit={submit(() => run(async () => { const made = await call<{ key: string }>('assistants', { ...form, days: Number(form.days) }); onMade(made.key) }))}>
    <p>What the assistant reads is sent to the company that runs it, such as Anthropic for Claude. Choose the least it needs.</p>
    <Field label="Name" hint="So you know later which one it is.">{(id, hint) => <input id={id} aria-describedby={hint} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
    <Choice legend="What it can read" value={form.detail} options={[['totals', READS.totals], ['payments', READS.payments]]} onChange={(detail) => setForm({ ...form, detail })} />
    <p className="quiet">{form.detail === 'totals' ? 'Sums, limits, balances, and the names of your accounts and categories. Not who was paid, your notes or your planned dates.' : 'Everything in totals, and also who was paid, when and how much, your notes and your planned dates.'}</p>
    <Field label="Stops working after">{(id) => <select id={id} value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })}><option value="30">30 days</option><option value="90">90 days</option><option value="365">One year</option></select>}</Field>
    <Problem>{error}</Problem><button className="main" disabled={busy}>Make key</button></form>
}

export function Assistants() {
  const load = useLoad<{ keys: Key[] }>('assistants')
  const [open, setOpen] = useState<'new' | Key>()
  const [made, setMade] = useState('')
  const { busy, error, run } = useAction()
  const address = location.origin + '/mcp'
  const close = () => { setOpen(undefined); setMade('') }
  return <><Heading title="Assistants" action="Make a key" onAction={() => setOpen('new')}>A key lets an AI assistant, or a program of your own, read your ledger and answer questions about it. It can never change anything, and it never sees your emails, passwords or account numbers, or anyone else’s records.</Heading>
    <Loaded load={load}>{({ keys }) => keys.length ? <ul className="card links">{keys.map((k) => <li key={k.id}><button className="link" onClick={() => setOpen(k)}><span className="badge" aria-hidden="true"><Robot size={20} /></span>
      <span><b>{k.name}</b><small>{READS[k.detail]}. {k.ended ? 'Stopped working on' : 'Works until'} {day(new Date(k.expires_at).toLocaleDateString('en-CA'))}. {k.last_used_at ? `Last used ${moment(k.last_used_at)}.` : 'Not used yet.'}</small></span><CaretRight size={16} aria-hidden="true" /></button></li>)}</ul>
      : <p>No keys, so no assistant can read anything.</p>}</Loaded>
    {open === 'new' && !made && <Sheet title="Make a key" onClose={close}><NewKey onMade={(key) => { setMade(key); void load.reload() }} /></Sheet>}
    {made && <Sheet title="Your new key" onClose={close}><p>Copy it now. It is shown only this once. Anyone who has it can read what you chose, so keep it like a password.</p>
      <Copy label="Key" text={made} /><Copy label="Address" text={address} />
      <Copy label="Command for Claude Code" text={`claude mcp add --transport http tabbytally ${address} --header "Authorization: Bearer ${made}"`} />
      <button className="main" onClick={close}>Done</button></Sheet>}
    {open && open !== 'new' && <Sheet title={`Remove ${open.name}?`} onClose={close}><p>The assistant that uses this key can read nothing more from now on. What it has already read stays with it.</p><Problem>{error}</Problem>
      <div className="actions"><button className="danger" disabled={busy} onClick={() => run(async () => { await call(`assistants/${open.id}/remove`, {}); close(); void load.reload() })}>Remove key</button><button onClick={close}>Keep it</button></div></Sheet>}
  </>
}
