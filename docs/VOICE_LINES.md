# Voice Lines

Every type of line a character voice can have, when it plays, and how many each voice has recorded. It's the list to work from when giving another voice the same depth.

The tables are made from the voices themselves. Update them after an import, or after adding a type, with:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py record
```

## Replies

What a voice says back to a command. Every voice needs these.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `confirmed` | A command ran | Done. | 42 | 20 | 30 | 30 | 30 | 28 | 26 | 24 | 25 | 24 |
| `repeat` | It didn't catch what you said | Please repeat that. | 29 | 20 | 20 | 20 | 20 | 18 | 18 | 16 | 16 | 16 |
| `unavailable` | The command has no keybind | That has no key assigned. | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `aborted` | A Sequence or hold was stopped | Stopped. | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |

## Callouts

What a voice says on its own as you play. A voice speaks up about whatever it has lines for. Three lines or more of each keeps them fresh.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `morning` | Taking the controls, 5:00 to 12:00 | Good morning, Captain. All systems are in excellent order. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `afternoon` | Taking the controls, 12:00 to 17:00 | Good afternoon, Captain. Everything is running smoothly. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `evening` | Taking the controls, 17:00 to 22:00 | Good evening, Captain. The ship is yours. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `night` | Taking the controls, 22:00 to 5:00 | Hello, Captain. It's very late. I'm always awake. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `welcomeback` | Back in a ship after 15 minutes to 4 hours away, anywhere | Welcome back, Captain. | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| `respawn` | Waking up after dying | Hello, Captain. You died. You're all right now. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `qtundertwo` | A quantum trip of 1:30 to 2:00 starts (from 1:00 if the player allows it) | We'll be there in less than two minutes, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtunderthree` | A quantum trip of 2:00 to 3:00 starts | We'll be there in less than three minutes, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtunderfour` | A quantum trip of 3:00 to 4:00 starts | We'll be there in less than four minutes, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtunderfive` | A quantum trip of 4:00 to 5:00 starts | We'll be there in less than five minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtundersix` | A quantum trip of 5:00 to 6:00 starts | We'll be there in less than six minutes, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtaboutsix` | A quantum trip of 6:00 to 6:30 starts | We'll be there in about six minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutseven` | A quantum trip of 6:30 to 7:30 starts | We'll be there in about seven minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouteight` | A quantum trip of 7:30 to 8:30 starts | We'll be there in about eight minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutnine` | A quantum trip of 8:30 to 9:30 starts | We'll be there in about nine minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutten` | A quantum trip of 9:30 to 10:30 starts | We'll be there in about ten minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouteleven` | A quantum trip of 10:30 to 11:30 starts | We'll be there in about eleven minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouttwelve` | A quantum trip of 11:30 to 12:30 starts | We'll be there in about twelve minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutthirteen` | A quantum trip of 12:30 to 13:30 starts | We'll be there in about thirteen minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutfourteen` | A quantum trip of 13:30 to 14:30 starts | We'll be there in about fourteen minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutfifteen` | A quantum trip of 14:30 to 15:30 starts | We'll be there in about fifteen minutes, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtfive` | Five minutes of quantum travel left. Off to start with | Five minutes to arrival, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `qtthree` | Three minutes of quantum travel left. Off to start with | Three minutes to arrival, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `qtone` | One minute of quantum travel left. Off to start with | One minute to arrival, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `arrived` | Quantum travel ends at its destination, after 90 seconds or more | We have arrived, Captain. | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 |
| `landed` | Down for 3 seconds after a flight, anywhere. Not twice in 90 seconds | We have landed, Captain. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `landedport` | The same, at a station or city (mixed with `landed`) | We've landed. Freshen up while you're here. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `landedwild` | The same, out on a planet or moon (mixed with `landed`) | We're on the ground, Captain. That was nicely done. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `needrepair` | Down at a station or city with the hull under 95% | We've landed. The hull is damaged, Captain. This is a good place to repair it. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `needfuel` | Down at a station or city with hydrogen or quantum under 50% | We've landed. The tanks are under half, Captain. We should refuel. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `needboth` | Down at a station or city needing both | We've landed. We need repairs and fuel, Captain. Both are worth doing here. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `backport` | Back after 15 minutes, still at a station or city (mixed with `welcomeback`) | Welcome back, Captain. I hope you found what you needed. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `backwild` | Back after 15 minutes, still out in the wild (mixed with `welcomeback`) | You're back in one piece, Captain. I'm relieved. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `shieldhit` | First shield hit of a fight | Shields are taking damage, Captain. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `shielddown` | Shields are gone | The shields are down, Captain. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `hullhit` | First hull hit of a fight | The hull is damaged, Captain. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `hullthreequarters` | Hull falls to 75% | Hull integrity is at seventy-five percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `hullhalf` | Hull falls to 50% | Hull integrity is at fifty percent. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `hullquarter` | Hull falls to 25% | Hull integrity is critical. Twenty-five percent. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `targeted` | Someone targets the ship. Once, until it's been clear for 30 seconds | We are being targeted, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `missilelock` | Someone has a missile lock on the ship | We are missile locked, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `missile` | A missile is in the air, every 6 seconds | Missile incoming, Captain. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `fuellow` | Hydrogen falls to 25% | Hydrogen fuel is below twenty-five percent. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `fuelcritical` | Hydrogen falls to 10% | Hydrogen fuel is critical. Ten percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qfuellow` | Quantum fuel falls to 25% | Quantum fuel is below twenty-five percent. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qfuelcritical` | Quantum fuel falls to 10% | Quantum fuel is critical. Ten percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `foodlow` | Food falls to 25% | You should eat something, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `foodcritical` | Food falls to 10% | Your food level is critical. Please eat now. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `waterlow` | Water falls to 25% | You should drink something, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `watercritical` | Water falls to 10% | Your water level is critical. Please drink now. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `oxygen` | Oxygen starts falling | Your oxygen is falling, Captain. Check your helmet. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 6 | 4 | 4 |
| `oxygenfalling` | Oxygen is still falling, every 4 seconds | Your helmet, Captain. | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| `oxygencritical` | Oxygen is falling, under 25% | Oxygen is critical, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `oxygenstable` | Oxygen has held steady for 1.5 seconds | Your oxygen is stable, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `helmetoff` | You leave your seat with your helmet off | Your helmet, Captain. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `helmetair` | Your helmet is off where there's no air to breathe | Helmet, Captain. Now, please. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `toohot` | On foot in 60 °C or more for 3 seconds | It's dangerously hot out here, Captain. Watch your suit temperature. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `toocold` | On foot in -50 °C or less for 3 seconds | It's dangerously cold out here, Captain. Watch your suit temperature. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `radiation` | On foot in radiation for 3 seconds | I'm reading radiation at your position, Captain. Keep your exposure short. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimeone` | CrimeStat goes up to 1 | CrimeStat one. I saw nothing, Captain. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimetwo` | CrimeStat goes up to 2 | CrimeStat two. They're beginning to notice you. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimethree` | CrimeStat goes up to 3: a bounty | They've put out a bounty for your arrest, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `crimefour` | CrimeStat goes up to 4 | CrimeStat four. I advise against visiting any cities. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimefive` | CrimeStat goes up to 5 | CrimeStat five. Everyone is looking for you, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `crimeclear` | CrimeStat is cleared | Your CrimeStat has been cleared, Captain. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |

## Special Replies

Said to one command. One line is enough.

| Clip | When it plays | Example | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `undock` | You say "undock" while docked, instead of `confirmed` | I'm sorry, Dave. I'm afraid I can't do that... Just kidding. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |

## Still to Record

Nothing right now.

## Ideas

Types of line to consider next. None of these are built.

- **Made it out:** once, a minute after a fight that took the shields down or the hull under 50%.
- **New system:** the first time you come through a jump point into Stanton, Pyro, or Nyx.
- **Lawless space:** the first time you leave UEE space on a trip.
- **Safe with a full contract:** when the contract you're tracking is finished.
- **Long session:** after three hours in the pilot's seat, once: "You've been flying for three hours, Captain."
