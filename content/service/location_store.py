BANDUNG = (-6.9175, 107.6191)

_state = {"coords": None}


def set_coords(lat, lon):
    try:
        _state["coords"] = (float(lat), float(lon))
    except (TypeError, ValueError):
        pass


def get_coords():
    return _state["coords"] or BANDUNG


def has_real_coords():
    return _state["coords"] is not None