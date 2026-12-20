"""UEX Lookup (spec 7B, Epic F): prices from UEX (uexcorp.space), looked up on demand.

- `api`: the UEX client. Counts every call, backs off when UEX says to, never retries in
  a tight loop. Nothing calls it until the player opens UEX Lookup or asks for a price.
- `cache`: what UEX sent, in a small SQLite file in app data, kept as long as UEX's own
  Cache-Control says it stays current. Offline, the last answer still shows, with its age.
- `catalog`: commodities and items to search, built from the cache.
- `search`: local, deterministic search with aliases ("quant" is Quantainium).
- `results`: the rows a result shows (where to sell, where to buy, the going rate).

UEX's data is community-reported. Every number shows its age and source.
"""
