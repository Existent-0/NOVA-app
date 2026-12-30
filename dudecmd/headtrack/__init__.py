"""Head tracking: a webcam turns the player's head into the character's.

docs/HEAD_TRACKING.md is the design.

    shape.py    a raw head rotation -> the view the game is given
    output.py   the view -> the shared memory that opentrack's NPClient64.dll reads
    install.py  the bundled DLL, and pointing the game at it
    trace.py    recorded head movement (numbers only), for tests and replays
    camera.py   opens the webcam, with a time limit on every step
    models.py   Face Mesh, and the far-turn model for what Face Mesh can't see
    tracker.py  finding center, choosing between the models, recentering
    worker.py   the loop, and the process it runs in while the game is running

    python -m dudecmd.headtrack    install, remove, status, fetch, run, replay, summary
"""
