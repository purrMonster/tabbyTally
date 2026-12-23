import { day, money, type Totals } from './api'
import { CategoryIcon } from './icons'

/** Rupees large, paise small, so a long total still reads at a glance. */
export function Amount({ paise }: { paise: number }) {
  const [whole, part] = money(paise).split('.')
  return <>{whole}<small>.{part}</small></>
}

/** One stripe for each day of the month. Heights follow the square root, so rent day does not flatten every other day; the caption says so. */
function Stripes({ month, today, days }: { month: string; today: string; days: Totals['days'] }) {
  const [year, number] = month.split('-').map(Number) as [number, number]
  const length = new Date(year, number, 0).getDate()
  const spent = new Map(days.map((d) => [d.day, Math.max(0, d.paise)]))
  const most = Math.max(0, ...spent.values())
  const top = days.find((d) => d.paise === most && most > 0)
  const summary = top ? `Most in one day: ${money(top.paise)} on ${day(top.day, true).split(', ').pop()}` : 'Each day’s spending will show here as a stripe.'
  return <figure className="stripes">
    <div className="coat" role="img" aria-label={`Spending on each day. ${summary}`}>
      {Array.from({ length }, (_, i) => {
        const date = `${month}-${String(i + 1).padStart(2, '0')}`
        const paise = spent.get(date) ?? 0
        return <span key={date} className={date === today ? 'now' : date > today ? 'ahead' : ''} title={date > today ? undefined : `${day(date, true)}: ${money(paise)}`}>
          <i style={{ height: paise ? `max(6px, ${Math.sqrt(paise / most) * 100}%)` : undefined, animationDelay: `${i * 12}ms` }} /></span>
      })}
    </div>
    <div className="dates" aria-hidden="true">{[1, 8, 15, 22, length].map((n) => <span key={n} style={{ gridColumn: n }}>{n}</span>)}</div>
    <figcaption>{summary}{top && '. Small days are drawn taller than to scale, so they stay visible.'}</figcaption>
  </figure>
}

export function MonthPanel({ month, today, totals, name }: { month: string; today: string; totals: Totals; name: string }) {
  return <section className="panel" aria-label={`Spending in ${name}`}>
    <div className="sum">
      <p>Spent in {name}{totals.spent < 0 && ', more came back than went out'}</p>
      <p className="grand"><Amount paise={totals.spent} /></p>
      <dl>
        <div><dt>Money in</dt><dd>{money(totals.money_in)}</dd></div>
        <div><dt>To sort</dt><dd>{totals.to_sort}</dd></div>
        {totals.awaiting_rupees > 0 && <div><dt>No rupee amount yet</dt><dd>{totals.awaiting_rupees}</dd></div>}
      </dl>
    </div>
    <Stripes month={month} today={today} days={totals.days} />
  </section>
}

export function WhereItWent({ categories }: { categories: Totals['categories'] }) {
  const shown = categories.slice(0, 7)
  const rest = categories.slice(7).reduce((sum, c) => sum + c.paise, 0)
  const most = shown[0]?.paise ?? 0
  return <section><h2>Where it went</h2><ul className="went">
    {shown.map((c) => <li key={c.id}><CategoryIcon name={c.name} unsorted={c.to_sort} />
      <span className="name">{c.name}</span><span className="amount">{money(c.paise)}</span><i style={{ width: `${Math.max(1.5, (c.paise / most) * 100)}%` }} /></li>)}
    {rest > 0 && <li className="rest"><span className="name">{categories.length - 7} more</span><span className="amount">{money(rest)}</span></li>}
  </ul></section>
}
