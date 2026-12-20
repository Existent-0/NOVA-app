# Device maps

One JSON file per stick, throttle or pedals, named `<vendor>-<model>.json`. A map only
makes the Keybind Builder friendlier ("Stick 2: Trigger" instead of "Stick 2: Button 1");
everything works without one.

Only add a map you've checked against the maker's own manual or the device itself (press
each button in Windows' Game Controllers panel). Never guess a number.

```json
{
  "name": "Maker Model",
  "match": ["^Maker Model$"],
  "ids": ["231d:0201"],
  "side": "right",
  "axes": {"x": "Stick left and right", "y": "Stick forward and back", "rotz": "Twist"},
  "buttons": {"1": "Trigger", "2": "Thumb button"},
  "hats": {"1": "Top hat"},
  "source": "Maker's manual, page 4"
}
```

- `match`: regular expressions for the product name Windows and Star Citizen report.
- `ids`: USB vendor and product id, hex, `vvvv:pppp`. Either `match` or `ids` must hit.
- `side`: `left`, `right` or `either`: which hand it's normally held in.
- `axes`: Star Citizen's axis names (`x`, `y`, `z`, `rotx`, `roty`, `rotz`, `slider1`,
  `slider2`) to what the player moves.
- `buttons` and `hats`: numbered from 1, like the game.
- `source`: where the numbers came from. Required.

`tests/test_device_maps.py` checks every file here.
