"""python -m tests.part 0 4: every fourth test of the mail reader, starting at the first. They mostly wait, so four run at once."""
import sys
import unittest

from . import test_mailroom


def each(suite):
    for item in suite:
        yield from each(item) if isinstance(item, unittest.TestSuite) else (item,)


which, of = int(sys.argv[1]), int(sys.argv[2])
chosen = list(each(unittest.defaultTestLoader.loadTestsFromModule(test_mailroom)))[which::of]
passed = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(chosen)).wasSuccessful()
sys.exit(not (passed and chosen))
