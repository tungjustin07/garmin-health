# Data source registry.
# Each entry must be a module under sources/ with a fetch(date) -> dict function.
# To add a new source: create sources/myapp.py with `def fetch(date: date) -> dict`,
# then append its name here.

SOURCES = [
    "garmin",       # Garmin-native: sleep score, body battery, stress, training readiness, VO2 max
    "calendar",
    "weather",
    "manual_log",
]
