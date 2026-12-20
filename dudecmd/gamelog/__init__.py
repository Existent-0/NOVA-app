"""Reading Star Citizen's Game.log (spec section 3.4). Read-only, always.

patterns.json  the lines we know, as data, so a game patch is fixed without a release
parser.py      turns known lines into typed events
contracts.py   folds contract events into contracts (dedupe, shares, ends)
tailer.py      follows the log as the game writes it

Never send log contents anywhere. Never write to the log folder.
"""

from dudecmd.gamelog.contracts import Contract, ContractTracker
from dudecmd.gamelog.parser import Event, Parser, Pattern, load_patterns
from dudecmd.gamelog.tailer import Tailer

__all__ = [
    "Contract",
    "ContractTracker",
    "Event",
    "Parser",
    "Pattern",
    "Tailer",
    "load_patterns",
]
