export type Person = { id: string; username: string; name: string; color: string; has_password?: boolean }
export type Group = { id: string; name: string; people: (Person & { joined: boolean })[] }
export type Invitation = { id: string; name: string; invited_by: string | null }
export type Groups = { groups: Group[]; invitations: Invitation[] }
export type Entry = {
  id: string; happened_on: string; happened_at: string | null; kind: string; state: string; payee: string; payee_text: string
  payee_known: boolean; note: string; reference: string | null; foreign_minor: number | null; foreign_currency: string | null
  source: string; removed_reason: string | null; paise: number | null; account: string | null; category: string | null
  category_id: string | null; category_kind: string | null; to_sort: boolean
  /** My part, if the payment is split. */
  my_share: number | null
}
export type Totals = {
  spent: number; money_in: number; to_sort: number; awaiting_rupees: number
  days: { day: string; paise: number }[]; categories: { id: string; name: string; to_sort: boolean; paise: number }[]
}
export type Suggestion = {
  bank?: string; product?: string; last4?: string; minor?: number; currency?: string; direction?: 'debit' | 'credit'; day?: string; payee?: string
}
export type Question = {
  email_id: string; result: string; reason: string; suggestion: Suggestion | null; subject: string | null; sender: string | null; arrived: string | null
}
export type Mailbox = {
  id: string; username: string; host: string; folder: string; enabled: boolean; start_date: string; last_scan_at: string | null
  last_error_code: string | null; initialized_at: string | null; login_saved_at: string | null; stored: number; looking_back: boolean
  checked: number | null; waiting: number | null; filed: number; payments: number; asking: number
}
export type MailCheck = { host: string; folder: string; since: string; total: number; found: number }
export type Unlisted = { address: string; display_name: string; messages: number; last_seen: string }
export type Today = {
  date: string; month: Totals; recent: Entry[]; mailboxes: Mailbox[]; questions: Question[]; unlisted: Unlisted[]; invitations: Invitation[]
  set_aside: { reason: string; count: number }[]; chain_ok: boolean; bills_wanted: number; set_up: number
  /** A payment from the bank, and one written by hand that looks like the same. */
  doubles: { keep: Entry; drop: Entry }[]
  /** Bank statements that came by email in the last weeks and wait for their password. */
  statements: number
}
export type Category = { id: string; name: string; kind: 'spending' | 'income' | 'move'; to_sort: boolean; group_id: string | null; group_name: string | null; mine: boolean
  /** How many payments it got in the last four months. */
  used: number }
