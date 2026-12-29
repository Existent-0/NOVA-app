# Voice Lines

Every type of line a character voice can have, when it plays, and how many each voice has recorded. It's the list to work from when giving another voice the same depth.

The tables are made from the voices themselves. Update them after an import, or after adding a type, with:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py record
```

## Replies

What a voice says back to a command. Every voice needs these.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Jeeves | Officer | Tactical |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `confirmed` | A command ran | Done. | 42 | 20 | 30 | 30 | 30 | 28 | 26 | 25 | 24 | 24 |
| `repeat` | It didn't catch what you said | Please repeat that. | 29 | 20 | 20 | 20 | 20 | 18 | 18 | 16 | 16 | 16 |
| `unavailable` | The command has no keybind | That has no key assigned. | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `aborted` | A Sequence or hold was stopped | Stopped. | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |

## Callouts

What a voice says on its own as you play. Only the guide voice (`GUIDE_VOICE` in `dudecmd/telemetry/callouts.py`) makes them for now, so open that up when a second voice has them. Three lines or more of each keeps them fresh.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Jeeves | Officer | Tactical |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `morning` | Taking the controls, 5:00 to 12:00 | Good morning, Captain. All systems are in excellent order. | 5 | – | – | – | – | – | – | – | – | – |
| `afternoon` | Taking the controls, 12:00 to 17:00 | Good afternoon, Captain. Everything is running smoothly. | 5 | – | – | – | – | – | – | – | – | – |
| `evening` | Taking the controls, 17:00 to 22:00 | Good evening, Captain. The ship is yours. | 5 | – | – | – | – | – | – | – | – | – |
| `night` | Taking the controls, 22:00 to 5:00 | Hello, Captain. It's very late. I'm always awake. | 5 | – | – | – | – | – | – | – | – | – |
| `welcomeback` | Back in a ship after 15 minutes to 4 hours away, anywhere | Welcome back, Captain. | 10 | – | – | – | – | – | – | – | – | – |
| `respawn` | Waking up after dying | Hello, Captain. You died. You're all right now. | 6 | – | – | – | – | – | – | – | – | – |
| `qtundertwo` | Quantum trip starts, 1:15 to 2:00 long | We'll be there in less than two minutes, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `qtunderthree` | Quantum trip starts, 2:00 to 3:00 long | We'll be there in less than three minutes, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `qtunderfour` | Quantum trip starts, 3:00 to 4:00 long | We'll be there in less than four minutes, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `qtundersix` | Quantum trip starts, 5:00 to 6:00 long | We'll be there in less than six minutes, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `qtfive` | Five minutes of quantum travel left | Five minutes to arrival, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `qtthree` | Three minutes of quantum travel left | Three minutes to arrival, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `qtone` | One minute of quantum travel left | One minute to arrival, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `arrived` | Quantum travel ends at its destination | We have arrived, Captain. | 8 | – | – | – | – | – | – | – | – | – |
| `landed` | Down for 3 seconds after a flight, anywhere | We have landed, Captain. | 6 | – | – | – | – | – | – | – | – | – |
| `landedport` | The same, at a station or safe city (mixed with `landed`) | We've landed. Freshen up while you're here. | 6 | – | – | – | – | – | – | – | – | – |
| `landedwild` | The same, out on a planet or moon (mixed with `landed`) | We're on the ground, Captain. That was nicely done. | 6 | – | – | – | – | – | – | – | – | – |
| `needrepair` | Down at a station or safe city with the hull under 95% | We've landed. The hull is damaged, Captain. This is a good place to repair it. | 4 | – | – | – | – | – | – | – | – | – |
| `needfuel` | Down at a station or safe city with hydrogen or quantum under 50% | We've landed. The tanks are under half, Captain. We should refuel. | 4 | – | – | – | – | – | – | – | – | – |
| `needboth` | Down at a station or safe city needing both | We've landed. We need repairs and fuel, Captain. Both are worth doing here. | 3 | – | – | – | – | – | – | – | – | – |
| `backport` | Back after 15 minutes, still at a station or safe city (mixed with `welcomeback`) | Welcome back, Captain. I hope you found what you needed. | 5 | – | – | – | – | – | – | – | – | – |
| `backwild` | Back after 15 minutes, still out in the wild (mixed with `welcomeback`) | You're back in one piece, Captain. I'm relieved. | 4 | – | – | – | – | – | – | – | – | – |
| `shieldhit` | First shield hit of a fight | Shields are taking damage, Captain. | 6 | – | – | – | – | – | – | – | – | – |
| `shielddown` | Shields are gone | The shields are down, Captain. | 6 | – | – | – | – | – | – | – | – | – |
| `hullhit` | First hull hit of a fight | The hull is damaged, Captain. | 6 | – | – | – | – | – | – | – | – | – |
| `hullthreequarters` | Hull falls to 75% | Hull integrity is at seventy-five percent. | 3 | – | – | – | – | – | – | – | – | – |
| `hullhalf` | Hull falls to 50% | Hull integrity is at fifty percent. | 4 | – | – | – | – | – | – | – | – | – |
| `hullquarter` | Hull falls to 25% | Hull integrity is critical. Twenty-five percent. | 4 | – | – | – | – | – | – | – | – | – |
| `missile` | The ship warns of a missile | Missile incoming, Captain. | 6 | – | – | – | – | – | – | – | – | – |
| `fuellow` | Hydrogen falls to 25% | Hydrogen fuel is below twenty-five percent. | 4 | – | – | – | – | – | – | – | – | – |
| `fuelcritical` | Hydrogen falls to 10% | Hydrogen fuel is critical. Ten percent. | 3 | – | – | – | – | – | – | – | – | – |
| `qfuellow` | Quantum fuel falls to 25% | Quantum fuel is below twenty-five percent. | 4 | – | – | – | – | – | – | – | – | – |
| `qfuelcritical` | Quantum fuel falls to 10% | Quantum fuel is critical. Ten percent. | 3 | – | – | – | – | – | – | – | – | – |
| `foodlow` | Food falls to 25% | You should eat something, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `foodcritical` | Food falls to 10% | Your food level is critical. Please eat now. | 3 | – | – | – | – | – | – | – | – | – |
| `waterlow` | Water falls to 25% | You should drink something, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `watercritical` | Water falls to 10% | Your water level is critical. Please drink now. | 3 | – | – | – | – | – | – | – | – | – |
| `oxygen` | Oxygen starts falling | Your oxygen is falling, Captain. Check your helmet. | 4 | – | – | – | – | – | – | – | – | – |
| `oxygenfalling` | Oxygen is still falling, every 4 seconds | Your helmet, Captain. | 10 | – | – | – | – | – | – | – | – | – |
| `oxygencritical` | Oxygen is falling, under 25% | Oxygen is critical, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `oxygenstable` | Oxygen has held steady for 1.5 seconds | Your oxygen is stable, Captain. | 5 | – | – | – | – | – | – | – | – | – |
| `toohot` | On foot in 60 °C or more for 3 seconds | It's dangerously hot out here, Captain. Watch your suit temperature. | 3 | – | – | – | – | – | – | – | – | – |
| `toocold` | On foot in -50 °C or less for 3 seconds | It's dangerously cold out here, Captain. Watch your suit temperature. | 3 | – | – | – | – | – | – | – | – | – |
| `radiation` | On foot in radiation for 3 seconds | I'm reading radiation at your position, Captain. Keep your exposure short. | 3 | – | – | – | – | – | – | – | – | – |
| `crimeone` | CrimeStat goes up to 1 | CrimeStat one. I saw nothing, Captain. | 3 | – | – | – | – | – | – | – | – | – |
| `crimetwo` | CrimeStat goes up to 2 | CrimeStat two. They're beginning to notice you. | 3 | – | – | – | – | – | – | – | – | – |
| `crimethree` | CrimeStat goes up to 3: a bounty | They've put out a bounty for your arrest, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `crimefour` | CrimeStat goes up to 4 | CrimeStat four. I advise against visiting any cities. | 3 | – | – | – | – | – | – | – | – | – |
| `crimefive` | CrimeStat goes up to 5 | CrimeStat five. Everyone is looking for you, Captain. | 4 | – | – | – | – | – | – | – | – | – |
| `crimeclear` | CrimeStat is cleared | Your CrimeStat has been cleared, Captain. | 4 | – | – | – | – | – | – | – | – | – |

## Special Replies

Said to one command, by the guide voice only. One line is enough.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Jeeves | Officer | Tactical |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `undock` | You say "undock" while docked, instead of `confirmed` | I'm sorry, Dave. I'm afraid I can't do that... Just kidding. | 1 | – | – | – | – | – | – | – | – | – |

## Still to Record

- **Burnout:** every callout and special reply
- **Driftwood:** every callout and special reply
- **Haze:** every callout and special reply
- **Joe:** every callout and special reply
- **Duchess:** every callout and special reply
- **Vanguard:** every callout and special reply
- **Jeeves:** every callout and special reply
- **Officer:** every callout and special reply
- **Tactical:** every callout and special reply

## Ideas

Types of line to consider next. None of these are built.

- **Made it out:** once, a minute after a fight that took the shields down or the hull under 50%.
- **New system:** the first time you come through a jump point into Stanton, Pyro, or Nyx.
- **Lawless space:** the first time you leave UEE space on a trip.
- **Safe with a full contract:** when the contract you're tracking is finished.
- **Long session:** after three hours in the pilot's seat, once: "You've been flying for three hours, Captain."
