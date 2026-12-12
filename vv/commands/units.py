"""Unit conversions (length, mass, temperature, area incl. 坪, volume, speed). Factors are exact where defined."""
from __future__ import annotations

import re

# unit key -> (dimension, factor to the base unit). Base: m, kg, m², L, km/h.
UNITS: dict[str, tuple[str, float]] = {
    "km": ("len", 1000), "m": ("len", 1), "cm": ("len", 0.01), "mm": ("len", 0.001),
    "mile": ("len", 1609.344), "yard": ("len", 0.9144), "foot": ("len", 0.3048), "inch": ("len", 0.0254),
    "kg": ("mass", 1), "g": ("mass", 0.001), "lb": ("mass", 0.45359237), "oz": ("mass", 0.028349523125),
    "jin": ("mass", 0.6),  # 台斤
    "m2": ("area", 1), "ping": ("area", 400 / 121), "sqft": ("area", 0.09290304), "acre": ("area", 4046.8564224),
    "l": ("vol", 1), "ml": ("vol", 0.001), "gal": ("vol", 3.785411784), "cup": ("vol", 0.2365882365),
    "kmh": ("speed", 1), "mph": ("speed", 1.609344),
    "c": ("temp", 1), "f": ("temp", 1), "k": ("temp", 1),
}
NAMES = {
    "en": {"km": "kilometres", "m": "metres", "cm": "centimetres", "mm": "millimetres", "mile": "miles", "yard": "yards",
           "foot": "feet", "inch": "inches", "kg": "kilograms", "g": "grams", "lb": "pounds", "oz": "ounces", "jin": "catties",
           "m2": "square metres", "ping": "ping", "sqft": "square feet", "acre": "acres", "l": "litres", "ml": "millilitres",
           "gal": "gallons", "cup": "cups", "kmh": "km/h", "mph": "mph", "c": "degrees Celsius", "f": "degrees Fahrenheit",
           "k": "kelvin"},
    "zh": {"km": "公里", "m": "公尺", "cm": "公分", "mm": "公釐", "mile": "英里", "yard": "碼", "foot": "英尺", "inch": "英寸",
           "kg": "公斤", "g": "公克", "lb": "磅", "oz": "盎司", "jin": "台斤", "m2": "平方公尺", "ping": "坪", "sqft": "平方英尺",
           "acre": "英畝", "l": "公升", "ml": "毫升", "gal": "加侖", "cup": "杯", "kmh": "公里每小時", "mph": "英里每小時",
           "c": "攝氏度", "f": "華氏度", "k": "克耳文"},
}
# Spoken/written aliases, longest first when matching.
ALIASES = {
    "kilometers": "km", "kilometres": "km", "kilometer": "km", "kilometre": "km", "km": "km", "公里": "km",
    "meters": "m", "metres": "m", "meter": "m", "metre": "m", "公尺": "m", "米": "m",
    "centimeters": "cm", "centimetres": "cm", "centimeter": "cm", "cm": "cm", "公分": "cm", "厘米": "cm",
    "millimeters": "mm", "mm": "mm", "公釐": "mm", "毫米": "mm",
    "miles": "mile", "mile": "mile", "mi": "mile", "英里": "mile", "哩": "mile",
    "yards": "yard", "yard": "yard", "碼": "yard",
    "feet": "foot", "foot": "foot", "ft": "foot", "英尺": "foot", "呎": "foot",
    "inches": "inch", "inch": "inch", "in": "inch", "英寸": "inch", "吋": "inch",
    "kilograms": "kg", "kilogram": "kg", "kilos": "kg", "kilo": "kg", "kg": "kg", "公斤": "kg",
    "grams": "g", "gram": "g", "g": "g", "公克": "g", "克": "g",
    "pounds": "lb", "pound": "lb", "lbs": "lb", "lb": "lb", "磅": "lb",
    "ounces": "oz", "ounce": "oz", "oz": "oz", "盎司": "oz",
    "台斤": "jin", "斤": "jin", "catties": "jin",
    "square meters": "m2", "square metres": "m2", "sq m": "m2", "m2": "m2", "平方公尺": "m2", "平方米": "m2",
    "ping": "ping", "坪": "ping", "square feet": "sqft", "sq ft": "sqft", "平方英尺": "sqft", "acres": "acre", "英畝": "acre",
    "liters": "l", "litres": "l", "liter": "l", "litre": "l", "公升": "l", "升": "l",
    "milliliters": "ml", "millilitres": "ml", "ml": "ml", "毫升": "ml", "c.c.": "ml", "cc": "ml",
    "gallons": "gal", "gallon": "gal", "加侖": "gal", "cups": "cup", "cup": "cup",
    "km/h": "kmh", "kph": "kmh", "公里每小時": "kmh", "時速": "kmh", "mph": "mph", "miles per hour": "mph",
    "celsius": "c", "centigrade": "c", "°c": "c", "攝氏": "c", "度c": "c",
    "f": "f", "c": "c", "fahrenheit": "f", "°f": "f", "華氏": "f", "kelvin": "k",
}
_ALIAS_RE = "|".join(sorted((re.escape(a) for a in ALIASES), key=len, reverse=True))
_NUM = r"(-?\d+(?:\.\d+)?)"


def _temp(v: float, a: str, b: str) -> float:
    c = v if a == "c" else (v - 32) * 5 / 9 if a == "f" else v - 273.15
    return c if b == "c" else c * 9 / 5 + 32 if b == "f" else c + 273.15


def convert(value: float, src: str, dst: str) -> float:
    da, fa = UNITS[src]
    db, fb = UNITS[dst]
    if da != db:
        raise ValueError("incompatible units")
    return _temp(value, src, dst) if da == "temp" else value * fa / fb


def _unit_at(s: str, pos: int) -> tuple[str, int] | None:
    m = re.compile(r"\s*(?:degrees?\s+|度\s*)?(" + _ALIAS_RE + r")(?![a-z])").match(s, pos)
    return (ALIASES[m.group(1)], m.end()) if m else None


def find_conversion(t: str, tl: str) -> dict | None:
    """{"value", "from", "to"} for "10 miles in km", "convert 70 F to C", 「三十坪是幾平方公尺」, 「5公里等於幾英里」."""
    s = tl
    m = re.search(r"(華氏|攝氏)\s*" + _NUM + r"\s*度?.*?(華氏|攝氏)", t)
    if m and m.group(1) != m.group(3):
        return {"value": float(m.group(2)), "from": ALIASES[m.group(1)], "to": ALIASES[m.group(3)]}
    if not (re.search(r"\b(?:in|to|into|convert|how many|how much|equals?|is)\b", s) or re.search(r"幾|多少|換算|等於|轉|是", t)):
        return None
    for m in re.finditer(_NUM, s):
        u = _unit_at(s, m.end())
        if not u:
            continue
        src, end = u
        rest = s[end:]
        # the target: the first other known unit after a connector word
        mt = re.search(r"(?:\bin\b|\bto\b|\binto\b|\bas\b|幾|多少|換成|轉成|換算成|等於|是)\s*(?:個|幾)?\s*(?:degrees?\s+)?(" + _ALIAS_RE + r")(?![a-z])", rest)
        if not mt:
            mt = re.search(r"how many\s+(" + _ALIAS_RE + r")(?![a-z])", s)
        if not mt:
            continue
        dst = ALIASES[mt.group(1)]
        if dst == src or UNITS[src][0] != UNITS[dst][0]:
            continue
        return {"value": float(m.group(1)), "from": src, "to": dst}
    return None
