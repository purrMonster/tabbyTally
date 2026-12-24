import type { Sync } from './api'
import {
  AirplaneTilt, ArrowsClockwise, CheckCircle, PauseCircle, WarningCircle, ArrowsLeftRight, Bank, Basket, BowlFood, Briefcase, Broom, Bus, Binoculars, CalendarBlank, Car, ChartLineUp, Coffee, Coins, CreditCard, Files, FilmSlate, ForkKnife,
  Gear, Gift, Hammer, HandCoins, Heartbeat, House, Lightning, Moped, PawPrint, Percent, Question, Receipt, Repeat, Scissors, ShieldCheck, ShoppingBag, Stamp, Tag, UsersThree, Wallet,
  type Icon,
} from '@phosphor-icons/react'

/** Category names are free text, so an icon is a guess from the words. The name is always shown beside it. */
const GUESSES: [RegExp, Icon][] = [
  [/transfer|between people|moves/i, ArrowsLeftRight], [/card payment/i, CreditCard], [/small everyday|coffee|tea|snack/i, Coffee], [/delivery/i, Moped], [/dining|eating|restaurant/i, ForkKnife],
  [/grocer/i, Basket], [/food/i, BowlFood], [/health|medic|doctor|pharma/i, Heartbeat], [/travel|flight|holiday/i, AirplaneTilt], [/cab|rapido|uber|fuel/i, Car], [/transport|metro|bus/i, Bus],
  [/subscription/i, Repeat], [/entertain|movie/i, FilmSlate], [/pet/i, PawPrint], [/furniture|repair/i, Hammer], [/home service|clean|laundry/i, Broom], [/rent|housing|home/i, House],
  [/personal care|salon/i, Scissors], [/utilit|electric|internet|phone/i, Lightning], [/insur/i, ShieldCheck], [/invest/i, ChartLineUp], [/government|tax/i, Stamp], [/voucher|wallet/i, Wallet],
  [/gift/i, Gift], [/family|shared/i, UsersThree], [/salary/i, Briefcase], [/interest/i, Percent], [/cashback|refund|income/i, Coins], [/loan|emi/i, HandCoins], [/fee|charge/i, Receipt], [/bank/i, Bank],
  [/shop|cloth/i, ShoppingBag], [/to sort|uncategor|unknown/i, Question],
]

export function CategoryIcon({ name, unsorted }: { name: string | null; unsorted?: boolean }) {
  const Found = unsorted || !name ? Question : GUESSES.find(([words]) => words.test(name))?.[1] ?? Tag
  return <span className={unsorted ? 'badge open' : 'badge'} aria-hidden="true"><Found size={18} /></span>
}

const SYNCS: Record<Sync, [string, Icon]> = { syncing: ['Syncing', ArrowsClockwise], failed: ['Failed', WarningCircle], latest: ['Latest', CheckCircle], off: ['Not syncing', PauseCircle] }
export function SyncBadge({ sync, text }: { sync: Sync; text?: string }) {
  const [word, Shape] = SYNCS[sync]
  return <span className={'sync ' + sync}><Shape size={18} weight="bold" aria-hidden="true" />{text ?? word}</span>
}

export { CalendarBlank as TodayIcon, Binoculars as AheadIcon, Receipt as LedgerIcon, Files as InvoicesIcon, HandCoins as SharedIcon, Gear as SettingsIcon }
export { Bank, Bell, CaretLeft, CaretRight, Cat, CreditCard, ClockCounterClockwise, DownloadSimple, EnvelopeSimple, FilePdf, FileText, Gauge, MagnifyingGlass, Money, Paperclip, Plus, Robot, Tag, UsersThree, Warning, X } from '@phosphor-icons/react'
