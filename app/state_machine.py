def can_transition(current: str, target: str) -> bool:
    states = {
        "PLACED": ["ACCEPTED", "CANCELLED"],
        "ACCEPTED": ["READY", "CANCELLED"],
        "READY": ["PICKED_UP"],
        "PICKED_UP": ["DELIVERED"],
        "DELIVERED": [],
        "CANCELLED": []
    }

    if current not in states:
        return False

    if target in states[current]:
        return True

    return False