export type Account = { id: string; name: string; bank: string; kind: string; closed: boolean; found: boolean; numbers: string[] }
export type Lists = { categories: Category[]; accounts: Account[]; payees: string[] }
export type Settings = { mailboxes: Mailbox[]; unlisted: Unlisted[]; senders: { pattern: string; name: string; allowed: boolean }[] }
export type Hello = { me: Person | null; records_start: string; colors: string[]; ways: { password: boolean; oidc: string | null } }
export type Detail = {
  entry: Entry
  /** The bank hides who was paid, in a way that many shops share. */
  hidden: boolean
  lines: { name: string; is_account: boolean; paise: number }[]
  proof: { email_id: string; rule: string; inferred: string[] | null; subject: string; sender: string; arrived: string; shop?: string; files?: InvoiceFile[] }[]
  move: Entry | null
  split: { id: string; shares: { person_id: string | null; guest_id: string | null; name: string; color: string | null; paise: number }[] } | null
  paid_back: { id: string; name: string } | null
  bills: Bill[]; wants_bill: boolean
  history: { at: string; actor: string; action: string; detail: Record<string, unknown> }[]
}
export type Bill = { id: string; name: string; kind: string; bytes: number; added_at: string }
export type Ping = { id: string; kind: string; text: string; state: 'waiting' | 'sent' | 'failed'; problem: string | null; created_at: string; next_try: string; sent_at: string | null }
export type Reminders = {
  payments: Entry[]; limits: Limit[]; days: number; pings: Ping[]
  /** Whether this app has an address for meowGram. */
  possible: boolean
  /** Whether my messages come in a chat between me and the bot. */
  private: boolean; settings: { bills: boolean; limits: boolean; evening_below: number | null }
}
export type Found = { count: number; paise: number; entries: Entry[] }
export type Other = { id: string; name: string; color: string | null; guest: boolean }
/** Above zero they owe me, below zero I owe them. */
export type Balances = { people: (Other & { paise: number; last: string | null })[]; owed: number; owing: number }
export type SharedItem = { id: string; what: 'split' | 'paid_back'; mine: boolean; title: string | null; day: string; total: number; paise: number; entry_id: string | null }
export type SharedWith = { other: Other; paise: number; items: SharedItem[]; more: boolean }
export type Choices = { people: { id: string; name: string; color: string }[]; guests: { id: string; name: string }[]; groups: { id: string; name: string; people: string[] }[] }
export type InvoiceFile = { sha256: string; name: string; state: 'read' | 'no_total' | 'locked' | 'unreadable' | 'too_big' }
export type Invoice = {
  email_id: string; shop: string; amounts: number[]; arrived: string; day: string; due: boolean; subject: string | null; sender: string | null; files: InvoiceFile[]
  entry_id: string | null; payee: string | null; paid: number | null; paid_on: string | null
}
export type Invoices = { invoices: Invoice[]; aside: Invoice[]; payments: Entry[] }
export type Plan = {
  id: string; name: string; kind: string; account_id: string | null; to_account_id: string | null; paise: number | null; careful_paise: number | null
  every: string; first_on: string; last_on: string | null; weekend: string; remind_days: number; note: string
}
export type Item = {
  plan_id: string; due_on: string; day: string; name: string; kind: string; every: string; account_id: string | null; to_account_id: string | null
  paise: number | null; careful: number | null; changed: boolean; state: 'open' | 'paid' | 'skipped' | 'seen'; late: boolean; soon: boolean; note: string
}
export type Point = { day: string; likely: number; careful: number }
export type Line = {
  now: number; points: Point[]; floor: number; lowest: { day: string; paise: number }; likely_lowest: { day: string; paise: number }
  short_on: string | null; short_by: number; dip: { day: string; paise: number } | null
}
export type AheadAccount = { id: string; name: string; bank: string; kind: string; counted: number | null; counted_at: string | null; followed: boolean; floor: number; now: number | null } & Partial<Omit<Line, 'now' | 'floor'>>
export type Ahead = {
  today: string; days: number; accounts: AheadAccount[]; together: Line | null; items: Item[]; plans: Plan[]
  later: { plan_id: string; name: string; kind: string; day: string; paise: number | null; every: string; note: string }[]
  quiet: { account: string; days: number; usual: number; last: string }[]
}
export type Limit = {
  id: string; name: string; paise: number; every: 'week' | 'month' | 'year'; category_ids: string[]; first: string; last: string; share: number; used: number; left: number
  period: number; following: number | null; state: 'fine' | 'close' | 'over'; even: number | null; weeks: { first: string; paise: number }[]
}
export type Limits = { limits: Limit[]; unsorted: { n: number; paise: number }; started: boolean; today: string }
export type Backups = { copies: { taken_at: string; file: string; bytes: number; checked: boolean }[]; elsewhere: string | null; late: boolean }
export type Email = { subject: string | null; sender: string | null; arrived: string | null; text: string }

export class Failure extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

export async function call<T>(path: string, body?: unknown, method = body === undefined ? 'GET' : 'POST'): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api/' + path, {
      method, headers: body === undefined ? {} : { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Failure('The app is not running. Start it again, then reload this page.', 0)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    if (response.status === 401 && path !== 'sign-in') window.dispatchEvent(new Event('signed-out'))
    throw new Failure(typeof detail === 'string' ? detail : Array.isArray(detail) ? 'Check the highlighted details and try again.' : 'That did not work. Try again.', response.status)
  }
  return data as T
}

