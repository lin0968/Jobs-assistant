"""Assistant commands: timers, stopwatch, world clock, calculations and conversions, weather, daily briefing.

    cmd = parse(text)                       # rules only; None -> normal chat turn
    result = await executor.run(cmd, lang, user)   # result.say (spoken), result.action (page), result.to_event()
"""
from .catalogue import CATALOGUE
from .executors import CommandResult, Executor
from .rules import Command, parse

__all__ = ["CATALOGUE", "Command", "CommandResult", "Executor", "parse"]
