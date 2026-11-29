"""Floor generation: from a run seed to the accepted room layout of one floor.

- ``floor_start``  per-floor values computed in ``Level::Init`` (curse, room count, ...)
- ``grid``         13x13 level grid geometry: room shapes, door slots
- ``layout``       ``LevelGenerator``: places rooms and finds dead ends
"""
