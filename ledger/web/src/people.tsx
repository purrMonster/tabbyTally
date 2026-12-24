import { useState } from 'react'
import { call, type Group, type Groups, type Hello, type Invitation, type Person } from './api'
import { Face, Field, Heading, Loaded, Problem, Sheet, submit, useAction, useLoad } from './ui'

export function InvitationCard({ invitation, onDone }: { invitation: Invitation; onDone: () => void }) {
  const { busy, error, run } = useAction()
  const answer = (join: boolean) => run(async () => { await call(`groups/${invitation.id}/answer`, { join }); onDone() })
  return <li className="ask"><h3>{invitation.invited_by ? `${invitation.invited_by} invites you to ${invitation.name}` : `You are invited to ${invitation.name}`}</h3>
    <p>The people in a group see each other’s names and share its categories. They see a payment of yours only if you split it with them: the shop, the date, the total and their share. Nobody sees your accounts, notes or emails.</p><Problem>{error}</Problem>
    <div className="actions"><button className="main" disabled={busy} onClick={() => answer(true)}>Join</button><button disabled={busy} onClick={() => answer(false)}>No, thanks</button></div></li>
}

function EditMe({ me, colors, onDone }: { me: Person; colors: string[]; onDone: () => void }) {
  const [form, setForm] = useState({ name: me.name, color: me.color })
  const { busy, error, run } = useAction()
  return <form onSubmit={submit(() => run(async () => { await call('me', form, 'PATCH'); onDone() }))}>
    <Field label="Name" hint={`Your username stays ${me.username}.`}>{(id, hint) => <input id={id} aria-describedby={hint} required maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
    <fieldset className="colors"><legend>Colour</legend><div>{colors.map((c) => <label key={c}><input type="radio" name="color" checked={form.color === c} onChange={() => setForm({ ...form, color: c })} />
      <span className={'face ' + c} aria-hidden="true">{form.name.slice(0, 1)}</span><span>{c[0]!.toUpperCase() + c.slice(1)}</span></label>)}</div></fieldset>
    <Problem>{error}</Problem><button className="main" disabled={busy}>Save</button></form>
}

function NewPassword({ me, onDone }: { me: Person; onDone: () => void }) {
  const [form, setForm] = useState({ current: '', password: '' })
  const { busy, error, run } = useAction()
  return <form onSubmit={submit(() => run(async () => { await call('password', form); onDone() }))}>
    <input className="sr" tabIndex={-1} aria-hidden="true" readOnly autoComplete="username" value={me.username} />
    <Field label="Current password">{(id) => <input id={id} type="password" required maxLength={200} autoComplete="current-password" value={form.current} onChange={(e) => setForm({ ...form, current: e.target.value })} />}</Field>
    <Field label="New password" hint="At least 10 characters. Other browsers are signed out, and assistants’ keys stop working.">{(id, hint) => <input id={id} aria-describedby={hint} type="password" required minLength={10} maxLength={200} autoComplete="new-password"
      value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />}</Field>
    <Problem>{error}</Problem><button className="main" disabled={busy}>Change password</button></form>
}

/** One text box and one button: a new group, another name, or someone to invite. */
function Ask({ label, hint, button, start = '', username, work }: { label: string; hint?: string; button: string; start?: string; username?: boolean; work: (text: string) => Promise<unknown> }) {
  const [text, setText] = useState(start)
  const { busy, error, run } = useAction()
  return <form onSubmit={submit(() => run(() => work(text)))}>
    <Field label={label} hint={hint}>{(id, hintId) => <input id={id} aria-describedby={hintId} required maxLength={60} autoComplete="off" autoCapitalize={username ? 'none' : undefined} spellCheck={username ? false : undefined} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
    <Problem>{error}</Problem><button className="main" disabled={busy}>{button}</button></form>
}

function GroupCard({ group, me, onDone }: { group: Group; me: Person; onDone: () => void }) {
  const [open, setOpen] = useState<'invite' | 'rename' | 'leave'>()
  const { busy, error, run } = useAction()
  const close = () => setOpen(undefined)
  const finish = () => { close(); onDone() }
  const alone = group.people.filter((p) => p.joined).length === 1
  return <li className="card pad"><h3>{group.name}</h3>
    <ul className="plainlist">{group.people.map((p) => <li key={p.id}><Face person={p} /><span><b>{p.name}</b><small>{p.id === me.id ? 'You' : 'Username ' + p.username}{!p.joined && '. Invited, has not answered yet.'}</small></span>
      {!p.joined && <button disabled={busy} onClick={() => run(async () => { await call(`groups/${group.id}/people/${p.id}/withdraw`, {}); onDone() })}>Take back</button>}</li>)}</ul>
    <Problem>{error}</Problem>
    <div className="actions"><button onClick={() => setOpen('invite')}>Invite someone</button><button onClick={() => setOpen('rename')}>Rename</button><button onClick={() => setOpen('leave')}>Leave</button></div>
    {open === 'invite' && <Sheet title={`Invite someone to ${group.name}`} onClose={close}><Ask username label="Their username" hint="They see the invitation when they sign in, and decide themselves." button="Invite"
      work={async (username) => { await call(`groups/${group.id}/people`, { username }); finish() }} /></Sheet>}
    {open === 'rename' && <Sheet title="Rename group" onClose={close}><Ask label="Name" start={group.name} button="Save" work={async (name) => { await call(`groups/${group.id}`, { name }, 'PATCH'); finish() }} /></Sheet>}
    {open === 'leave' && <Sheet title={`Leave ${group.name}?`} onClose={close}><p>You keep your own copy of the categories you used, so none of your records change.{alone ? ' You are the last one in it, so the group disappears.' : ' To come back, someone in the group has to invite you.'}</p>
      <Problem>{error}</Problem><div className="actions"><button className="danger" disabled={busy} onClick={() => run(async () => { await call(`groups/${group.id}/leave`, {}); finish() })}>Leave group</button><button onClick={close}>Stay</button></div></Sheet>}
  </li>
}

export function PeopleAndGroups({ hello, onDone, reloadLists }: { hello: Hello; onDone: () => void; reloadLists: () => void }) {
  const load = useLoad<Groups>('groups')
  const [open, setOpen] = useState<'me' | 'password' | 'group'>()
  const [changed, setChanged] = useState(false)
  const { busy, error, run } = useAction()
  const me = hello.me!
  const leave = (everywhere: boolean) => run(async () => { await call('sign-out?everywhere=' + everywhere, {}); onDone() })
  const refresh = () => { void load.reload(); reloadLists() }
  return <><Heading title="People and groups" />
    <div className="card pad"><div className="myself"><Face person={me} /><span><b>{me.name}</b><small>You sign in as {me.username}</small></span></div>
      <Problem>{error}</Problem>{changed && <p role="status">Your password is changed.</p>}
      <div className="actions"><button onClick={() => setOpen('me')}>Name and colour</button>{hello.ways.password && me.has_password && <button onClick={() => { setChanged(false); setOpen('password') }}>Change password</button>}
        <button disabled={busy} onClick={() => leave(false)}>Sign out</button><button disabled={busy} onClick={() => leave(true)}>Sign out everywhere</button></div></div>
    <section className="lot"><Heading title="Groups" action="Make a group" onAction={() => setOpen('group')}>A home, a family, a trip: anything you want to name. People in a group share its categories and can split payments. Nobody sees anyone else’s accounts, emails, or payments that were not split with them.</Heading>
      <Loaded load={load}>{({ groups, invitations }) => <ul className="asks">
        {invitations.map((i) => <InvitationCard key={i.id} invitation={i} onDone={refresh} />)}
        {groups.map((g) => <GroupCard key={g.id} group={g} me={me} onDone={refresh} />)}
        {!groups.length && !invitations.length && <li className="quiet">You are not in a group.</li>}</ul>}</Loaded></section>
    {open === 'me' && <Sheet title="Name and colour" onClose={() => setOpen(undefined)}><EditMe me={me} colors={hello.colors} onDone={() => { setOpen(undefined); onDone(); refresh() }} /></Sheet>}
    {open === 'password' && <Sheet title="Change password" onClose={() => setOpen(undefined)}><NewPassword me={me} onDone={() => { setOpen(undefined); setChanged(true) }} /></Sheet>}
    {open === 'group' && <Sheet title="Make a group" onClose={() => setOpen(undefined)}><Ask label="Name" hint="You can change it later." button="Make group" work={async (name) => { await call('groups', { name }); setOpen(undefined); refresh() }} /></Sheet>}
  </>
}