const rupees = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const money = (paise: number) => '₹' + rupees.format(Math.abs(paise) / 100)
const rounded = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
/** For amounts to plan with, where paise only get in the way. A minus sign stays: an overdrawn account must look overdrawn. */
export const whole = (paise: number) => (Math.round(paise / 100) < 0 ? '−\u2060₹' : '₹') + rounded.format(Math.abs(Math.round(paise / 100)))
/** Rupees for a text box, the way a person would type them. */
export const typed = (paise: number | null) => (paise === null ? '' : String(paise / 100))
/** One payment in a list or on its own: paise only where there are some, and a plus for money in. */
export const neat = (paise: number) => (paise > 0 ? '+' : '') + (paise % 100 ? money(paise) : whole(Math.abs(paise)))
export const signed = (paise: number) => (paise < 0 ? '−' : '+') + money(paise)
export const foreign = (minor: number, currency: string) => {
  const digits = new Intl.NumberFormat('en', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2
  return `${currency} ${(minor / 10 ** digits).toLocaleString('en-IN', { minimumFractionDigits: digits })}`
}
/** Keeps “24 December” and “6:40 pm” on one line. */
const glue = (text: string) => text.replace(/(\d) (?=\p{L})/gu, '$1\u00a0')
export const day = (iso: string, long = false) => glue(new Date(iso + 'T00:00:00').toLocaleDateString('en-IN',
  long ? { weekday: 'long', day: 'numeric', month: 'long' } : { day: 'numeric', month: 'short', year: 'numeric' }))
export const date = (iso: string) => glue(new Date(iso + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'long' }))
/** The day and month, and the weekday, for a narrow date column. */
export const dateBlock = (iso: string) => { const d = new Date(iso + 'T00:00:00'); return [glue(d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })), d.toLocaleDateString('en-IN', { weekday: 'short' })] as const }
export const weekday = (iso: string) => new Date(iso + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'long' })
export const nextDay = (iso: string, by = 1) => { const d = new Date(iso + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + by); return d.toISOString().slice(0, 10) }
const clock: Intl.DateTimeFormatOptions = { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }
export const time = (iso: string) => glue(new Date(iso).toLocaleTimeString('en-IN', clock))
export const moment = (iso: string) => glue(new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', ...clock }))

export const REASONS: Record<string, string> = {
  format_not_known: 'The app does not know this bank’s wording yet', account_not_known: 'No account has this number yet',
  sender_not_checked: 'Your mail provider did not confirm the sender', sender_check_failed: 'This did not come from the bank it names',
  date_unclear: 'The date is unclear', date_far_from_email: 'The date does not fit the email', body_unavailable: 'The email has no text',
  input_incomplete: 'The email is too long to read', capture_incomplete: 'The email could not be read in full', input_invalid: 'The email has broken text',
  program_error: 'The app stumbled on this one', account_deleted: 'About an account you deleted', receipt: 'Orders and receipts', shop: 'Other emails from shops', code: 'One-time codes', no_amount: 'No amount in the email', failed_payment: 'Payments that failed',
  coming_up: 'Payments still to come', statement: 'Statements', notice_or_offer: 'Notices and offers', not_a_payment: 'You said it is not a payment',
  started_not_finished: 'Transfers started, not finished',
}

export const BOX_ERRORS: Record<string, string> = {
  login_refused: 'The mailbox refused the password. Enter it again, or a new app password.', login_missing: 'Enter the mailbox password to start.',
  gaierror: 'The mail server was not found. Trying again on its own.', TimeoutError: 'The mail server did not answer in time. Trying again on its own.',
  mailbox_identity_changed: 'The mailbox moved to a new server. Reading starts again within a minute.',
}
/** The reader is still working through the mail that was waiting. */
export const reading = (box: Mailbox) => !!box.login_saved_at && box.enabled && !box.last_error_code && (!box.last_scan_at || !!box.waiting || box.looking_back || box.filed < box.stored)
/** 'off' is a mailbox the app is not reading because its owner said so. */
export type Sync = 'syncing' | 'failed' | 'latest' | 'off'
export function boxState(box: Mailbox): { sync: Sync; text: string } {
  if (!box.login_saved_at) return { sync: 'off', text: 'Disconnected. Its past emails and entries are kept.' }
  if (!box.enabled) return { sync: 'off', text: 'Paused' }
  if (box.last_error_code) return { sync: 'failed', text: BOX_ERRORS[box.last_error_code] ?? 'Cannot reach the mailbox. Trying again on its own.' }
  const since = (moment: string) => (Date.now() - Date.parse(moment)) / 60000
  if (!box.initialized_at) return since(box.login_saved_at) > 2 ? { sync: 'failed', text: 'The mail reader has not started on this mailbox. It may have stopped.' }
    : { sync: 'syncing', text: 'Signing in' }
  if (since(box.last_scan_at ?? box.login_saved_at) > 10) return { sync: 'failed', text: box.last_scan_at ? `Last read ${moment(box.last_scan_at)}. The mail reader may have stopped.` : 'The first read has not finished. The mail reader may have stopped.' }
  if (!box.last_scan_at || box.waiting) return { sync: 'syncing', text: `${box.checked ?? 0} of ${(box.checked ?? 0) + (box.waiting ?? 0)} emails checked` }
  if (box.looking_back) return { sync: 'syncing', text: 'Fetching earlier emails from a sender you allowed' }
  if (box.filed < box.stored) return { sync: 'syncing', text: `All emails read, ${box.filed} of ${box.stored} processed` }
  return { sync: 'latest', text: `Everything read at ${time(box.last_scan_at)}` }
}
