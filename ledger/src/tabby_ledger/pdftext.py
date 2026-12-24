"""The text of one PDF: `python -I -m tabby_ledger.pdftext`, the file on standard input, JSON on standard output.

Runs as its own program with little memory and time, because a PDF from outside can be made to exhaust both."""
from io import BytesIO
from itertools import islice
import json
import resource
import sys

PAGES, LETTERS = 10, 200_000


def look(data):
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    # Many locked files only limit printing and open without a password. No other password is ever tried.
    if reader.is_encrypted and not reader.decrypt(''):
        return {'state': 'locked', 'texts': []}
    texts = []
    # As laid out on the page first, so that a total stays on the line of its label.
    for mode in ('layout', 'plain'):
        try:
            texts.append('\n'.join(page.extract_text(extraction_mode=mode) or '' for page in islice(reader.pages, PAGES))[:LETTERS])
        except MemoryError:
            raise
        except Exception:
            continue
    return {'state': 'read' if texts else 'unreadable', 'texts': texts}


if __name__ == '__main__':
    for kind, most in ((resource.RLIMIT_AS, 768 << 20), (resource.RLIMIT_CPU, 10), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(kind, (most, most))
    json.dump(look(sys.stdin.buffer.read()), sys.stdout)
