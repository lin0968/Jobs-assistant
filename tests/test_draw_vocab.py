"""Words of the drawing pad (vv/draw/words.json, vv/draw/vocab.py) and the report docs/DRAWING_WORDS.md.

After a change of words.json or of the drawings: python tests/test_draw_vocab.py  (rewrites the report)
"""
import gzip
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from vv.draw.vocab import WORDS_FILE, Vocab, plurals  # noqa: E402

DOC = ROOT / "docs/DRAWING_WORDS.md"
DATA = json.loads(WORDS_FILE.read_text(encoding="utf-8"))
WORDS, MISSING, ANY = DATA["words"], DATA["missing"], DATA["any"]
with gzip.open(ROOT / "vv/draw/assets/doodles.json.gz") as f:
    PACK = set(json.load(f)["categories"])
NO_DRAWING = [k for k in WORDS if k not in PACK]
V = Vocab(available=PACK)
# categories of the dataset that are not for children or cannot be named
LEFT_OUT = ("rifle, cannon, sword, knife, axe, syringe, skull, jail, wine bottle, wine glass, lighter, matches, underwear, "
            "animal migration, camouflage, squiggle, stitches, line, goatee").split(", ")


def keys(text, lang="en", v=V):
    return [h.key if h.kind == "word" else f"{h.kind}:{h.key}" for h in v.find(text, lang)]


# ---------------------------------------------------------------- data

def test_every_drawing_has_a_word():
    assert PACK <= set(WORDS) and len(WORDS) == 345 - len(LEFT_OUT)
    assert not set(LEFT_OUT) & set(WORDS)
    for k in WORDS:
        want = [k] if k in PACK else [f"missing:{k}"]
        assert keys(k) == keys(WORDS[k]["en"]) == keys(WORDS[k]["zh"], "zh") == want, k


def test_no_term_belongs_to_two_things():
    seen = {}
    parts = [(k, e) for d in (WORDS, MISSING) for k, e in d.items()] + [("any " + k, e) for k, e in ANY.items()]
    parts += [(n, {"syn_en": DATA[n]["en"], "syn_zh": DATA[n]["zh"]}) for n in ("blocked", "guard")]
    for key, e in parts:
        for t in {str(x).lower().replace("-", " ") for x in (e.get("en"), e.get("zh"), *e["syn_en"], *e["syn_zh"]) if x}:
            assert seen.setdefault(t, key) == key, f"{t}: {seen[t]} and {key}"


def test_entries_are_complete():
    groups = {g["id"] for g in DATA["groups"]}
    for k, w in WORDS.items():
        assert w["en"] and w["zh"] and w["group"] in groups, k
        assert w["mw"] or w["en"][0].isupper(), f"measure word of {k}"
    for k, m in MISSING.items():
        assert m["en"] and m["zh"] and m["topic"] in TOPICS, k
        assert m["mw"] or m["art"] in ("", "the", "a"), f"measure word of {k}"
        assert 1 <= len(m["alts"]) <= 3 and set(m["alts"]) <= PACK, k
        assert V.alts(k) == m["alts"], k
    for k in NO_DRAWING:
        assert WORDS[k]["alts"] and set(WORDS[k]["alts"]) <= PACK, f"{k} has no drawing and no alts"
    for k, a in ANY.items():
        assert len(a["of"]) >= 3 and set(a["of"]) <= PACK, k


def test_every_synonym_is_found():
    for d, kind in ((WORDS, ""), (MISSING, "missing:")):
        for k, e in d.items():
            want = k if k in PACK else f"missing:{k}"
            for t in (*e["syn_en"], *e["syn_zh"]):
                text = t.strip("^$").replace(">", "" if any(c > "\u3000" for c in t) else " ")
                assert keys(text) == [want], f"{text} -> {keys(text)}, not {want}"


def test_picker():
    picks = V.picks()
    assert 65 <= len(picks) <= 80 and len(set(picks)) == len(picks) and set(picks) <= PACK
    assert picks[:3] == ["cat", "dog", "rabbit"]
    groups = V.groups()
    assert [w for g in groups for w in g["words"]] == picks
    assert all(len(g["words"]) >= 5 and g["label"]["en"] and g["label"]["zh"] for g in groups)


