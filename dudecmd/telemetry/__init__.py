"""Game Link: Star Citizen's official game telemetry (sc.game.telemetry.v1, game 5.0 on).

The game runs a small local service (gRPC on 127.0.0.1:2942) once the player turns on
Options › Comms, FOIP, VR & Head Tracking › Game Telemetry. It streams what the player's
character and ship are doing about 20 times a second and, with Game Telemetry Actions on,
performs game actions a client asks for. Every call carries the passphrase the game keeps
in the player's profile.

Rules from the Star Citizen Developer Terms and Licence (sections 4 and 5), which this
package keeps to:

- The player starts every action. A frame may change what's shown, never what's pressed:
  nothing here calls trigger() because of what a frame said.
- Telemetry stays on this PC: nothing here sends it anywhere, pools it, or keeps it, except
  a recording the player makes on purpose (capture.py).
- The passphrase is read from the player's own profile and never logged.

schema/ holds CIG's .proto files (under the Developer Terms) and the code generated from them
by tools/update_telemetry_sdk.py.
"""

PORT = 2942
HOST = "127.0.0.1"
