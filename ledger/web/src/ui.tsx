import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { call, Failure, type Category } from './api'
import { Peek } from './cat'
import { CaretLeft, CaretRight, Plus, Warning, X } from './icons'

export function useLoad<T>(path: string | null, every = 0) {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path })
  const latest = useRef(path)
  latest.current = path
  const reload = useCallback(async () => {
    if (!path) return
    try {
      const data = await call<T>(path)
      if (latest.current === path) setState({ path, data })
    } catch (error) {
      if (latest.current === path) setState((old) => ({ path, data: old.path === path ? old.data : undefined, error: (error as Error).message }))
    }
  }, [path])
  useEffect(() => {
    void reload()
    // A payment added from the top of any page changes what every page shows.
    const added = () => void reload()
    addEventListener('payment-added', added)
    return () => removeEventListener('payment-added', added)
  }, [reload])
  useEffect(() => {
    if (!every) return
    const tick = () => { if (!document.hidden) void reload() }
    const timer = setInterval(tick, every * 1000)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick) }
  }, [reload, every])
  const current = state.path === path
  return { data: current ? state.data : undefined, error: current ? state.error : undefined, reload }
}

/** Runs one action at a time and keeps its problem next to the button that caused it. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const run = async (work: () => Promise<unknown>) => {
    if (busy) return false
    setBusy(true)
    setError('')
    try {
      await work()
      return true
    } catch (problem) {
      setError(problem instanceof Failure ? problem.message : 'That did not work. Try again.')
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}

export const Problem = ({ children }: { children?: ReactNode }) => (children ? <p className="problem" role="alert">{children}</p> : null)

export function Loaded<T>({ load, children }: { load: { data?: T; error?: string }; children: (data: T) => ReactNode }) {
  return <>
    <Problem>{load.error}</Problem>
    {load.data ? children(load.data) : !load.error && <div className="waiting" role="status"><span className="sr">Loading</span><i /><i /><i /></div>}
  </>
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string, hintId?: string) => ReactNode }) {
  const id = useId()
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    {children(id, hint ? id + 'h' : undefined)}
    {hint && <small id={id + 'h'}>{hint}</small>}
  </div>
}

/** `bare` hides the legend from sight, for choices whose words say what they do. It is still read out. */
export function Choice<V extends string>({ legend, bare, value, options, onChange }: {
  legend: string; bare?: boolean; value: V; options: [V, string][]; onChange: (value: V) => void
}) {
  const name = useId()
  return <fieldset className="choice"><legend className={bare ? 'sr' : undefined}>{legend}</legend><div>
    {options.map(([key, label]) => <label key={key}>
      <input type="radio" name={name} checked={value === key} onChange={() => onChange(key)} /><span>{label}</span>
    </label>)}
  </div></fieldset>
}

export function CategorySelect({ id, value, onChange, categories, autoFocus }: {
  id: string; autoFocus?: boolean; value: string; onChange: (value: string) => void; categories: Category[]
}) {
  const groups: [string, string][] = [['spending', 'Spending'], ['income', 'Money in'], ['move', 'Moves, not spending']]
  return <select id={id} value={value} required autoFocus={autoFocus} onChange={(e) => onChange(e.target.value)}>
    {!value && <option value="">Choose</option>}
    {groups.map(([kind, label]) => <optgroup key={kind} label={label}>
      {categories.filter((c) => c.kind === kind).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </optgroup>)}
  </select>
}

/** The likely answers as large buttons, and one that opens the rest. */
export function Chips({ options, value, autoFocus, disabled, onPick, onElse }: {
  options: Category[]; value?: string; autoFocus?: boolean; disabled?: boolean; onPick: (id: string) => void; onElse: () => void
}) {
  return <div className="chips" role="group" aria-label="What was this for?">
    {options.map((c, i) => <button key={c.id} type="button" autoFocus={autoFocus && i === 0} disabled={disabled} aria-pressed={value === undefined ? undefined : value === c.id} onClick={() => onPick(c.id)}>{c.name}</button>)}
    <button type="button" autoFocus={autoFocus && !options.length} disabled={disabled} onClick={onElse}>Something else</button></div>
}

/** The three categories used most lately. The one already chosen is always among them. */
export function likely(categories: Category[], kind: string, chosen?: string | null) {
  const known = categories.filter((c) => c.kind === kind && !c.to_sort).sort((a, b) => b.used - a.used)
  const now = known.find((c) => c.id === chosen), top = known.slice(0, 3)
  return now && !top.includes(now) ? [now, ...top.slice(0, 2)] : top
}

/** A panel at the side on wide screens, at the bottom on a phone. The browser handles focus and Escape. `cat` lets one look over its edge on a phone. */
export function Sheet({ title, about, cat, onClose, children }: { title: string; about?: ReactNode; cat?: boolean; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose() }}
    onClick={(e) => { if (e.target === ref.current) onClose() }}>
    {cat && <Peek />}
    <div className="sheet">
      <header><div><h2 id={id}>{title}</h2>{about && <p>{about}</p>}</div><button type="button" className="round" aria-label="Close" onClick={onClose}><X size={18} weight="bold" aria-hidden="true" /></button></header>
      {children}
    </div>
  </dialog>
}

/** An initial in the person's colour. People can share one, so the name is always beside it. */
export const Face = ({ person }: { person: { name: string; color: string } }) => <span className={'face ' + person.color} aria-hidden="true">{person.name.slice(0, 1)}</span>

/** The title of something wrong. The mark says it too, so colour is never the only sign. */
export const Alert = ({ children }: { children: ReactNode }) => <h3 className="alert"><Warning size={20} weight="fill" aria-hidden="true" /><span>{children}</span></h3>

/** Moves by a month. The name of the month is read out when it changes. `bare` is for a page whose title names the month. */
export function MonthPicker({ name, last, bare, onMove }: { name: string; last: boolean; bare?: boolean; onMove: (by: number) => void }) {
  return <div className="stepper" role="group" aria-label="Month">
    <button className="round" aria-label="Previous month" onClick={() => onMove(-1)}><CaretLeft size={18} weight="bold" aria-hidden="true" /></button>
    <span className={bare ? 'sr' : undefined} aria-live="polite">{name}</span>
    <button className="round" aria-label="Next month" disabled={last} onClick={() => onMove(1)}><CaretRight size={18} weight="bold" aria-hidden="true" /></button></div>
}

export const submit = (work: () => void) => (event: FormEvent) => { event.preventDefault(); work() }

export function Heading({ title, action, onAction, children }: { title: string; action?: string; onAction?: () => void; children?: ReactNode }) {
  return <><div className="head"><h2>{title}</h2>{action && <button onClick={onAction}><Plus size={18} weight="bold" aria-hidden="true" /> {action}</button>}</div>{children && <p className="quiet">{children}</p>}</>
}
