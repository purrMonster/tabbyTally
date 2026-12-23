import { useState, type KeyboardEvent, type PointerEvent } from 'react'
import { date, day, whole, type Item, type Line } from './api'

const compact = (paise: number) => { const r = paise / 100, a = Math.abs(r); return (r < 0 ? '−' : '') + (a >= 100000 ? `${+(a / 100000).toFixed(1)}L` : a >= 1000 ? `${+(a / 1000).toFixed(1)}K` : `${a}`) }

/** Round steps inside the range, zero included: at least three, so the scale can always be read. */
function ticks(low: number, high: number) {
  const span = Math.max(high - low, 100000)
  const power = 10 ** Math.floor(Math.log10(span / 10))
  const step = [50, 25, 20, 10, 5, 2.5, 2, 1].map((n) => n * power).find((n) => Math.floor(high / n) - Math.ceil(low / n) >= 2) ?? power
  const first = Math.ceil(low / step), last = Math.floor(high / step)
  return Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step)
}

/** The balance after each day. The careful line is the one to plan by, so it carries the colour; the likely one stays quiet behind it. */
export function BalanceLine({ line, items, name }: { line: Line; items: Item[]; name: string }) {
  const [at, setAt] = useState<number>()
  const { points, floor } = line
  const values = points.flatMap((p) => [p.likely, p.careful])
  const least = Math.min(0, ...values), most = Math.max(floor * 1.5, 100000, ...values)
  const bottom = least < 0 ? least - (most - least) * .06 : 0, top = most + (most - least) * .06
  const steps = ticks(bottom, top)
  const x = (i: number) => (i / points.length) * 100
  const y = (paise: number) => ((top - paise) / (top - bottom)) * 100
  const path = (key: 'likely' | 'careful') => points.map((p, i) => `${i ? 'V' : 'M0 '}${y(p[key]).toFixed(2)}H${x(i + 1).toFixed(2)}`).join('')
  const lowest = points.findIndex((p) => p.day === line.lowest.day)
  const shown = at === undefined ? undefined : points[at]
  const happening = shown ? items.filter((i) => i.state === 'open' && i.kind !== 'date' && (i.day === shown.day || (at === 0 && i.late))) : []
  const move = (e: PointerEvent<HTMLDivElement>) => { const box = e.currentTarget.getBoundingClientRect(); setAt(Math.min(points.length - 1, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * points.length)))) }
  const key = (e: KeyboardEvent) => {
    const by = { ArrowRight: 1, ArrowLeft: -1, PageDown: 7, PageUp: -7, Home: -999, End: 999 }[e.key]
    if (e.key === 'Escape') setAt(undefined)
    if (!by) return
    e.preventDefault()
    setAt(Math.min(points.length - 1, Math.max(0, (at ?? (by > 0 ? -1 : 1)) + by)))
  }
  const marks = [0, 1 / 3, 2 / 3].map((part) => Math.round(part * points.length))
  return <figure className="ahead">
    <div className="plot">
      {steps.map((s) => <span key={s} className={s === 0 ? 'grid zero' : 'grid'} style={{ top: `${y(s)}%` }} aria-hidden="true"><b>{compact(s)}</b></span>)}
      <div className="field" tabIndex={0} role="slider" aria-label={`Balance of ${name} by day`} aria-valuemin={0} aria-valuemax={points.length - 1} aria-valuenow={at ?? 0}
        aria-valuetext={`${day((shown ?? points[0]!).day, true)}: careful ${whole((shown ?? points[0]!).careful)}, likely ${whole((shown ?? points[0]!).likely)}`}
        onPointerMove={move} onPointerDown={move} onPointerLeave={(e) => { if (e.pointerType === 'mouse') setAt(undefined) }} onKeyDown={key} onBlur={() => setAt(undefined)}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <line className="floor" x1="0" x2="100" y1={y(floor)} y2={y(floor)} />
          <path className="likely" d={path('likely')} />
          <path className="wash" d={`${path('careful')}V${y(0)}H0Z`} /><path className="careful" d={path('careful')} />
        </svg>
        <i className="low" style={{ left: `${x(lowest + 0.5)}%`, top: `${y(line.lowest.paise)}%` }} />
        {shown && <><i className="cross" style={{ left: `${x(at! + 0.5)}%` }} />
          <div className="tip" style={at! < points.length / 2 ? { left: `calc(${x(at! + 1)}% + 10px)` } : { right: `calc(${100 - x(at!)}% + 10px)` }}>
            <p>{day(shown.day, true)}</p>
            <p className="key careful"><b>{whole(shown.careful)}</b> careful</p><p className="key likely"><b>{whole(shown.likely)}</b> likely</p>
            {happening.slice(0, 4).map((i) => <p key={i.plan_id + i.due_on} className="what">{i.name}, {whole(i.paise ?? 0)}{i.kind === 'in' ? ' in' : ''}</p>)}
            {happening.length > 4 && <p className="what">{happening.length - 4} more</p>}
          </div></>}
      </div>
    </div>
    <div className="when" aria-hidden="true">{marks.map((i) => <span key={i} style={{ left: `${x(i)}%` }}>{day(points[i]!.day).replace(/ \d{4}$/, '')}</span>)}<span className="end">{day(points.at(-1)!.day).replace(/ \d{4}$/, '')}</span></div>
    <figcaption><span className="key careful">Careful</span><span className="key likely">Likely</span><span className="key least">Keep at least {whole(floor)}</span></figcaption>
    <details><summary>See the days as a list</summary><table><thead><tr><th scope="col">Day</th><th scope="col">Careful</th><th scope="col">Likely</th></tr></thead>
      <tbody>{points.filter((p, i) => i === 0 || Math.abs(p.likely - points[i - 1]!.likely) >= 100000 || i === lowest).map((p) => <tr key={p.day}><th scope="row">{date(p.day)}</th><td>{whole(p.careful)}</td><td>{whole(p.likely)}</td></tr>)}</tbody></table>
      <p>Days that change by ₹1,000 or more.</p></details>
  </figure>
}