# ---------------------------------------------------------------- names

@pytest.mark.parametrize("key, en, zh", [
    ("cat", "a cat", "一隻貓"), ("apple", "an apple", "一顆蘋果"), ("fish", "a fish", "一條魚"), ("car", "a car", "一台車子"), ("flower", "a flower", "一朵花"),
    ("house", "a house", "一棟房子"), ("umbrella", "an umbrella", "一把雨傘"), ("t-shirt", "a T-shirt", "一件T恤"), ("scissors", "a pair of scissors", "一把剪刀"),
    ("pants", "a pair of pants", "一條褲子"), ("eyeglasses", "a pair of glasses", "一副眼鏡"), ("rollerskates", "a pair of roller skates", "一雙溜冰鞋"),
    ("grapes", "a bunch of grapes", "一串葡萄"), ("hourglass", "an hourglass", "一個沙漏"), ("unicorn", "a unicorn", "一隻獨角獸"), ("grass", "some grass", "一片草地"),
    ("ice cream", "an ice cream", "一支冰淇淋"), ("teddy-bear", "a teddy bear", "一隻泰迪熊"), ("The Eiffel Tower", "the Eiffel Tower", "艾菲爾鐵塔"),
    ("dinosaur", "a dinosaur", "一隻恐龍"), ("elsa", "Elsa", "愛莎"), ("milk", "milk", "一杯牛奶"), ("egg", "an egg", "一顆雞蛋"), ("t-rex", "a T. rex", "一隻暴龍"),
])
def test_phrases(key, en, zh):
    assert (V.phrase(key, "en"), V.phrase(key, "zh")) == (en, zh)


def test_labels_and_unknown_keys():
    assert V.label("cat") == {"en": "cat", "zh": "貓"} and V.label("dinosaur") == {"en": "dinosaur", "zh": "恐龍"}
    assert V.alts("nonsense") == [] and V.label("nonsense")["en"] == V.phrase("nonsense", "en") == "nonsense"


# ---------------------------------------------------------------- matching

