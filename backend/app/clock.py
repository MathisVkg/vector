"""Today's date for planning (TASK-016: a started week is planned only from today).

One function, so tests can pin the day; the planner never reads the system clock itself.
"""

from datetime import date


def today() -> date:
    return date.today()
