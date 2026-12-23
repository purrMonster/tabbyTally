export type Person = { id: string; name: string; color: 'blue' | 'orange'; ready?: boolean }
export type Entry = {
  id: string; happened_on: string; happened_at: string | null; kind: string; state: string; payee: string; payee_text: string
  payee_known: boolean; note: string; reference: string | null; foreign_minor: number | null; foreign_currency: string | null
  source: string; removed_reason: string | null; paise: number | null; account: string | null; category: string | null
  category_id: string | null; category_kind: string | null; to_sort: boolean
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
}
export type Unlisted = { address: string; display_name: string; messages: number; last_seen: string }
export type Today = {
  date: string; month: Totals; recent: Entry[]; mailboxes: Mailbox[]; questions: Question[]; unlisted: Unlisted[]
  set_aside: { reason: string; count: number }[]; chain_ok: boolean
}
export type Category = { id: string; name: string; kind: 'spending' | 'income' | 'move'; to_sort: boolean }
export type Account = { id: string; name: string; bank: string; kind: string; closed: boolean; numbers: string[] }
export type Lists = { categories: Category[]; accounts: Account[]; payees: string[] }
export type Settings = { mailboxes: Mailbox[]; unlisted: Unlisted[]; senders: { pattern: string; name: string; allowed: boolean }[] }
export type Hello = { me: Person | null; people: Person[]; records_start: string }
export type Detail = {
  entry: Entry; lines: { name: string; is_account: boolean; paise: number }[]
  proof: { email_id: string; rule: string; inferred: string[] | null; subject: string; sender: string; arrived: string }[]
  history: { at: string; actor: string; action: string; detail: Record<string, unknown> }[]
}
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
export const signed = (paise: number) => (paise < 0 ? '−' : '+') + money(paise)
export const foreign = (minor: number, currency: string) => {
  const digits = new Intl.NumberFormat('en', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2
  return `${currency} ${(minor / 10 ** digits).toLocaleString('en-IN', { minimumFractionDigits: digits })}`
}
export const day = (iso: string, long = false) => new Date(iso + 'T00:00:00').toLocaleDateString('en-IN',
  long ? { weekday: 'long', day: 'numeric', month: 'long' } : { day: 'numeric', month: 'short', year: 'numeric' })
const clock: Intl.DateTimeFormatOptions = { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }
export const time = (iso: string) => new Date(iso).toLocaleTimeString('en-IN', clock)
export const moment = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', ...clock })

export const REASONS: Record<string, string> = {
  format_not_known: 'The app does not know this bank’s wording yet', account_not_known: 'No account has this number yet',
  sender_not_checked: 'Your mail provider did not confirm the sender', sender_check_failed: 'This did not come from the bank it names',
  date_unclear: 'The date is unclear', date_far_from_email: 'The date does not fit the email', body_unavailable: 'The email has no text',
  input_incomplete: 'The email is too long to read', capture_incomplete: 'The email could not be read in full', input_invalid: 'The email has broken text',
  program_error: 'The app stumbled on this one', code: 'One-time codes', no_amount: 'No amount in the email', failed_payment: 'Payments that failed',
  coming_up: 'Payments still to come', statement: 'Statements', notice_or_offer: 'Notices and offers', not_a_payment: 'You said it is not a payment',
  started_not_finished: 'Transfers started, not finished',
}

export const BOX_ERRORS: Record<string, string> = {
  login_refused: 'The mailbox refused the password. Enter it again, or a new app password.', login_missing: 'Enter the mailbox password to start.',
  mailbox_identity_changed: 'The mailbox moved to a new server. Reading starts again within a minute.',
}
export function boxState(box: Mailbox): { tone: 'good' | 'bad' | 'plain'; text: string } {
  if (!box.login_saved_at) return { tone: 'plain', text: 'Disconnected. Its past emails and entries are kept.' }
  if (!box.enabled) return { tone: 'plain', text: 'Paused' }
  if (box.last_error_code) return { tone: 'bad', text: BOX_ERRORS[box.last_error_code] ?? 'Cannot reach the mailbox. Trying again on its own.' }
  if (!box.last_scan_at) return { tone: 'plain', text: 'Connecting for the first time' }
  if (box.looking_back) return { tone: 'plain', text: 'Fetching earlier emails from a sender you allowed' }
  const minutes = Math.floor((Date.now() - Date.parse(box.last_scan_at)) / 60000)
  return minutes > 10 ? { tone: 'bad', text: `Last read ${moment(box.last_scan_at)}. The mail reader may have stopped.` } : { tone: 'good', text: `Read at ${time(box.last_scan_at)}` }
}
