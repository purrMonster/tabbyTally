"""Tries a mailbox before its login is saved. Counts emails and opens none of them."""
from contextlib import contextmanager
import imaplib
import socket
import ssl

from .books import Refused

MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


@contextmanager
def explained(host, port):
    """Says what went wrong in plain words. The server's own text is never repeated: it can echo what was sent."""
    try:
        yield
    except socket.gaierror:
        raise Refused(f'No server called {host} was found. Check the server name.') from None
    except TimeoutError:
        raise Refused(f'{host} did not answer in time. Try again in a minute.') from None
    except ConnectionRefusedError:
        raise Refused(f'{host} does not accept mail connections on port {port}.') from None
    except ssl.SSLCertVerificationError:
        raise Refused(f'{host} could not prove who it is, so the password was not sent.') from None
    except ssl.SSLError:
        raise Refused(f'{host} does not offer a secure connection on port {port}.') from None
    except (OSError, imaplib.IMAP4.error):
        raise Refused(f'The connection to {host} broke off. Try again in a minute.') from None


def look(host, port, username, password, folder, since, timeout=15):
    """Signs in, opens the folder read-only and counts. Returns the counts or raises Refused."""
    with explained(host, port):
        client = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)
        try:
            try:
                client.login(username, password)
            except imaplib.IMAP4.abort:
                raise
            except (imaplib.IMAP4.error, UnicodeEncodeError):
                raise Refused(f'{host} answered but refused this address and password. Nothing was saved.') from None
            quoted = folder.replace('\\', '\\\\').replace('"', '\\"')
            status, count = client.select(f'"{quoted}"', readonly=True)
            if status != 'OK':
                raise Refused(f'The sign-in worked, but there is no folder called {folder}.')
            status, uids = client.uid('SEARCH', None, 'SINCE', f'{since.day}-{MONTHS[since.month - 1]}-{since.year}')
            if status != 'OK':
                raise Refused('The sign-in worked, but the server would not count the emails. Try again in a minute.')
            return {'host': host, 'folder': folder, 'since': since, 'total': int(count[0]), 'found': len((uids[0] or b'').split())}
        finally:
            try:
                client.logout()
            except (OSError, imaplib.IMAP4.error):
                pass
