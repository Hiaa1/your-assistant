"""Weather artwork shared by the web UI and the standalone e-paper renderer."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ICON_DIR = Path(__file__).parent / "static" / "weather"
_WEATHER_KINDS = {
    "晴": "sun",
    "多云": "sun-cloud",
    "阴": "cloud",
    "雾": "fog",
    "毛毛雨": "drizzle",
    "小雨": "light-rain",
    "中雨": "rain",
    "大雨": "heavy-rain",
    "暴雨": "downpour",
    "阵雨": "shower",
    "冻雨": "freezing",
    "冰雹": "hail",
    "小雪": "light-snow",
    "中雪": "snow",
    "大雪": "heavy-snow",
    "阵雪": "snow-shower",
    "暴风雪": "blizzard",
    "雨夹雪": "sleet",
    "雷阵雨": "storm",
    "雷雪": "thundersnow",
}

_VALID = frozenset(_WEATHER_KINDS.values()) | {"night", "night-cloud", "unknown"}


def display_condition(desc: str, cloud_cover: object = None) -> str:
    """Use sky cover for haze reports on the dashboard."""
    if "霾" not in desc and not any(word in desc.casefold() for word in ("haze", "hazy", "smog")):
        return desc
    try:
        cover = float(str(cloud_cover))
    except ValueError:
        return ""
    if not 0 <= cover <= 100:
        return ""
    if cover >= 80:
        return "阴"
    return "晴" if cover <= 10 else "多云"


def weather_icon(desc: str, fallback: str = "unknown", night: bool = False) -> str:
    kind = _WEATHER_KINDS.get(desc, fallback)
    if (night or fallback in ("night", "night-cloud")) and kind in ("sun", "sun-cloud"):
        return "night" if kind == "sun" else "night-cloud"
    return kind if kind in _VALID else "unknown"


def is_shanghai_night(sunrise: str, sunset: str) -> bool:
    try:
        start = datetime.strptime(sunrise, "%I:%M %p").time()
        end = datetime.strptime(sunset, "%I:%M %p").time()
    except ValueError:
        return False
    return not start <= datetime.now(ZoneInfo("Asia/Shanghai")).time() < end
