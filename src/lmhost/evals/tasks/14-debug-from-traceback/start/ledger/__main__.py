"""Command line: python3 -m ledger summary FILE"""

import sys

from .io import read_entries
from .report import monthly_summary


def main(argv):
    if len(argv) != 2 or argv[0] != "summary":
        print("usage: python3 -m ledger summary FILE", file=sys.stderr)
        return 2
    print(monthly_summary(read_entries(argv[1])))
    return 0


sys.exit(main(sys.argv[1:]))
