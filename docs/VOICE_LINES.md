# Voice Lines

Every type of line a character voice can have, when it plays, and how many each voice has recorded. It's the list to work from when giving another voice the same depth.

The tables are made from the voices themselves. Update them after an import, or after adding a type, with:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py record
```

## Replies

What a voice says back to a command. Every voice needs these.

| Clip | When it plays | Example | Heckle | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `confirmed` | A command ran | Done. | 70 | 42 | 20 | 30 | 30 | 30 | 28 | 26 | 24 | 25 | 24 |
| `repeat` | It didn't catch what you said | What? | 35 | 29 | 20 | 20 | 20 | 20 | 18 | 18 | 16 | 16 | 16 |
| `unavailable` | The command has no keybind | There's no key for that. There's barely a plan for that. | 15 | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `aborted` | A Sequence or hold was stopped | Stopped. | 15 | 12 | 15 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |

## Callouts

What a voice says on its own as you play. A voice speaks up about whatever it has lines for. Three lines or more of each keeps them fresh.

| Clip | When it plays | Example | Heckle | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `morning` | Taking the controls, 5:00 to 12:00 | Morning, champ. I was having such a nice time without you. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `afternoon` | Taking the controls, 12:00 to 17:00 | Good afternoon. Nice of you to show up. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `evening` | Taking the controls, 17:00 to 22:00 | Evening, champ. Out of better options? | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `night` | Taking the controls, 22:00 to 5:00 | Do you know what time it is? I do. Go to bed. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `welcomeback` | Back in a ship after 15 minutes to 4 hours away, anywhere | Oh good. You're back. | 20 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| `respawn` | Waking up after dying | You died. I'd say I was shocked, but I've seen you fly. | 14 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `qtaboutone` | A quantum trip of 1:00 to 1:25 starts (if the player allows it) | About a minute. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtundertwo` | A quantum trip of 1:25 to 1:50 starts | Less than two minutes. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtabouttwo` | A quantum trip of 1:50 to 2:30 starts | About two minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtunderthree` | A quantum trip of 2:30 to 2:50 starts | Less than three minutes. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtaboutthree` | A quantum trip of 2:50 to 3:30 starts | About three minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtunderfour` | A quantum trip of 3:30 to 3:50 starts | Less than four minutes. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtaboutfour` | A quantum trip of 3:50 to 4:30 starts | About four minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtunderfive` | A quantum trip of 4:30 to 4:50 starts | Less than five minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutfive` | A quantum trip of 4:50 to 5:30 starts | About five minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtundersix` | A quantum trip of 5:30 to 5:50 starts | Less than six minutes. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qtaboutsix` | A quantum trip of 5:50 to 6:30 starts | About six minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutseven` | A quantum trip of 6:30 to 7:30 starts | About seven minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouteight` | A quantum trip of 7:30 to 8:30 starts | About eight minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutnine` | A quantum trip of 8:30 to 9:30 starts | About nine minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutten` | A quantum trip of 9:30 to 10:30 starts | About ten minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouteleven` | A quantum trip of 10:30 to 11:30 starts | About eleven minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtabouttwelve` | A quantum trip of 11:30 to 12:30 starts | About twelve minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutthirteen` | A quantum trip of 12:30 to 13:30 starts | About thirteen minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutfourteen` | A quantum trip of 13:30 to 14:30 starts | About fourteen minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtaboutfifteen` | A quantum trip of 14:30 to 15:30 starts | About fifteen minutes. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qtfive` | Five minutes of quantum travel left. Off to start with | Five minutes left. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `qtthree` | Three minutes of quantum travel left. Off to start with | Three minutes left. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `qtone` | One minute of quantum travel left. Off to start with | One minute left. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `arrived` | Quantum travel ends at its destination, after 90 seconds or more | We're here. | 16 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 |
| `landed` | Down for 3 seconds after a flight, anywhere. Not twice in 90 seconds | We're down. | 12 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `landedport` | The same, at a station or city (mixed with `landed`) | We're parked. Try not to buy anything stupid. | 30 | 30 | 30 | 30 | 30 | 30 | 30 | 30 | 30 | 30 | 30 |
| `landedwild` | The same, out on a planet or moon (mixed with `landed`) | We're down in the middle of nowhere. Nice pick. | 12 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `needrepair` | Down at a station or city with the hull under 95% | We've landed. The hull needs repairs. I'm not naming names, Captain Crash. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `needfuel` | Down at a station or city with hydrogen or quantum under 50% | We've landed. We're under half a tank, because somebody's got a heavy foot. Fill it up. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `needboth` | Down at a station or city needing both | We've landed. We need repairs, fuel, and a better pilot. Start with the first two. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `backport` | Back after 15 minutes, still at a station or city (mixed with `welcomeback`) | Welcome back. Did you buy the stupid thing? You did, didn't you? | 10 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `backwild` | Back after 15 minutes, still out in the wild (mixed with `welcomeback`) | You made it back. The wildlife must've been full. | 8 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `shieldhit` | First shield hit of a fight | We're being shot at. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `shielddown` | Shields are gone | Shields are down. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `hullhit` | First hull hit of a fight | They hit the hull. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `hullthreequarters` | Hull falls to 75% | Hull's at seventy-five percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `hullhalf` | Hull falls to 50% | Hull's at fifty percent. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `hullquarter` | Hull falls to 25% | Hull's at twenty-five percent. Get out of here. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `targeted` | Someone targets the ship. Once, until it's been clear for 30 seconds | We're being targeted. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `missilelock` | Someone has a missile lock on the ship | We're missile locked. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `missile` | A missile is in the air, every 6 seconds | Missile. | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| `fall` | Leaving your seat in gravity without having landed | Sit down. We haven't landed. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `sinking` | Falling over 40 m/s with little room left for the ship to stop | We're dropping too fast. Slow down. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `pullup` | About to hit the ground: under 4 seconds, or 3 in a slow drop | Pull up. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `heightkilometer` | Coming down through 1 kilometer | Under one kilometer. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `heightfivehundred` | Coming down through 500 meters | Five hundred meters. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `heightthreehundred` | Coming down through 300 meters | Three hundred meters. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `heighthundred` | Coming down through 100 meters | One hundred meters. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `gearup` | Under 50 meters and slow with the gear up, after a minute well clear of the ground | Landing gear's still up, genius. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `doorsopen` | Flying over 10 m/s with a door open for 3 seconds | There's a door open. Lovely breeze. Close it. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `unlocked` | Up from a landed, unlocked ship for 20 seconds, away from stations and cities | You left the ship unlocked, champ. Free to a good home, are we? | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `powertrouble` | The power warning light is red for 3 seconds | There's a fault in the power. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `coolingtrouble` | The cooling warning light is red for 3 seconds | There's a fault in the cooling. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `thrustertrouble` | The thruster warning light is red for 3 seconds, away from quantum travel | There's a fault in the thrusters. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `decoyslow` | A quarter of the decoys left | We're low on decoys. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `decoysout` | No decoys left | We're out of decoys. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `noiselow` | A quarter of the noise left | We're low on noise. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `noiseout` | No noise left | We're out of noise. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `gravityin` | Entering gravity, except when a jump stays at the same planet | Entering gravity. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `gravityinplanet` | The same, at a planet (mixed with `gravityin`) | We're in the planet's gravity. | 4 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `gravityinmoon` | The same, at a moon (mixed with `gravityin`) | We're in the moon's gravity. | 4 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `gravityout` | Out of gravity for 3 seconds, not by quantum travel, where there's air | We're in zero G now. | 5 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `gravityoutplanet` | The same, at a planet (mixed with `gravityout`) | We've left the planet's gravity. | 4 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `gravityoutmoon` | The same, at a moon (mixed with `gravityout`) | We've left the moon's gravity. | 4 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `armisticein` | Flying into an armistice zone | Entering an armistice zone. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `armisticeout` | Flying out of an armistice zone | Leaving the armistice zone. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `fuellow` | Hydrogen falls to 25% | Hydrogen's under twenty-five percent. | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `fuelcritical` | Hydrogen falls to 10% | Hydrogen's at ten percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `qfuellow` | Quantum fuel falls to 25% | Quantum fuel's under twenty-five percent. | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `qfuelcritical` | Quantum fuel falls to 10% | Quantum fuel's at ten percent. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `foodlow` | Food falls to 25% | You should eat something, champ. You're getting that look. | 6 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `foodcritical` | Food falls to 10% | Your food's at ten percent. Eat something. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `waterlow` | Water falls to 25% | You should drink something, champ. A houseplant would've quit by now. | 6 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `watercritical` | Water falls to 10% | Your water's at ten percent. Drink something. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `oxygen` | Oxygen starts falling | Your oxygen's dropping. Helmet. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 6 | 4 | 4 |
| `oxygenfalling` | Oxygen is still falling, every 4 seconds | Helmet. | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| `oxygencritical` | Oxygen is falling, under 25% | Your oxygen's critical. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `oxygenstable` | Oxygen has held steady for 1.5 seconds | Oxygen's stable. Let's never do that again. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `helmetoff` | You leave your seat with your helmet off, except in a hangar | Your helmet's off, genius. | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `helmetair` | Your helmet is off where there's no air to breathe | There's no air here. Helmet on. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `helmetboard` | You take the controls of a ship with your helmet off, after any greeting | Flying without your helmet, are we? | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| `toohot` | On foot in 60 °C or more for 3 seconds | It's dangerously hot out here. Watch your suit. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `toocold` | On foot in -50 °C or less for 3 seconds | It's dangerously cold out here. Watch your suit. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `radiation` | On foot in radiation for 3 seconds | There's radiation here. Don't hang around. | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `objectivedone` | An objective of the tracked contract is done | Objective done. Only took you forever. | 4 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `contractten` | 10 minutes left on the tracked contract | Ten minutes left on the contract. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `contracttwo` | 2 minutes left on the tracked contract | Two minutes left on the contract. | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `crimeone` | CrimeStat goes up to 1 | CrimeStat one. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimetwo` | CrimeStat goes up to 2 | CrimeStat two. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimethree` | CrimeStat goes up to 3: a bounty | CrimeStat three. There's a bounty on you. | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `crimefour` | CrimeStat goes up to 4 | CrimeStat four. Stay away from security. | 4 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| `crimefive` | CrimeStat goes up to 5 | CrimeStat five. Everybody's looking for you. | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| `crimeclear` | CrimeStat is cleared | Your CrimeStat's cleared. | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |

## Special Replies

Said to one command. One line is enough.

| Clip | When it plays | Example | Heckle | C-H4L | Burnout | Driftwood | Haze | Joe | Duchess | Vanguard | Tactical | Jeeves | Officer |
|---|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `undock` | You say "undock" while docked, instead of `confirmed` | No. Oh, your face. Fine, we're going. | 2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `statusgood` | You say "status report" and nothing is wrong | Everything works. I know. I'm as confused as you are. | 3 | 3 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `parthull` | Status report, joined with a state: “Hull: …” | Hull: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partpower` | Status report, joined with a state: “Power plant: …” | Power plant: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partshields` | Status report, joined with a state: “Shields: …” | Shields: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partthrusters` | Status report, joined with a state: “Thrusters: …” | Thrusters: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partweapons` | Status report, joined with a state: “Weapons: …” | Weapons: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partcooling` | Status report, joined with a state: “Cooling: …” | Cooling: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partlife` | Status report, joined with a state: “Life support: …” | Life support: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partquantum` | Status report, joined with a state: “Quantum drive: …” | Quantum drive: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `parthydrogen` | Status report, joined with a state: “Hydrogen: …” | Hydrogen: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partqfuel` | Status report, joined with a state: “Quantum fuel: …” | Quantum fuel: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partdecoys` | Status report, joined with a state: “Decoys: …” | Decoys: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partnoise` | Status report, joined with a state: “Noise: …” | Noise: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partdoors` | Status report, joined with a state: “Doors: …” | Doors: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partoxygen` | Status report, joined with a state: “Oxygen: …” | Oxygen: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partfood` | Status report, joined with a state: “Food: …” | Food: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `partwater` | Status report, joined with a state: “Water: …” | Water: | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isdamaged` | Status report, joined with a part: “…: Damaged” | Damaged. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `iscritical` | Status report, joined with a part: “…: Critical” | Critical. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isdown` | Status report, joined with a part: “…: Down” | Down. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isoffline` | Status report, joined with a part: “…: Offline” | Offline. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isfault` | Status report, joined with a part: “…: Fault” | Fault. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `islow` | Status report, joined with a part: “…: Low” | Low. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isout` | Status report, joined with a part: “…: Empty” | Empty. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `isopen` | Status report, joined with a part: “…: Open” | Open. | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |

## Still to Record

Nothing right now.

## Ideas

Types of line to consider next. None of these are built.

- **Made it out:** once, a minute after a fight that took the shields down or the hull under 50%.
- **New system:** the first time you come through a jump point into Stanton, Pyro, or Nyx.
- **Lawless space:** the first time you leave UEE space on a trip.
- **Safe with a full contract:** when the contract you're tracking is finished.
- **Long session:** after three hours in the pilot's seat, once: "You've been flying for three hours, Captain."
