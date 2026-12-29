import type { Sync } from './api'
import { ArrowsClockwise, CheckCircle, PauseCircle, WarningCircle, type Icon } from '@phosphor-icons/react'

const SYNCS: Record<Sync, [string, Icon]> = { syncing: ['Syncing', ArrowsClockwise], failed: ['Failed', WarningCircle], latest: ['Latest', CheckCircle], off: ['Not syncing', PauseCircle] }
export function SyncBadge({ sync, text }: { sync: Sync; text?: string }) {
  const [word, Shape] = SYNCS[sync]
  return <span className={'sync ' + sync}><Shape size={18} weight="bold" aria-hidden="true" />{text ?? word}</span>
}

export { CalendarBlank as TodayIcon, Files as InvoicesIcon, Gear as SettingsIcon, Receipt as LedgerIcon, TrendUp as AheadIcon, Users as SharedIcon } from '@phosphor-icons/react'
export { Bank, Bell, CaretLeft, CaretRight, CreditCard, ClockCounterClockwise, DownloadSimple, EnvelopeSimple, FilePdf, FileText, Funnel, Gauge, MagnifyingGlass, Money, Paperclip, Plus, Robot, Tag, UsersThree, Warning, X } from '@phosphor-icons/react'
