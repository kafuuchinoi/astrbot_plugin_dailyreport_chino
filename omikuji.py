"""Stable daily artwork and omikuji, without shared RNG state."""
from random import Random

COLORS = (
    ("朱砂红", "#bf4144"), ("晴空蓝", "#79aeda"), ("松叶绿", "#548563"),
    ("藤花紫", "#a18bc3"), ("琥珀金", "#d6a045"), ("樱花粉", "#ed9ab5"),
)
SLIPS = (
    ("云散见月", "把迟迟没发出的那条问候，寄给想念的人。", "联系老友", "反复斟酌"),
    ("花开有时", "给还没开花的那盆花浇水，也给自己一点时间。", "照料花草", "急于求成"),
    ("风送好音", "今天路过熟悉的街角，试着换一条小路回家。", "散步听歌", "一路低头"),
    ("檐下听雨", "把书翻到夹着书签的那一页，读完这一章。", "静心阅读", "一心多用"),
    ("茶香满室", "烧一壶水，趁茶还热，和身边的人聊一会儿。", "围坐闲谈", "冷落朋友"),
    ("一叶轻舟", "先做清单上最小的那件事，划掉它再看下一件。", "动手开工", "堆积待办"),
    ("星光入窗", "睡前记下一件今天值得高兴的小事。", "写日记", "熬夜刷屏"),
    ("山径初晴", "把相机带出门，拍下今天最喜欢的一束光。", "随手拍照", "匆忙赶路"),
)


def portrait(day):
    # Alternate the order of two slots each three-day cycle, never repeat at the boundary.
    cycle, slot = divmod(day.toordinal() - 1, 3)
    if slot == 2:
        return 0
    return 1 + (slot ^ Random(f"art:{cycle}").randrange(2))


def draw(day):
    rng = Random("omikuji:" + day.isoformat())
    title, line, good, bad = rng.choice(SLIPS)
    color, ink = rng.choice(COLORS)
    return dict(title=title, line=line, good=good, bad=bad, color=color, ink=ink,
                grade=rng.choice(("大吉", "中吉", "小吉", "吉", "末吉")),
                number=rng.randint(1, 9))


def as_text(slip):
    return (f"【每日御神签 · {slip['grade']}】{slip['title']}\n{slip['line']}\n"
            f"宜 {slip['good']}　忌 {slip['bad']}\n"
            f"幸运色 {slip['color']}　幸运数字 {slip['number']} · 仅供娱乐")
