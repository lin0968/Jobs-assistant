"""The command catalogue: what each command does, how it is said (examples), which data it needs.

The rules in rules.py decide clear phrasings; the catalogue is what an LLM chooser would be shown for borderline
ones (only a few of the most relevant commands), and what docs/COMMANDS.md lists.
"""
from __future__ import annotations

CATALOGUE: dict[str, dict] = {
    "timer_start": {"data": "seconds", "examples": ["set a timer for 5 minutes", "倒數十分鐘"], "runs": "page timer (action)"},
    "timer_add": {"data": "seconds", "examples": ["add 2 minutes to the timer", "計時器再加五分鐘"], "runs": "page timer (action)"},
    "timer_left": {"data": "-", "examples": ["how much time is left", "計時還剩多久"], "runs": "server timer state"},
    "timer_pause": {"data": "-", "examples": ["pause the timer", "暫停計時"], "runs": "page timer (action)"},
    "timer_resume": {"data": "-", "examples": ["resume the timer", "繼續計時"], "runs": "page timer (action)"},
    "timer_cancel": {"data": "-", "examples": ["cancel the timer", "取消計時"], "runs": "page timer (action)"},
    "stopwatch_start": {"data": "-", "examples": ["start the stopwatch", "開始碼錶"], "runs": "page stopwatch (action)"},
    "stopwatch_stop": {"data": "-", "examples": ["stop the stopwatch", "停止碼錶"], "runs": "server state + page"},
    "stopwatch_reset": {"data": "-", "examples": ["reset the stopwatch", "碼錶歸零"], "runs": "page stopwatch (action)"},
    "world_clock": {"data": "city", "examples": ["what time is it in London", "東京現在幾點"], "runs": "zoneinfo"},
    "calc": {"data": "expression", "examples": ["what's 12 times 7", "兩百乘以三等於多少"], "runs": "safe evaluator"},
    "percent": {"data": "percent, of", "examples": ["15 percent of 80", "八十的百分之十五"], "runs": "code"},
    "percent_of": {"data": "part, whole", "examples": ["what percent is 30 of 120"], "runs": "code"},
    "tip": {"data": "bill, percent, people", "examples": ["15% tip on 60 dollars", "一千二的小費百分之十"], "runs": "code"},
    "split": {"data": "total, people", "examples": ["split 1200 between 4 people", "一千二百元四個人平分"], "runs": "code"},
    "convert": {"data": "value, from, to", "examples": ["10 miles in km", "三十坪是幾平方公尺"], "runs": "unit table"},
    "weather_today": {"data": "-", "examples": ["what's the weather", "今天天氣如何"], "runs": "Open-Meteo"},
    "weather_tomorrow": {"data": "-", "examples": ["will it rain tomorrow", "明天會下雨嗎"], "runs": "Open-Meteo"},
    "weather_hourly": {"data": "-", "examples": ["weather for the next few hours", "接下來幾個小時天氣"], "runs": "Open-Meteo"},
    "weather_weekend": {"data": "-", "examples": ["weather this weekend", "週末天氣"], "runs": "Open-Meteo"},
    "sun": {"data": "day", "examples": ["when is sunset", "明天幾點日出"], "runs": "Open-Meteo"},
    "uv": {"data": "day", "examples": ["what's the UV index", "今天紫外線強嗎"], "runs": "Open-Meteo"},
    "briefing": {"data": "-", "examples": ["what's my update", "今天有什麼"], "runs": "date + weather (+ reminders)"},
}

# City -> (IANA zone, English name, Chinese name). Keys: lower-case English and Traditional Chinese spellings.
_CITY_LIST = [
    ("Asia/Taipei", "Taipei", "台北", ["taipei", "taiwan", "台北", "臺北", "台灣", "臺灣"]),
    ("Asia/Taipei", "Kaohsiung", "高雄", ["kaohsiung", "高雄"]),
    ("Asia/Tokyo", "Tokyo", "東京", ["tokyo", "japan", "東京", "日本", "大阪", "osaka"]),
    ("Asia/Seoul", "Seoul", "首爾", ["seoul", "korea", "首爾", "韓國"]),
    ("Asia/Shanghai", "Beijing", "北京", ["beijing", "shanghai", "china", "北京", "上海", "中國"]),
    ("Asia/Hong_Kong", "Hong Kong", "香港", ["hong kong", "香港"]),
    ("Asia/Singapore", "Singapore", "新加坡", ["singapore", "新加坡"]),
    ("Asia/Bangkok", "Bangkok", "曼谷", ["bangkok", "thailand", "曼谷", "泰國"]),
    ("Asia/Kolkata", "Delhi", "德里", ["delhi", "new delhi", "mumbai", "india", "德里", "孟買", "印度"]),
    ("Asia/Dubai", "Dubai", "杜拜", ["dubai", "杜拜"]),
    ("Europe/London", "London", "倫敦", ["london", "uk", "england", "倫敦", "英國"]),
    ("Europe/Paris", "Paris", "巴黎", ["paris", "france", "巴黎", "法國"]),
    ("Europe/Berlin", "Berlin", "柏林", ["berlin", "germany", "柏林", "德國"]),
    ("Europe/Madrid", "Madrid", "馬德里", ["madrid", "spain", "馬德里", "西班牙"]),
    ("Europe/Rome", "Rome", "羅馬", ["rome", "italy", "羅馬", "義大利"]),
    ("Europe/Moscow", "Moscow", "莫斯科", ["moscow", "莫斯科"]),
    ("America/New_York", "New York", "紐約", ["new york", "nyc", "new york city", "紐約", "波士頓", "boston"]),
    ("America/Chicago", "Chicago", "芝加哥", ["chicago", "芝加哥"]),
    ("America/Los_Angeles", "Los Angeles", "洛杉磯", ["los angeles", "la", "san francisco", "seattle", "洛杉磯", "舊金山", "西雅圖"]),
    ("America/Toronto", "Toronto", "多倫多", ["toronto", "多倫多"]),
    ("America/Vancouver", "Vancouver", "溫哥華", ["vancouver", "溫哥華"]),
    ("America/Sao_Paulo", "São Paulo", "聖保羅", ["sao paulo", "são paulo", "聖保羅"]),
    ("Australia/Sydney", "Sydney", "雪梨", ["sydney", "australia", "雪梨", "澳洲"]),
    ("Pacific/Auckland", "Auckland", "奧克蘭", ["auckland", "new zealand", "奧克蘭", "紐西蘭"]),
]
CITIES: dict[str, tuple[str, str, str]] = {k: (z, en, zh) for z, en, zh, keys in _CITY_LIST for k in keys}
DEFAULT_ZONE = "Asia/Taipei"
DEFAULT_PLACE = {"name_en": "Taipei", "name_zh": "台北", "lat": 25.04, "lon": 121.56, "tz": DEFAULT_ZONE}
