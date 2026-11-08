"""`python3 -m effperm` runs the same command line as the installed command."""
import sys

from .cli import main

sys.exit(main())
