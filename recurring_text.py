# /// script
# requires-python = "==3.13.*"
# dependencies = [
#     "fastembed==0.9.1",
#     "numpy==2.5.5",
#     "rapidfuzz==3.14.5",
#     "snowballstemmer==3.0.1",
# ]
# ///
"""Launch Catchphrase from the command line."""

from catchphrase.cli import main

if __name__ == "__main__":
    main()
