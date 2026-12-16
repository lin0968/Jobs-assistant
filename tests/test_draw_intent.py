"""Spoken drawing commands (vv/draw/intent.py): what matches, what must go through to the chat. Rules only, real word list."""
from __future__ import annotations

import time

import pytest

from vv.draw import DrawService, Library
from vv.draw.intent import Pad, parse
from vv.draw.vocab import Vocab

VOCAB = Vocab(available=Library().words())
CAT = {"open": True, "word": "cat", "id": "111", "words": ["cat"], "dirty": False, "tool": "fill", "color": "#e53935"}


def got(text, pad=None, offer=()):
    """"op" or "op word+word" with "/colour", "/tool", "/+1", "?missing", "how"."""
    c = parse(text, VOCAB, Pad.of(pad), offer)
    if c is None:
        return None
    s = c.op
    if c.words and c.op not in ("another", "random"):
        s += " " + "+".join(c.words)
    if c.missing:
        s += " ?" + c.missing
    for x in (c.color, c.tool, f"{c.delta:+d}" if c.delta else None):
        if x:
            s += "/" + x
    return s + (" how" if c.how else "")


def table(text):
    return [tuple(p.strip() for p in line.rsplit("->", 1)) for line in text.strip().splitlines() if line.strip()]


CLOSED = table("""
draw a cat -> show cat
Can you draw me a dog? -> show dog
how do you draw a fish -> show fish how
How do you draw a fish? -> show fish how
I want to draw -> open
can you please draw me a little cat -> show cat
I wanna draw a doggy -> show dog
draw draw draw a horse -> show horse
Draw a cat and a dog, please. -> show cat+dog
draw a red car -> show car/red
draw a cat that is sleeping on a chair -> show cat+chair
draw two cats -> show cat+cat
draw a cat or a dog -> show cat
Hi! I'm Emma. Can you draw a cat? -> show cat
drawer a cat -> show cat
drew a cat -> show cat
throw a cat -> show cat
draw a dinosaur -> missing ?dinosaur
draw a cat and a dinosaur -> show cat ?dinosaur
draw a gun -> blocked
draw a flibber -> unknown
draw something -> random
draw an animal -> random
let's draw -> open
open the drawing pad -> open
what can you draw -> picker
show me my drawings -> gallery
make a picture of a house -> show house
畫一隻貓 -> show cat
幫我畫貓咪 -> show cat
教我畫魚 -> show fish how
我要畫畫 -> open
可以幫我畫一隻小貓嗎 -> show cat
我想要畫恐龍 -> missing ?dinosaur
畫兔子給我看 -> show rabbit
畫一隻貓和一隻狗 -> show cat+dog
畫一台紅色的車子 -> show car/red
畫三顆星星 -> show star+star+star
画一只猫 -> show cat
可以帮我画一只小狗吗 -> show dog
話一隻貓 -> show cat
幫我化一隻貓 -> show cat
花一隻貓 -> show cat
劃一隻貓 -> show cat
畫一個人 -> missing ?person
畫一隻海馬 -> missing ?seahorse
畫馬路 -> unknown
畫一把槍 -> blocked
隨便畫 -> random
畫一隻動物 -> random
打開畫圖板 -> open
教我畫畫 -> open
你會畫什麼 -> picker
看我的畫 -> gallery
媽媽,我想要畫一隻大象 -> show elephant
""")

# With the pad closed these belong to someone else (chat, music, documents, office).
NOT_CLOSED = """
draw the curtains|draw a conclusion|draw up a contract|draw a conclusion from the book|draw money from the bank|draw the line|draw a bath
insert a drawing in the document|insert a table|print the document|play draw me a smile by Bruno|open the document|open Writer|save it|save the document
my cat is called Momo|what does a cat eat?|I drew a cat yesterday|my sister can draw a cat|do you like drawing|I like to draw cats|what is a drawing board
throw a ball|throw a party|the drawer is stuck|paint the house|red|make it blue|another one|again|undo|bigger|a dog!|yes|no|the second one|start over
畫面好漂亮|畫面是黑的|我的計畫是什麼|我要計畫旅行|播放動畫|我想看動畫|漫畫好看嗎|播放畫心|我想聽畫心|畫家是誰|畫展在哪裡|打開 Writer|插入一個表格|畫重點|在文件裡畫一張表
貓吃什麼|我家的貓叫咪咪|狗為什麼會叫|紅色的英文怎麼說|我畫了一隻貓|我會畫貓|我喜歡畫畫|弟弟會畫貓|你畫得很好|你喜歡畫畫嗎|用紅色|再一個|換一隻|上一步|小狗|好|不要|第二個|存起來
花一個蘋果的錢|我想花錢|化妝|電話|我要划船|花很多時間|今天天氣如何|列印這份文件|幫我印一份
""".replace("\n", "|").split("|")