EN = """a cat and a dog = cat, dog
two kitties = cat
Draw a PUPPY! = dog
bunnies and butterflies = rabbit, butterfly
mice = mouse
leaves = leaf
some foxes = missing:fox
wolves = missing:wolf
fishes = fish
cherries = missing:cherry
people = missing:person
feet = foot
a hot dog = hot dog
hotdogs = hot dog
a sea horse = missing:seahorse
a butterfly = butterfly
a snow man = snowman
an icecream = ice cream
a t shirt = t-shirt
T-Rex = missing:t-rex
a T. rex = missing:t-rex
a bow tie = bowtie
bow and arrow = blocked:bow and arrow
a starfish = missing:starfish
a star fish = missing:starfish
the cat I saw = cat
a saw = saw
watch me draw a fish = fish
a watch = wristwatch
a bird that can fly = bird
a fly = missing:fly
an orange = missing:orange
an orange cat = cat
make it orange =
a light blue house = house
a light = light bulb
a lighter = blocked:lighter
make it lighter =
a pair = pear
a pair of shoes = shoe
a corn = missing:corn
an apple tree = tree
my mom's car = car
a cat's face = face
a robot dog = dog
a bowl of noodles = missing:noodles
a glass of water = cup
a monkey with a banana in his hand = monkey, banana
a crocodile with big teeth = crocodile
a hand and a foot = hand, foot
a cat with a hat on its head = cat, hat
a bear in the forest = bear
a fish in the sea = fish
sun, moon and stars = sun, moon, star
cats dogs = cat, dog
the Great Wall of China = The Great Wall of China
a killer whale = whale
a police car = police car
a pussy cat = cat
a shot glass = blocked:shot glass
a water gun = blocked:water gun
a letter = envelope
Elsa and Olaf = missing:elsa, missing:olaf
a son = sun
yourself = missing:myself
you =
Thank you. =
history =
an antenna =
a category =
the weather is nice ="""
ZH = """一隻貓 = cat
小貓小狗 = cat, dog
貓和狗還有兔兔 = cat, dog, rabbit
小猫和小鸟 = cat, bird
画一匹马 = horse
恐龙 = missing:dinosaur
恐龍 = missing:dinosaur
熱狗 = hot dog
蝸牛 = snail
海馬 = missing:seahorse
馬桶 = toilet
河馬 = missing:hippo
斑馬 = zebra
馬鈴薯 = potato
馬上畫 =
馬路 = missing:road
長頸鹿 = giraffe
向日葵 = flower
火車 = train
火箭 = missing:rocket
洋蔥 = onion
牛奶 = missing:milk
奶奶 = missing:grandma
狗屋 = house
貓頭鷹 = owl
小貓頭鷹 = owl
貓熊 = panda
熊貓 = panda
無尾熊 = missing:koala
太陽眼鏡 = eyeglasses
太陽 = sun
龍捲風 = tornado
龍蝦 = lobster
龍貓 = missing:totoro
牛仔褲 = pants
花生 = peanut
花椰菜 = broccoli
花豹 = missing:leopard
手機 = cell phone
手電筒 = flashlight
雲霄飛車 = roller coaster
橡皮擦 = eraser
水母 = missing:jellyfish
雞蛋 = missing:egg
蛋糕 = cake
冰淇淋車 = missing:ice cream truck
星期天 =
笨蛋 =
一個人 = missing:person
人 = missing:person
每個人 =
在上面 =
一碗麵 = missing:noodles
麵包 = bread
麵包超人 = missing:anpanman
蜘蛛人 = missing:spider-man
蜘蛛 = spider
蠟筆小新 = missing:shin-chan
蠟筆 = crayon
櫻桃小丸子 = missing:maruko
海綿寶寶 = missing:spongebob
寶寶 = missing:baby
凱蒂貓 = missing:hello kitty
哆啦A夢 = missing:doraemon
台北101 = missing:taipei 101
T恤 = t-shirt
OK繃 = bandage
爸爸的車 = car
蘋果樹 = tree
聖誕樹 = missing:christmas tree
機器人小狗 = dog
在森林裡的熊 = bear
水裡的鴨子 = duck
猴子手上拿香蕉 = monkey, banana
圓圓的太陽 = sun
戴帽子的貓 = cat
鱷魚有很大的牙齒 = crocodile
手和腳 = hand, foot
會噴火的龍 = dragon
鯨魚噴水 = whale
咖啡色的熊 = bear
橘色的貓 = cat
剪刀 = scissors
刀子 = blocked:刀子
劍龍 = missing:dinosaur
光劍 = blocked:光劍
小雞 = missing:chick
小雞雞 = blocked:小雞雞
屁屁偵探 = missing:butt detective
媽媽的帽子 = hat
一隻星星 = missing:gorilla
一顆猩猩 = star
今天天氣很好 =
我的手錶 = wristwatch
表格 = spreadsheet"""


@pytest.mark.parametrize("line", (EN + "\n" + ZH).split("\n"))
def test_find(line):
    text, want = line.split("=")
    assert ", ".join(keys(text.strip())) == want.strip()


@pytest.mark.parametrize("text, kind", [("a ball", "ball"), ("一顆球", "ball"), ("an animal", "animal"), ("動物", "animal"), ("some fruit", "fruit"), ("水果", "fruit")])
def test_a_kind_of_thing_gives_one_of_them(text, kind):
    got = {keys(text)[0] for _ in range(60)}
    assert len(got) > 1 and got <= set(ANY[kind]["of"])


def test_positions_and_order():
    s = "Can you draw a dinosaur and two Kitties?"
    assert [(h.kind, s[h.start:h.end]) for h in V.find(s, "en")] == [("missing", "dinosaur"), ("word", "Kitties")]
    s = "畫一隻小貓咪跟一顆蘋果"
    assert [s[h.start:h.end] for h in V.find(s, "zh")] == ["小貓咪", "蘋果"]
    assert V.find("", "en") == V.find("   ", "zh") == []


