"""The hauling route planner.

- `places`: the board's place names (the game's own, from global.ini) matched to UEX's
  stations, cities, outposts, and points of interest, with the place tree behind each.
- `distance`: how far apart two places are, from UEX's distance data (fetched only for the
  places on the board, kept in the market cache) or, without it, from the tree.
- `travel`: how long a hop takes, the way it's flown: docking, climbing out of an
  atmosphere only when leaving a planet or moon, each quantum jump (the drive model in
  `drives.json`), gateway tunnels, and handling.
- `solve`: the stop order. Pickup before its drop, never more aboard than the ship holds,
  exact for normal boards, a local search above that, and the same answer every time.
- `plan`: the board's contracts turned into visits, solved, and laid out for the Route
  view.

It only shows things: it never sets a destination, presses a key, or changes a contract.

Live location is a seam for telemetry (the `here` argument of `plan.make_plan`, and
`ContractBoard.set_here`): until the game reports where the player is, they pick
Start From themselves.
"""
