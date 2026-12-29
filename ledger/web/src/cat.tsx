import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { date, day, neat, whole, type Totals } from './api'

const n = (value: number) => +value.toFixed(1)
const EARS = [-1, 1]

/** A cat as long as the month so far, with a stripe for each day. A bigger stripe means more was spent, by the square root, so rent day does not flatten every other day.
 *  It is drawn for the width it has, so its head and its feet keep their shape on a phone. */
export function LongCat({ today, days }: { today: string; days: Totals['days'] }) {
  const box = useRef<HTMLDivElement>(null)
  const [wide, setWide] = useState(0)
  const [at, setAt] = useState<number>()
  useLayoutEffect(() => {
    const measure = () => setWide(box.current?.clientWidth ?? 0)
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(box.current!)
    return () => watch.disconnect()
  }, [])
  const month = today.slice(0, 7), last = Number(today.slice(8))
  const length = new Date(Number(month.slice(0, 4)), Number(month.slice(5)), 0).getDate()
  const spent = new Map(days.map((d) => [Number(d.day.slice(8)), Math.max(0, d.paise)]))
  const most = Math.max(1, ...spent.values())
  const iso = (d: number) => `${month}-${String(d).padStart(2, '0')}`

  const W = wide, H = 132 + Math.min(1, Math.max(0, (W - 352) / 728)) * 94
  const start = W * .085, step = (W * .765) / length, r = H * .225, top = H * .33, bottom = H * .755, tall = bottom - top
  const x = (d: number) => start + step * (d - .1)
  const back = start - step * .9
  // In the first days of a month there is hardly any cat yet, but it still needs room for its feet.
  const hx = Math.max(start + step * (last + 1.15) + r * .25, back + r * 3.4), hy = H * .42, span = hx - back
  const tail = H * .1, leg = H * .105
  const curl = `M${n(back + tail * .8)} ${n(top + tail)}C${n(back - W * .045)} ${n(top + tail * .6)} ${n(back - W * .045)} ${n(H * .16)} ${n(back - W * .012)} ${n(H * .1)}`
  const body = `M${n(back + tall * .42)} ${n(top)}C${n(back + span * .35)} ${n(top + tall * .06)} ${n(back + span * .65)} ${n(top + tall * .06)} ${n(hx - r * .4)} ${n(top - tall * .02)}L${n(hx + r * .3)} ${n(bottom - tall * .3)}Q${n(hx + r * .2)} ${n(bottom)} ${n(hx - r * .6)} ${n(bottom)}C${n(back + span * .65)} ${n(bottom - tall * .07)} ${n(back + span * .35)} ${n(bottom - tall * .07)} ${n(back + tall * .42)} ${n(bottom)}C${n(back - tall * .1)} ${n(bottom)} ${n(back - tall * .1)} ${n(top)} ${n(back + tall * .42)} ${n(top)}Z`
  const stripe = (d: number) => {
    const size = Math.sqrt((spent.get(d) ?? 0) / most), w = step * (.3 + .55 * size), h = tall * (.2 + .72 * size), c = x(d), t = top - 6
    return `M${n(c - w / 2)} ${n(t)}h${n(w)}C${n(c + w * .55)} ${n(top + h * .5)} ${n(c + w * .3)} ${n(top + h * .85)} ${n(c - w * .05)} ${n(top + h)}C${n(c - w * .2)} ${n(top + h * .8)} ${n(c - w * .55)} ${n(top + h * .5)} ${n(c - w / 2)} ${n(t)}Z`
  }
  const so_far = Array.from({ length: last }, (_, i) => i + 1), ahead = Array.from({ length: length - last }, (_, i) => last + 1 + i).filter((d) => x(d) >= hx + r * 1.5)
  const labels = [1, 15, last].filter((d, i, all) => d <= last && all.indexOf(d) === i && (d === last || last - d > 2))
  const words = (d: number) => `${day(iso(d), true)}: ${spent.get(d) ? neat(-spent.get(d)!) : 'nothing spent'}`
  const move = (e: PointerEvent<HTMLDivElement>) => { const left = e.currentTarget.getBoundingClientRect().left; setAt(Math.min(last, Math.max(1, Math.round((e.clientX - left - start) / step + .1)))) }
  const key = (e: KeyboardEvent) => {
    const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 7, PageDown: -7, Home: -99, End: 99 }[e.key]
    if (e.key === 'Escape') setAt(undefined)
    if (!by) return
    e.preventDefault()
    setAt(Math.min(last, Math.max(1, at === undefined ? (by === -99 ? 1 : last) : at + by)))
  }
  return <div className="longcat" ref={box} tabIndex={0} role="slider" aria-label="Spending on each day" aria-valuemin={1} aria-valuemax={last} aria-valuenow={at ?? last} aria-valuetext={words(at ?? last)}
    onPointerMove={(e) => { if (e.pointerType === 'mouse') move(e) }} onPointerDown={move} onPointerLeave={(e) => { if (e.pointerType === 'mouse') setAt(undefined) }} onKeyDown={key} onBlur={() => setAt(undefined)}>
    {W > 0 && <svg viewBox={`0 0 ${W} ${n(H + 16)}`} width={W} height={n(H + 16)} aria-hidden="true">
      <path className="fur" d={curl} fill="none" strokeWidth={n(tail)} strokeLinecap="round" /><path className="dark" d={curl} fill="none" strokeWidth={n(tail)} strokeDasharray={`${n(tail * .28)} ${n(tail * .75)}`} strokeDashoffset={n(-tail * .7)} />
      {[back + leg * .95, back + leg * 2.3, hx - r * 1.95, hx - r * .95].map((c, i) => <g key={i}><path className="fur" d={`M${n(c)} ${n(bottom - H * .08)}V${n(H * .9)}`} strokeWidth={n(leg)} />
        <rect className="paw" x={n(c - leg / 2)} y={n(H * .87)} width={n(leg)} height={n(H * .065)} rx={n(H * .02)} /></g>)}
      <clipPath id="longcat"><path d={body} /></clipPath><path className="coat" d={body} />
      <g clipPath="url(#longcat)">{at !== undefined && <rect className="paw" x={n(x(at) - step * .62)} y={n(top - 8)} width={n(step * 1.24)} height={n(tall + 16)} />}
        {so_far.filter((d) => spent.get(d)).map((d) => <path key={d} className="stripe" d={stripe(d)} style={{ animationDelay: `${d * 12}ms` }} />)}</g>
      {EARS.map((m) => <g key={m}><path className="coat" d={`M${n(hx + m * r * .98)} ${n(hy - r * .15)}Q${n(hx + m * r * 1.02)} ${n(hy - r * 1.05)} ${n(hx + m * r * .86)} ${n(hy - r * 1.42)}Q${n(hx + m * r * .45)} ${n(hy - r * 1.2)} ${n(hx + m * r * .12)} ${n(hy - r * .8)}Z`} />
        <path className="ear" d={`M${n(hx + m * r * .82)} ${n(hy - r * .62)}L${n(hx + m * r * .78)} ${n(hy - r * 1.14)}L${n(hx + m * r * .42)} ${n(hy - r * .84)}Z`} /></g>)}
      <ellipse className="coat" cx={n(hx)} cy={n(hy)} rx={n(r * 1.16)} ry={n(r * .96)} /><ellipse className="paw" cx={n(hx)} cy={n(hy + r * .42)} rx={n(r * .52)} ry={n(r * .36)} />
      {[[-.26, .3], [0, .4], [.26, .3]].map(([dx, long]) => <path key={dx} className="face" d={`M${n(hx + dx! * r)} ${n(hy - r * .8)}v${n(r * long!)}`} strokeWidth={n(r * .12)} />)}
      {EARS.map((m) => <g key={m}><ellipse className="eye" cx={n(hx + m * r * .48)} cy={n(hy - r * .06)} rx={n(r * .15)} ry={n(r * .18)} /><circle cx={n(hx + m * r * .48 + r * .05)} cy={n(hy - r * .13)} r={n(r * .055)} fill="#fff" />
        <path className="whisker" d={`M${n(hx + m * r * .72)} ${n(hy + r * .3)}l${n(m * r * .62)} ${n(-r * .08)}M${n(hx + m * r * .72)} ${n(hy + r * .46)}l${n(m * r * .6)} ${n(r * .1)}`} strokeWidth={n(Math.max(1.2, r * .045))} /></g>)}
      <path className="nose" d={`M${n(hx - r * .12)} ${n(hy + r * .2)}h${n(r * .24)}l${n(-r * .12)} ${n(r * .13)}z`} strokeWidth={n(r * .05)} />
      <path className="face" d={`M${n(hx - r * .24)} ${n(hy + r * .48)}q${n(r * .12)} ${n(r * .14)} ${n(r * .24)} ${n(-r * .06)}q${n(r * .12)} ${n(r * .2)} ${n(r * .24)} ${n(r * .06)}`} strokeWidth={n(r * .075)} />
      {ahead.map((d) => { const q = Math.min(step * .2, H * .03), y = H * .87
        return <g key={d} className="print"><ellipse cx={n(x(d))} cy={n(y)} rx={n(q * 1.1)} ry={n(q * .9)} />{[[-1.2, 1.1], [-.42, 1.7], [.42, 1.7], [1.2, 1.1]].map(([a, b]) => <circle key={a} cx={n(x(d) + a! * q)} cy={n(y - b! * q)} r={n(q * .42)} />)}</g> })}
      {labels.map((d) => <text key={d} x={n(x(d))} y={n(H + 11)} textAnchor="middle">{d}</text>)}
    </svg>}
    {at !== undefined && <div className="bubble" style={{ left: Math.min(W - 66, Math.max(66, x(at))), bottom: H + 16 - top + 6 }} aria-hidden="true"><b>{whole(spent.get(at) ?? 0)}</b><span>{date(iso(at))}</span></div>}
  </div>
}

/** The same cat, looking over the edge of a panel. */
export const Peek = () => <svg className="peeking" viewBox="0 0 150 84" width="140" aria-hidden="true">
  <path className="coat" d="M22 60Q18 22 28 6Q48 14 62 30H88Q102 14 122 6Q132 22 128 60Z" /><path className="ear" d="M31 34L33 18 48 29ZM119 34L117 18 102 29Z" /><ellipse className="coat" cx="75" cy="66" rx="58" ry="42" />
  <path className="face" d="M63 30v14M75 28v19M87 30v14" strokeWidth="6" />{[52, 98].map((x) => <g key={x}><ellipse className="eye" cx={x} cy="64" rx="7" ry="9" /><circle cx={x + 2.5} cy="60" r="2.6" fill="#fff" /></g>)}</svg>
