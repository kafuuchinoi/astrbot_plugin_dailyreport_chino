"""Pick the holiday on the report date. No remote calendar requests."""
import datetime
from typing import NamedTuple

try:
    import cnlunar
except ImportError:
    cnlunar = None


class Holiday(NamedTuple):
    style: str
    label: str
    greeting: str
    asset: str
    x: str
    y: str
    columns: int


# Atlas order: paired Reimu/Chino rows, four occasions per pair.
SHEETS = {
    "holidays.png": [
        ("春节", "灯笼点亮了，来神社许个愿吧！", "新年好，给您留了一个红包。"),
        ("圣诞节", "礼物藏在神社里，猜猜在哪？", "姜饼刚烤好，请趁热尝尝。"),
        ("生日限定", "今天的蛋糕，分你一块！", "谢谢你记得我的生日。"),
    ],
    "tradition.png": [
        ("除夕", "年夜饭开席啦，给你留了座。", "今天，等大家到齐再开饭吧。"),
        ("元宵节", "猜中灯谜，再添一碗汤圆！", "汤圆有点烫，先吹一吹吧。"),
        ("清明", "折一枝新柳，念一位故人。", "愿春风捎去我们的思念。"),
        ("端午节", "粽子包好了，你挑一个吧。", "粽叶好香，祝您端午安康。"),
        ("七夕", "今夜的星星，隔着银河也看得见。", "一起去找天上的鹊桥吧。"),
        ("中秋节", "月饼一人一半，月亮一起看。", "月饼切好了，来窗边赏月吧。"),
        ("重阳节", "菊花开了，陪家人登高去吧。", "给长辈带一束秋菊吧。"),
        ("冬至", "长夜有热汤，坐下暖暖手吧。", "今天的热汤，多给您盛一点。"),
    ],
    "calendar.png": [
        ("元旦", "新年第一杯茶，来神社喝吧。", "新年的第一份甜点，给您。"),
        ("情人节", "巧克力多做了一盒，拿去吧！", "这盒巧克力，想送给您。"),
        ("愚人节", "今天可别被面具骗到啦！", "猜猜看，我有没有在偷笑？"),
        ("劳动节", "花种好了，今天早点收工！", "辛苦了，让花儿陪您歇一会。"),
        ("儿童节", "起风了，来比比谁的风车快！", "看，风车转起来了！"),
        ("国庆节", "万家灯火，祝祖国生日快乐！", "愿山河常美，家家团圆。"),
        ("万圣节", "不给糖，就让南瓜来敲门！", "南瓜灯亮了，糖果也准备好了。"),
        ("平安夜", "平安果给你，今晚睡个好觉。", "这颗苹果，送您一夜平安。"),
    ],
    "seasons.png": [
        ("妇女节", "花送给你，今天听自己的。", "愿您自在盛放，节日快乐。"),
        ("母亲节", "把平时没说出口的谢谢告诉她吧。", "康乃馨里，藏着一句谢谢。"),
        ("父亲节", "礼物包好了，记得陪他聊聊天。", "这份礼物，装着好多感谢。"),
        ("教师节", "那堂难忘的课，你还记得吗？", "老师，感谢您耐心讲过的每一题。"),
        ("雏祭", "人偶摆好了，来喝杯茶吧。", "小小人偶，祝大家平安长大。"),
        ("七夕祭", "把心愿挂在竹枝上吧！", "您的愿望，写在哪张短笺上呢？"),
        ("夏日祭", "带上团扇，一起去逛夜摊！", "穿好浴衣，去看花火吧。"),
        ("跨年夜", "新年的钟声，就快响啦！", "最后几秒，一起倒数吧。"),
    ],
}
FIXED = {
    (1, 1): "元旦", (2, 14): "情人节", (3, 3): "雏祭", (3, 8): "妇女节",
    (4, 1): "愚人节", (5, 1): "劳动节", (6, 1): "儿童节", (7, 7): "七夕祭",
    (8, 1): "夏日祭", (9, 10): "教师节", (10, 1): "国庆节", (10, 31): "万圣节",
    (12, 24): "平安夜", (12, 25): "圣诞节", (12, 31): "跨年夜",
}
LUNAR = {(1, 1): "春节", (1, 2): "春节", (1, 3): "春节", (1, 15): "元宵节",
         (5, 5): "端午节", (7, 7): "七夕", (8, 15): "中秋节", (9, 9): "重阳节"}


def artwork(label, shrine):
    for file, entries in SHEETS.items():
        for idx, (name, reimu, chino) in enumerate(entries):
            if name != label:
                continue
            columns = 3 if file == "holidays.png" else 4
            row = (idx // columns) * 2 + int(not shrine)
            col = idx % columns
            style = ("left", "center", "right", "left")[col]
            return Holiday(style, label, reimu if shrine else chino, file,
                           f"{100 * col / (columns - 1):.6f}%",
                           f"{100 * row / (1 if columns == 3 else 3):.6f}%", columns)
    return None


def traditional(day):
    if cnlunar is None:
        return None
    try:
        noon = datetime.datetime.combine(day, datetime.time(12))
        lunar = cnlunar.Lunar(noon, godType="8char")
        if lunar.todaySolarTerms in ("清明", "冬至"):
            return lunar.todaySolarTerms
        if lunar.isLunarLeapMonth:
            return None
        if lunar.lunarMonth == 12 and lunar.lunarDay >= 29:
            tomorrow = cnlunar.Lunar(noon + datetime.timedelta(days=1), godType="8char")
            if (tomorrow.lunarMonth, tomorrow.lunarDay) == (1, 1):
                return "除夕"
        return LUNAR.get((lunar.lunarMonth, lunar.lunarDay))
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, OverflowError):
        return None


def select(day, shrine, config):
    if not config.get("holiday_art_enabled", True):
        return None
    birthday = str(config.get("reimu_birthday" if shrine else "chino_birthday",
                              "" if shrine else "12-04") or "").strip()
    if birthday == day.strftime("%m-%d"):
        return artwork("生日限定", shrine)
    name = traditional(day)
    if not name and day.weekday() == 6:
        if day.month == 5 and 8 <= day.day <= 14:
            name = "母亲节"
        elif day.month == 6 and 15 <= day.day <= 21:
            name = "父亲节"
    return artwork(name or FIXED.get((day.month, day.day)), shrine)
