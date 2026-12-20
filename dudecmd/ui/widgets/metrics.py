"""The main window's grid: every size is a multiple of 4 px. Code and the stylesheet use
these so panels line up across columns (docs/DESIGN.md, "The main window")."""

TOPBAR = 72  # the 64 px logo tile with 4 px above and below
HEAD = 48  # a panel's heading row; the same in every column so the lines meet
SUBBAR = 40  # a second row under a heading (filter chips, the mapping pick)
TABLE_HEAD = 30  # a list's column headings
CTL = 28  # buttons, text boxes, drop-downs
ROW = 28  # list rows
GROUP = 32  # a group heading inside a list
STATUS = 28  # the status bar
PAD = 16  # from a panel's edge to its content
GAP = 8  # between controls
FOLD = 16  # the [−]/[+] box on a group heading
