import { money, whole, type Totals } from './api'

/** Rupees large, paise small, so a long total still reads at a glance. */
export function Amount({ paise }: { paise: number }) {
  const [rupees, part] = money(paise).split('.')
  return <>{rupees}<small>.{part}</small></>
}

/** Every line opens those payments in the ledger. The one that is open opens the whole month again. */
export function WhereItWent({ categories, chosen }: { categories: Totals['categories']; chosen?: string }) {
  const shown = categories.slice(0, 7)
  const rest = categories.slice(7).reduce((sum, c) => sum + c.paise, 0)
  const most = shown[0]?.paise ?? 0
  return <section className="card pad"><h2>Where it went</h2><ul className="went">
    {shown.map((c) => { const key = c.to_sort ? 'sort' : c.id, on = chosen === key; return <li key={c.id}><a href={on ? '#/ledger' : '#/ledger/' + key} aria-current={on ? 'true' : undefined}><span className="name">{c.name}</span><span className="amount">{whole(c.paise)}</span><i><i style={{ width: `${Math.max(1.5, (c.paise / most) * 100)}%` }} /></i></a></li> })}
    {rest > 0 && <li className="rest"><span className="name">{categories.length - 7} more</span><span className="amount">{whole(rest)}</span></li>}
  </ul></section>
}