OPEN = table("""
another one -> another
Another one! -> another
no, a different one -> another
show me another cat -> show cat
I don't like this one -> another
that's not a cat -> another
again -> again
draw it again -> again
one more time -> again
undo -> undo
go back -> undo
redo -> redo
start over -> clear
erase everything -> clear
a new page -> clear
red -> color/red
the green one -> color/green
make it blue -> color/blue
I want to paint it pink -> color/pink
can you make the cat light blue please -> color/lightblue
orange -> color/orange
an orange -> missing ?orange
bigger -> size/+1
too big -> size/-1
a thinner brush -> size/-1
the eraser -> tool/eraser
the pencil -> tool/pen
a pencil -> show pencil
fill it in -> tool/fill
save it -> save
can you save my drawing -> save
close the pad -> close
stop drawing -> close
a dog! -> show dog
what about a fish? -> show fish
a big red car -> show car/red
two cats -> show cat+cat
add a sun -> add sun
and a tree -> add tree
draw a sun too -> add sun
give him a hat -> add hat
So cute! Another one! -> another
what else can you draw -> picker
I don't know -> picker
draw something else -> random
再一個 -> another
換一隻 -> another
再畫一隻不一樣的 -> another
我不要這個 -> another
還要 -> another
不對啦換一個 -> another
再畫一隻貓 -> another
再畫一次 -> again
再看一次 -> again
上一步 -> undo
重做 -> redo
擦掉全部 -> clear
全部擦掉 -> clear
換一張紙 -> clear
用紅色 -> color/red
塗成紅色 -> color/red
我要粉紅色 -> color/pink
把貓塗成藍色 -> color/blue
橡皮擦 -> tool/eraser
我要用蠟筆 -> tool/pen
一枝鉛筆 -> show pencil
變大枝一點 -> size/+1
細一點 -> size/-1
太粗了 -> size/-1
存起來 -> save
幫我存起來 -> save
關掉 -> close
不畫了 -> close
小狗 -> show dog
一隻小狗 -> show dog
那魚呢 -> show fish
換小狗 -> show dog
不要貓,要狗 -> show dog
紅色的車 -> show car/red
再加一個太陽 -> add sun
旁邊畫一棵樹 -> add tree
再畫一隻狗 -> add dog
我的畫 -> gallery
""")

NOT_OPEN = """
what does a cat eat?|my cat is called Momo|I have a dog at home|the cat is hungry|is a whale a fish|how many legs does a spider have|why is the sky blue|what color is the sky
I like red|the sky is blue|I like cats|tell me a story about a cat|sing a song|play music|stop|what time is it|do you like it|look what I did|I love you|cats eat fish
貓吃什麼|我家的貓叫咪咪|狗為什麼會叫|紅色的英文怎麼說|貓咪好可愛|這隻貓好可愛|大象很大|貓會游泳嗎|為什麼天空是藍色的|我要吃蘋果|我的狗很大|說一個貓的故事|現在幾點
你喜歡什麼顏色|我愛你|你好可愛|貓和狗誰比較大|狗狗跑得好快|我昨天看到一隻貓|列印這份文件|播放音樂|yes|好|第一個
""".replace("\n", "|").split("|")


@pytest.mark.parametrize("text,want", CLOSED)
def test_pad_closed(text, want):
    assert got(text) == want


@pytest.mark.parametrize("text", [t for t in NOT_CLOSED if t])
def test_pad_closed_not_for_us(text):
    assert got(text) is None


@pytest.mark.parametrize("text,want", OPEN)
def test_pad_open(text, want):
    assert got(text, CAT) == want


@pytest.mark.parametrize("text,want", CLOSED)
def test_clear_requests_also_work_with_the_pad_open(text, want):
    assert got(text, {"open": True, "word": "", "words": []}) == want


@pytest.mark.parametrize("text", [t for t in NOT_OPEN if t])
def test_pad_open_ordinary_talk(text):
    assert got(text, CAT) is None


OFFER = ("dragon", "crocodile", "snake")


@pytest.mark.parametrize("text,want", table("""
yes -> show dragon
okay -> show dragon
the first one -> show dragon
the second one -> show crocodile
number three -> show snake
the last one -> show snake
a crocodile please -> show crocodile
dragon -> show dragon
no -> decline
no thank you -> decline
something else -> more
you choose -> random
both -> show dragon+crocodile+snake
好 -> show dragon
好啊 -> show dragon
第二個 -> show crocodile
我要第二個 -> show crocodile
第三隻 -> show snake
中間的 -> show crocodile
最後一個 -> show snake
鱷魚 -> show crocodile
我要龍 -> show dragon
不要 -> decline
別的 -> more
隨便 -> random
都要 -> show dragon+crocodile+snake
draw a cat -> show cat
"""))
def test_answers_to_an_offer(text, want):
    assert got(text, None, OFFER) == want
    assert got(text, {"open": True}, OFFER) == want


@pytest.mark.parametrize("text", ["what is a dragon?", "my name is Momo", "龍是什麼", "為什麼", "I have a question"])
def test_other_talk_is_no_answer(text):
    assert got(text, {"open": True}, OFFER) is None


def test_bad_input_and_pad_fields():
    for t in (None, "", "  ", "x" * 500, "。。。", "🐱"):
        assert parse(t, VOCAB) is None
    assert Pad.of("nonsense") == Pad() == Pad.of({"open": False, "word": "cat"}) == Pad.of(None)
    p = Pad.of({"open": True, "word": "cat", "words": ["cat", 5, "", "dog", "a", "b"], "id": 7})
    assert p == Pad(True, ("dog", "a", "b"), ())
    assert parse("another one", VOCAB, Pad.of({"open": True, "word": "cat", "id": "9"})).avoid == ("9",)


def test_speed_under_3_ms():
    s = DrawService()
    s.warm()
    texts = [t for t, _ in CLOSED + OPEN] + [t for t in NOT_CLOSED + NOT_OPEN if t] + ["我覺得今天天氣很好所以我們可以一起去公園玩" * 5,
                                                                                    "I think that we could go to the park and play with my friends " * 2]
    for t in texts:                                # compile everything once
        s.match(t, key="k", pad=CAT)
    slowest = 0.0
    for t in texts:
        best = min(_timed(s, t) for _ in range(3))
        slowest = max(slowest, best)
    assert slowest < 0.003, f"{slowest * 1000:.2f} ms"


def _timed(s, t):
    t0 = time.perf_counter()
    s.match(t, key="k", pad=CAT)
    return time.perf_counter() - t0