def test_word_without_a_drawing_is_missing():
    v = Vocab(available={"dog", "fish", "pig"})
    assert keys("a cat and a dog", v=v) == ["missing:cat", "dog"]
    assert v.alts("cat") and set(v.alts("cat")) <= {"dog", "fish", "pig"}
    assert v.alts("dinosaur") and set(v.alts("dinosaur")) <= {"dog", "fish", "pig"}
    assert keys("a ball", v=v) == [] and v.picks() == ["dog", "fish", "pig"]
    assert Vocab().picks()


def test_words_dropped_in_the_visual_review():
    want = {"finger": ["hand"], "skyscraper": ["house", "castle"], "river": ["fish", "sailboat"], "ocean": ["whale", "sailboat"], "hurricane": ["tornado", "cloud"],
            "aircraft carrier": ["cruise ship", "airplane"], "elbow": ["arm"], "keyboard": ["computer", "laptop"]}
    assert {k: V.alts(k) for k in want} == want
    for k in want:
        v = Vocab(available=PACK - {k})
        assert keys(k, v=v) == [f"missing:{k}"] and k not in v.picks()


def test_plurals():
    assert plurals("cat") == {"cats"} and plurals("teddy bear") == {"teddy bears"} and "butterflies" in plurals("butterfly")
    assert "mice" in plurals("mouse") and "foxes" in plurals("fox") and "snowmen" in plurals("snowman") and plurals("toy") == {"toys"}


def test_fast():
    en = "can you please draw me a little brown dog with a red hat and a big house next to a tree and a bird in the sky"
    zh = "請幫我畫一隻咖啡色的小狗戴著紅色的帽子旁邊有一棟大房子還有一棵蘋果樹和一隻在天空飛的小鳥"
    best = min(_timed(lambda: (V.find(en, "en"), V.find(zh, "zh"))) for _ in range(20))
    assert best < 0.002


def _timed(fn):
    t = time.perf_counter()
    fn()
    return time.perf_counter() - t


# ---------------------------------------------------------------- the report

TOPICS = {"animals": "Animals", "people": "People", "fantasy": "Fairy tales, robots, space", "characters": "Famous characters", "food": "Food and drink",
          "vehicles": "Things that go", "nature": "Nature", "places": "Places", "home": "At home", "clothes": "Clothes", "toys": "Toys, games, sports",
          "music": "Music", "tools": "School and tools", "body": "Body", "shapes": "Shapes and signs", "days": "Holidays and parties"}
TOP = ["dinosaur", "unicorn", "princess", "robot", "rocket", "heart", "balloon", "ghost", "monster", "baby", "girl", "boy", "mom", "dad", "person", "chicken",
       "egg", "fox", "koala", "excavator", "garbage truck", "christmas tree", "santa", "elsa", "pikachu", "hello kitty", "peppa pig", "spider-man", "doraemon", "totoro"]
SAME = [("boat", "船"), ("ship", "輪船"), ("turtle", "烏龜"), ("fire", "火"), ("scooter", "機車"), ("jet", "噴射機"), ("UFO", "幽浮"),
        ("pony", "小馬"), ("lamb", "小羊"), ("rat", "老鼠"), ("chimpanzee", "黑猩猩"), ("polar bear", "北極熊"), ("orca", "虎鯨"), ("alligator", "鱷魚"), ("toad", "蟾蜍"),
        ("goldfish", "金魚"), ("pigeon", "鴿子"), ("crow", "烏鴉"), ("moth", "飛蛾"), ("wasp", "虎頭蜂"), ("sunflower", "向日葵"), ("cherry blossom", "櫻花"),
        ("snow", "下雪"), ("lake", "湖"), ("thunder", "打雷"), ("hill", "山坡"), ("toast", "吐司"), ("meat", "肉"), ("biscuit", "餅乾"), ("shirt", "上衣"), ("jeans", "牛仔褲"),
        ("sandals", "涼鞋"), ("football", "足球"), ("stuffed animal", "布偶"), ("glass", "玻璃杯"), ("desk", "書桌"),
        ("head", "人臉"), ("palace", "皇宮"), ("phone", "手機")]


