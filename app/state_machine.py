class InvalidTransition(Exception):
    pass


class StateMachine:
    """A named set of allowed transitions, shared by every entity that has a lifecycle."""

    def __init__(self, name: str, allowed: dict):
        self.name = name
        self.allowed = allowed

    def check(self, from_state, to_state) -> None:
        if to_state not in self.allowed[from_state]:
            raise InvalidTransition(f"{self.name}: {from_state.value} -> {to_state.value}")