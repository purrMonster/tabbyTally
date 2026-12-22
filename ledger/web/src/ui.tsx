import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { call, Failure, type Category } from './api'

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
    {load.data ? children(load.data) : !load.error && <p className="quiet" role="status">Loading</p>}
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

export function Choice<V extends string>({ legend, value, options, onChange }: {
  legend: string; value: V; options: [V, string][]; onChange: (value: V) => void
}) {
  const name = useId()
  return <fieldset className="choice"><legend>{legend}</legend><div>
    {options.map(([key, label]) => <label key={key}>
      <input type="radio" name={name} checked={value === key} onChange={() => onChange(key)} /><span>{label}</span>
    </label>)}
  </div></fieldset>
}

export function CategorySelect({ id, value, onChange, categories }: {
  id: string; value: string; onChange: (value: string) => void; categories: Category[]
}) {
  const groups: [string, string][] = [['spending', 'Spending'], ['income', 'Money in'], ['move', 'Moves, not spending']]
  return <select id={id} value={value} required onChange={(e) => onChange(e.target.value)}>
    {!value && <option value="">Choose</option>}
    {groups.map(([kind, label]) => <optgroup key={kind} label={label}>
      {categories.filter((c) => c.kind === kind).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </optgroup>)}
  </select>
}

/** A side sheet on wide screens, a bottom sheet on a phone. The browser handles focus and Escape. */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose() }}
    onClick={(e) => { if (e.target === ref.current) onClose() }}>
    <div className="sheet">
      <header><h2 id={id}>{title}</h2><button type="button" className="plain" onClick={onClose}>Close</button></header>
      {children}
    </div>
  </dialog>
}

/** Tally marks, five to a bundle. The one flourish in the app, and it counts something. */
export function Tally({ count }: { count: number }) {
  const shown = Math.min(count, 25)
  const bundles = Array.from({ length: Math.ceil(shown / 5) }, (_, i) => Math.min(5, shown - i * 5))
  const label = `${count} ${count === 1 ? 'entry' : 'entries'}`
  return <span className="tally" title={label}>
    <span className="sr">{label}</span>
    <svg aria-hidden="true" width={bundles.length * 22} height="16" viewBox={`0 0 ${bundles.length * 22} 16`}>
      {bundles.map((n, i) => <g key={i} transform={`translate(${i * 22} 0)`}>
        {Array.from({ length: Math.min(n, 4) }, (_, k) => <path key={k} d={`M${3 + k * 4} 2v12`} />)}
        {n === 5 && <path d="M0 11.5 18 4.5" />}
      </g>)}
    </svg>
    {count > shown && <span aria-hidden="true">+{count - shown}</span>}
  </span>
}

export const submit = (work: () => void) => (event: FormEvent) => { event.preventDefault(); work() }