def render() -> str:
    def both(ks):
        return ", ".join(V.label(k)["en"] for k in ks), "、".join(V.label(k)["zh"] for k in ks)

    def table(ks):
        rows = [f"| {V.label(k)['en']} | {V.label(k)['zh']} | {both(V.alts(k))[0]} | {both(V.alts(k))[1]} |" for k in ks]
        return ["| Child says | 中文 | We offer | 我們建議 |", "|---|---|---|---|", *rows, ""]
    out = ["# Drawing pad: words and what the child gets", "",
           "<!-- written by tests/test_draw_vocab.py from vv/draw/words.json; do not edit by hand -->", "",
           f"The doodles come from Google's Quick, Draw! dataset. It has 345 categories; {len(PACK)} of them are in the app. Many things children like are not in the dataset. "
           "Then the pad says so and offers the closest things as big cards:", "",
           "> \"Draw a dinosaur.\" - \"I can't draw a dinosaur yet. Shall I draw a dragon or a crocodile?\"  ",
           "> 「畫一隻恐龍。」-「我還不會畫恐龍耶。要不要畫龍，還是鱷魚？」", "",
           f"In short: {len(PACK)} things can be drawn (with {sum(len(w['syn_en']) + len(w['syn_zh']) for w in WORDS.values())} other names for them, English and Chinese), "
           f"{len(MISSING)} more words are known but have no drawing, and {sum(map(len, DATA['blocked'].values()))} words are never drawn. "
           "An image model can fill the gaps later.", "",
           f"## 1. The {len(TOP)} missing words we expect most often", "", *table(TOP),
           "Famous characters are protected: the pad never draws or promises them, it only offers an ordinary thing that fits.", "",
           "## 2. In the dataset, but not used", "",
           "These drawings were unusable or unsuitable in the visual review, so the words are answered like missing words:", "", *table(NO_DRAWING),
           f"Left out from the start, not for children or not a thing one can ask for: {', '.join(LEFT_OUT)}. "
           "(A line or a squiggle is answered with a zigzag.)", "",
           "## 3. Other names for something we can draw", "",
           "These get a drawing at once, because the picture shows what the child means. (Baby words, plurals and breeds such as puppy, kitty, 狗狗, 兔兔 are not listed.)", "",
           "| Child says | 中文 | We draw | 我們畫 |", "|---|---|---|---|"]
    for en, zh in SAME:
        (k,), (k2,) = keys(en), keys(zh, "zh")
        assert k == k2, f"{en} {k}, {zh} {k2}"
        out.append(f"| {en} | {zh} | {V.label(k)['en']} | {V.label(k)['zh']} |")
    out += ["", "A kind of thing gives one example of it, a different one each time:", "", "| Child says | 中文 | We draw one of |", "|---|---|---|"]
    out += [f"| {a['syn_en'][0]} | {a['syn_zh'][0]} | {both(a['of'])[0]} |" for a in ANY.values()]
    out += ["", "## 4. Never drawn", "",
            "Weapons, alcohol, cigarettes, drugs, underwear and nudity, blood and death, and swear words, in both languages. The pad does not repeat the word. "
            "It says \"Let's draw something else!\" and offers other things. A water gun and a toy gun count as weapons.", "",
            "## 5. All words without a drawing", ""]
    for t, title in TOPICS.items():
        ks = [k for k, m in MISSING.items() if m["topic"] == t]
        out += [f"### {title} ({len(ks)})", "", *table(ks)]
    return "\n".join(out).rstrip() + "\n"


def test_the_report_is_up_to_date():
    assert DOC.read_text(encoding="utf-8") == render(), "run: python tests/test_draw_vocab.py"


if __name__ == "__main__":
    DOC.write_text(render(), encoding="utf-8")
    print(f"{DOC}: {len(WORDS)} words, {len(PACK)} with drawings, {len(MISSING)} missing")
