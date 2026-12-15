"""Mandarin rules (written in Traditional, matched on folded Simplified text)."""
from __future__ import annotations

import re

from .rules import Ask, checked, scan_actions, snap_spacing, where
from .rules_en import _align, _bare, _cellact, _color, _const, _flag, _font, _font_other, _hl_color, _limit, _set, _size, _target, _verb, final_text, unq, value
from .rules_heard import HEARD
from .schema import col_num
from .values import CELL, COLOR_ZH, FONT, FONT_OTHER, NZ, Z, cellref, col_letter, num, range_of

POLITE = Z(r"(?:(?:請問?|麻煩|幫我|幫忙|你|您|可以|可不可以|能不能|能|我想要|我想|我要|給我|替我|那就|那|現在|然後|接著|再來|接下來|好的?|嗯|欸|嘿|順便|直接)(?=[^\s]|\s)[\s,]*)+(?!$)")
TAIL = Z(r"[\s,]*(?:(?:好嗎|可以嗎|行嗎|好不好|可不可以|謝謝你?|一下|吧|喔|哦|啦|囉|嗎|了|呢|啊|，)[\s,.。!?]*)+$|[\s,.。!?;:]+$")
_ONE = r"(?:這|那|目前|現在)?(?:一)?"

_T = [
    (r'(?:文字|單字|字|詞)?\s*"([^"]+)"(?:\s*(?:這(?:幾|兩|三|四|\d)?個?(?:字|詞)|這個單字))?', "text", "named"),
    (r"(?![把將這那在的])([a-z0-9][a-z0-9 '-]*|[\u4e00-\u9fff]{1,8}?)\s*(?:這|那)(?:幾|兩|三|四|五|\d)?個?(?:字|詞|單字|名字)", "text", "named"),
    (r"(?:我)?(?:選取|選中|選擇|選起來|反白|選到|選)(?:起來)?(?:的)?(?:部分|文字|內容|地方|範圍|字|儲存格|段落|格子)|選取範圍|選取區", "selection", "named"),
    (r"(?:剛剛|剛才|剛)(?:才)?(?:插入|寫|打|加|輸入|新增)(?:進去|上去)?(?:的)?(?:那段|那句)?(?:字|文字|內容|東西|部分)?|最後(?:插入|寫|加)的(?:文字|內容|字)?", "last", "named"),
    (r"(?:所有的?|全部的?|整篇的?|整個|整份|全文的?|全篇的?)(?:文件|文章|內容|文字|字|檔案|段落|東西)?(?:的?(?:文字|內容|字))?|全文|全部|全都|通通|每個字", "all", "named"),
    (r"(?:文件|文章|這頁|投影片|這張投影片|這一頁)?的?(?:大|主)?標題(?:文字|的字)?(?![一二三四123])", "title", "named"),
    (r"(?:最後|最末|最下面)(?:面)?的?(?:那)?一?(?:段|個段落|行)(?:話|文字)?", "last_paragraph", "named"),
    (r"(?:第一|最前面的?一?|開頭那?|最上面的?一?)(?:個)?(?:段落?|行)(?:話|文字)?", "first_paragraph", "named"),
    (r"(?:這|那|目前|現在|整)(?:的|這)?一?(?:個)?(?:段落|段|行)(?:話|文字|字)?|(?:目前)?段落", "paragraph", "named"),
    (r"(?:這|那|目前|最後|整)(?:的|這)?一?(?:個)?(?:句子|句)(?:話)?|句子", "sentence", "named"),
    (r"(?:這|那|目前|最後)(?:的|這)?一?(?:個)?(?:詞|單字|單詞|字詞)|(?:這|那|最後)一?個字(?![體型級號])", "word", "named"),
    (r"(?:投影片的?)?(?:內文|正文|內容(?:文字)?|本文|內容框|主體)", "body", "named"),
    (r"(?:這|那|目前)(?:的|這)?一?(?:個|些|幾個)?(?:儲存格|單元格|格子|格|文字方塊|方塊|框)", "auto", "pron"),
    (r"(?:它|他|牠|她)(?:們)?|(?:這|那)(?:些|個|裡|邊|幾個)?(?:的)?(?:文字|字體|字型|字|內容)|(?:這|那)(?:個|些|裡|邊|樣)?", "auto", "pron"),
    (r"(?:文字|字體|字型|字元|字)(?!級|號)", "auto", "gen"),
]
_T = [(rf"(?:{p})(?!(?<=字)[體型級號])", t, k) for p, t, k in _T]      # 「標題的字體」: 標題, not 標題的字
_TRX = [(Z(p), t, k) for p, t, k in _T]
_BADFIND = Z(r".*(?:音量|聲音|語言|語音|速度|名字|計時|鬧鐘|音樂|歌|燈|溫度|螢幕|畫面|相機|鏡頭|密碼|主題|設定|心情|提醒|單位|中文|英文|日文).*")


def target_of(o, f, app):
    f2 = f.rstrip()
    if app == "calc":
        r = range_of(f2)
        if r:
            return {"range": r}
        if re.fullmatch(Z(r"(?:這|那)?(?:個|一|些)*(?:格子?|儲存格|單元格|範圍|裡)?|選取的?(?:範圍|儲存格|格子|單元格)?(?:內容)?|目前的?(?:儲存格|格子)").pattern, f2):
            return {}
        return None
    for rx, t, k in _TRX:
        m = rx.fullmatch(f2)
        if m and (t != "body" or app == "impress"):
            d = {"target": t}
            if t == "text":
                d["find"] = o[m.start(1):m.end(1)].strip()
            return where(d, app)
    return None


def _neg(s, m):
    if s.hl and not s.done():
        s.fmt["highlight"] = "none"      # 「把螢光筆拿掉」
        s.neg = s.strong = True
        return True
    return s.negate()


def _dir(v):
    def f(s, m):
        s.verb, s.dir = True, v
    return f


def _style(s, m):
    n = num(m[1] or m[2] or "1")
    if s.app != "writer" or n not in (1, 2, 3) or (s.target is None and not s.verb and m.end() < len(m.string.rstrip())):
        return False
    s.para["style"] = "normal" if s.neg else f"heading{n}"


def _as_title(s, m):
    if s.app != "writer" or not s.to:
        return False
    s.para["style"] = "heading2" if m[0].startswith(("副", "小", "子", "次")) else "title"


def _spacing(s, m):
    v = {"单": 1, "双": 2}.get(m[1]) or num(m[1])
    v = snap_spacing(v) if v else None
    if v is None or s.app != "writer":
        raise Ask("limit")
    s.para["spacing"] = v


def _mul(m):
    v = num(m[1])
    return 2 if v == 1 else v


def _to(s, m):
    s.to = s.verb = True
    s.neg = False


_LIT = r"(?:一點點?|一些些?|點|些|一號|一級|一下|一咪咪)"
_U = r"(?:號字?|級字?|點|pt|磅|px)"
TOKENS = [(Z(p), fn) for p, fn in [
    (r"取消掉?|不要再?|去掉|拿掉|移除|去除|刪掉|刪除|關掉|關閉|不用|清掉|清除|別|解除", _neg),
    (rf"(?:行距|行高|行間距)(?:改成|改為|設成|設為|設定為|設定成|調成|調整為|調到|變成|變|是|為|用|改)?\s*({NZ}|單|雙)倍?(?:行高)?", _spacing), (rf"({NZ}|單|雙)倍?(?:的)?(?:行距|行高)", _spacing),
    (rf"(?:放大|變大|加大|擴大|增大|調大|大)(?:到|成|為|了)?(?:原來的|原本的|現在的)?\s*({NZ})\s*倍(?:大)?", _size("mul", _mul)),
    (rf"(?:縮小|變小|減小|調小|小)(?:到|成|為|了)?\s*({NZ})\s*倍", _size("mul", lambda m: round(1 / (2 if num(m[1]) == 1 else num(m[1]) or 99), 3))),
    (r"(?:縮小|變小|減小|調小|小|減少|縮)(?:到|成|為|了)?(?:原來的|原本的|現在的)?(?:一半|50%|二分之一)|(?:原來的|原本的|現在的)?一半(?:的)?(?:大小|大)?|減半|對半", _size("mul", lambda m: 0.5)),
    (r"(?:放大|變大|加大)(?:一)?倍|加倍|翻倍|雙倍大?", _size("mul", lambda m: 2)), (rf"(?:原來的|原本的|現在的)?({NZ})\s*倍(?:的)?(?:大小?)?", _size("mul", lambda m: num(m[1]))),
    (r"(?:放大|變大|加大|大)\s*(\d+)\s*%", _size("mul", lambda m: 1 + num(m[1]) / 100)), (r"(?:縮小|變小|小)\s*(\d+)\s*%", _size("mul", lambda m: 1 - num(m[1]) / 100)),
    (rf"(?:放大|變大|加大|調大|增加|大)\s*(?!一[點級號])({NZ})\s*{_U}", _size("add", lambda m: num(m[1]))), (rf"(?:縮小|變小|減小|調小|減少|小)\s*(?!一[點級號])({NZ})\s*{_U}", _size("add", lambda m: -num(m[1]))),
    (r"(?:放大|變大|加大|調大|大)(?:很多|許多|非常多|多一點|得多|超多)|(?:超|非常|特別|超級|很)大|大大的?|大很多", _size("add", lambda m: 8)),
    (r"(?:縮小|變小|減小|調小|小)(?:很多|許多|非常多|多一點|得多|超多)|(?:超|非常|特別|超級|很)小", _size("add", lambda m: -8)),
    (rf"(?:放大|縮小|變大|變小|調大|調小|加大|增加)?(?:到|成|為)\s*({NZ})\s*{_U}?", _size("abs", lambda m: num(m[1]))),
    (rf"(?:放大|加大|變大|調大|增大|擴大|弄大)(?:{_LIT})?|大{_LIT}|(?:更|再)大(?:{_LIT})?", _size("add", lambda m: 2)),
    (rf"(?:縮小|減小|變小|調小|弄小)(?:{_LIT})?|小{_LIT}|(?:更|再)小(?:{_LIT})?", _size("add", lambda m: -2)),
    (rf"(?:(?:字體|字型|文字|字)?的?(?:大小|字級|字號|尺寸)|字體|字型|字)(?:改成|改為|設成|設為|設定為|設定成|調成|調整成|調整為|調到|變成|換成|是|為|到|用|改|設|變)?\s*({NZ})\s*{_U}?", _size("abs", lambda m: num(m[1]))),
    (rf"({NZ})\s*(?:{_U})(?:的?字(?:體)?)?(?:大小)?", _size("abs", lambda m: num(m[1]))),
    (r"加粗體?|粗體字?|變粗|粗一點|用粗|粗黑體|粗(?:的)?(?=$|[\s,、的並且和跟加])|bold", _flag("bold")), (r"斜體字?|變斜|傾斜|斜(?:的)?(?=$|[\s,、])|italics?", _flag("italic")),
    (r"刪除線|(?:畫|劃)掉|中線|strikethrough", _flag("strike")), (r"(?:加|畫|劃)?(?:上|個|一條)*(?:底線|下劃線|下畫線)|underline", _flag("underline")),
    (rf"({FONT})(?:字[體型])?", _font), (FONT_OTHER + r"(?:字[體型])?", _font_other),
    (r"太小", _size("add", lambda m: 2)), (r"太大", _size("add", lambda m: -2)),
    (rf"({COLOR_ZH})的?(?:底色|背景色?|螢光筆?|網底|醒目提示|標記|底|highlight)", _hl_color),
    (rf"(?:塗|填滿?|標|highlight|反白)(?:上|成|滿|為|記成|記為|記)+(?:顏色)?\s*({COLOR_ZH})", _hl_color),
    (r"底色|背景(?:顏色|色)?|螢光筆?|網底|醒目提示|標記(?:起來)?|突顯|highlight|填滿(?:顏色|色彩)?|填色", _set("hl")),
    (rf"({COLOR_ZH})(?:字體?)?", _color),
    (r"(?:水平)?(?:置中|居中|對中)(?:對齊)?|(?:放|移|擺)?(?:在|到)?(?:正)?中間(?:對齊)?|中央對齊|對齊中間|居中|中間", _align("center")),
    (r"(?:左右|兩端|分散|兩邊|左右兩端)(?:對齊)", _align("justify")),
    (r"(?:靠|向|置|往|放|對齊|移到|放到)左(?:邊)?(?:對齊|靠)?|左(?:邊)?(?:對齊|靠)", _align("left")), (r"(?:靠|向|置|往|放|對齊|移到|放到)右(?:邊)?(?:對齊|靠)?|右(?:邊)?(?:對齊|靠)", _align("right")),
    (r"(?:標題|heading)\s*([一二三123])(?:的?(?:樣式|格式))?|(?:第)?([一二三123])\s*[級階層](?:的)?(?:標題|heading)", _style),
    (r"(?:副|小|子|次)標題|(?:大|主)?標題(?:樣式|格式)?", _as_title),
    (r"(?:一般|普通|正常|預設)的?(?:文字|內文|段落|樣式|字)?|(?:內文|正文|本文)(?:樣式|格式)?", lambda s, m: _const("para", "style", "normal")(s, m) if s.app == "writer" else False),
    (r"(?:項目)?(?:符號|圓點)(?:清單|列表)?|(?:項目|專案)(?:清單|列表|符號)|(?:無序)(?:清單|列表)|條列式?|點列式?|bullet(?:s| list| points?)?", _const("para", "list", "bullet")),
    (r"(?:數字|編號|有序|號碼)的?(?:清單|列表|項目)|(?:自動)?編號", _const("para", "list", "number")), (r"清單|列表", lambda s, m: s.para.update(list="none") if s.neg and s.app != "calc" else False),
    (r"(?:改|變|恢復|還原|換)回(?:成|到)?", _to), (r"(?:改|變|換|設定?|調整?|弄|做|標|轉|調整|修改|變更|更改|格式化)(?:成|為|到|作)(?:是)?", _to), (r"(?:設|當|用)(?:作|成|為|做)|使用", _to),
    (r"加入|改|變|換|設定|設|調整|調|弄|塗|用|加上|加|套用|套|讓|使|做|修改|變更|更改|轉|放|顯示|應用|畫|移", _verb), (r"成|為", _set("to")),
    (r"(?:字體|字型|文字|字)?的?(?:顏色|色彩|字色)", lambda s, m: _set("colored")(s, m)), (r"(?:字體|字型|文字|字)?的?(?:大小|字級|字號|尺寸)", _set("sized")),
    *[(p, _target(t, k)) for p, t, k in _T],
    (r"把|將|的|地|也|都|再|更|並且|並|而且|和|跟|與|以及|及|還有|同時|且|又|樣式|格式|效果|一下|起來|上|是|要|全都|然後|對齊|個|到|在|一點|請|幫我|文字|字", lambda s, m: None),
    (NZ, _bare),
]]
_UNK = Z(r"(?:(?:把|將)|(?=.{1,8}?(?:改成|改為|設成|設為|標成)))\s*(.{1,20}?)\s*((?:改成|變成|設成|設為|改為|變為|變|加|標成|弄|換成|用|調成|調|改|放|置中|斜體|粗體|縮|的(?:字|顏色|大小)).*)")


def attrs(o, f, app, loose=False):
    r = scan_actions(o, f, app, TOKENS, loose)
    if r or app != "writer":
        return r
    if (m := _UNK.fullmatch(f)) and not _BADFIND.match(m[1]) and not HEARD.fullmatch(m[1]):
        r = scan_actions(o[m.start(2):], "它" + m[2], app, TOKENS) if False else scan_actions(o[m.start(2):], m[2], app, TOKENS)
        if r and all(a["op"] in ("format", "para") and a["target"] == "auto" for a in r):
            return [{**a, "target": "text", "find": unq(o[m.start(1):m.end(1)])} for a in r]
    return None


# --- other commands --------------------------------------------------------------------------------------------------
_CNT = rf"(?:\s*(?:最近|最後|前|上|剛剛|剛才)?(?:的)?\s*({NZ})?\s*(?:個)?(?:次|步驟|步|下|動作|遍|操作|修改|變更))?"
UNDO = Z(rf"(?:復原|撤銷|撤回|還原|回復|undo|退回|倒回)(?:剛剛|剛才)?(?:的)?(?:上)?{_CNT}(?:到)?(?:上一步|上一個(?:動作|步驟))?|(?:取消|回到?|退回?)?(?:上|前|剛剛那?|剛才那?)(?:面)?(?:的)?({NZ})(?:個)?(?:步驟|步|動作)|取消(?:剛剛|剛才)(?:的)?(?:動作|修改|變更|操作|步驟)?|(?:改|變)回(?:來|去)|(?:回|退)({NZ})步")
REDO = Z(rf"(?:重做|取消復原|redo|重新執行|恢復){_CNT}(?:上一步)?")
SAVE = Z(r"(?:(?:把|將)?(?:這個|這份|目前的?)?(?:文件|檔案|文檔|它|試算表|簡報)?)?(?:儲存|存檔|保存|存起來|存一下|儲存起來|存下來)(?:這個|這份|目前的?)?(?:文件|檔案|文檔|檔|變更|修改|試算表|簡報)?|save")
CLOSE = Z(r"(?:把|將)?(?:這個|這份|目前的?)?(?:文件|檔案|文檔|編輯器|試算表|簡報|writer|calc|impress)(?:關閉|關掉|關起來|關了|關上|關)|(?:關閉|關掉|關上|結束|關|離開)(?:這個|這份|目前的?)?(?:文件|檔案|文檔|編輯器?|試算表|簡報|writer|calc|impress)|關閉")
NEWP = Z(rf"(?:請)?(?:插入|新增|加|加入|開始|另起|另開|開|起|到|跳到|空|換|再)?(?:一個|個)?\s*(?:(?:新的?|空白|下)\s*)?({NZ})?\s*(?:個)?\s*(?:新的?|空白的?|空的?)?(?:段落|段|行)(?:新?段落)?|換行|分段|換段|斷行|下一行|按(?:一下)?(?:enter|換行鍵|輸入鍵)")
PAGEB = Z(r"(?:插入|新增|加|加入|加上)?(?:一個|個|一)?(?:分頁符號?|分頁|換頁符號?|換頁|強制分頁|換新的?一?頁|新的一頁|新頁|新頁面|空白頁)|(?:開始|另起|到|換到?|跳到|新增)(?:新的?一頁|下一頁|新頁|一頁)")
DATE = Z(r"(?:插入|加上|加入|加|寫上|寫下|寫|打上|輸入|填入|填上|填|放上|放入|新增)(?:一個|上)?(?:今天|現在|目前|當天|今日|當前)?(?:的)?(日期(?:和|跟|與|及|加)時間|時間(?:和|跟|與|及)日期|日期|時間|幾月幾號|年月日)")
_TB = rf"({NZ})\s*(?:(列|行|欄|橫列|直欄|直行))?\s*(?:乘以?|x|\*|×|by|,|、|和|跟)?\s*({NZ})\s*(?:(列|行|欄|橫列|直欄|直行))?"
TABLE = Z(rf"(?:插入|新增|加入|加上|加|做|建立|畫|製作|產生|給我|放|弄)(?:一個|個|一張)?\s*(?:{_TB})?\s*(?:的)?\s*(?:空白)?(?:表格|表)(?:[,\s]*(?:大小)?(?:是|有|為)?\s*{_TB})?")
CLEARF = Z(r"(?:(?:把|將)?(.+?)(?:的)?)?(?:清除|去除|移除|取消|清掉|去掉|拿掉|刪除|清空)(?:(.+?)的)?(?:所有的?|全部的?)?(?:文字)?(?:格式|樣式)(?:設定)?(?:都)?(?:清除|去掉)?|(?:把|將)?(.+?)?(?:的)?(?:所有|全部)?格式(?:都|全部)?(?:清除|去除|去掉|拿掉|清掉|移除)(?:掉)?")
_DL = r"(?:刪除掉?|刪掉|刪去|刪了|移除|去掉|拿掉|砍掉|清除掉?|擦掉|刪|清空|清掉)"
DEL = Z(rf"(?:把|將)\s*(.+?)(?:都|全部|全都|通通)?{_DL}|{_DL}\s*(.*)|(.+?)(?:都|全部|全都|通通)?{_DL}")
_SL = r"(?:選取|選擇|選中|選起來|反白|圈選|框選|選)"
SEL = Z(rf"(?:把|將)\s*(.+?)(?:都|全部)?{_SL}(?:起來)?|{_SL}\s*(.+)|全選")
FIND = Z(r'(?:找到?|尋找|搜尋|查找|跳到|找出|搜索)(?:一下)?\s*(?:"(.+?)"(?:(?:這|那).*)?|(?:文件(?:裡|裏|中)(?:面)?的?)(.+)|(.+?)(?:這|那)(?:兩|三|四|\d)?個?(?:字|詞|單字)|(?:文字|單字|字|詞)\s*(.+))')
_RP = r"(?:替換成|取代成|取代為|替換為|換成|改成|改為|換為|代換成|改寫成|變成|取代)"
REPL = Z(rf"(?:把|將)\s*(?:文件(?:裡|裏|中)(?:面)?的?)?(所有的?|全部的?|每個|每一個|(?:全文|整篇文章|整份文件|整篇)(?:裡|中)?(?:面)?(?:所有)?的)?(?:文字|字|單字)?\s*(.+?)(?:這(?:兩|三|四|\d)?個(?:字|詞))?\s*(全部都?|都|全都|通通)?\s*{_RP}\s*(.+)")
REPL2 = Z(r"(?:用|以)\s*(.+?)\s*(?:來)?(全部)?(?:取代|替換|代替|換掉)(?:掉)?\s*(所有的?|全部的?)?\s*(.+)")
REPL3 = Z(rf"(?:替換|取代|更換|換掉)\s*(所有的?|全部的?)?(?:文字)?\s*(.+?)\s*(?:為|成|{_RP})\s*(.+)")
REPL4 = Z(r"(所有的?|全部的?)?\s*(.+?)(?:這(?:兩|三|四|\d)?個(?:字|詞))?\s*(全部都?|都|全都|通通)?\s*(?:替換成|取代成|取代為|替換為|換成|改成|改為)\s*(.+)")
READ = Z(r"(?:念出來?|唸出來?|讀出來?|朗讀|念|唸|讀|讀取)(?:一下|給我聽)?\s*(.*?)(?:給我聽|出來|一下|一遍|聽)*|(?:把|將)\s*(.+?)(?:念|唸|讀|朗讀)(?:出來|一遍|一下|給我聽)*|(?:這份)?(?:文件|文章)(?:裡面|裡|內容)?(?:寫|有)(?:了|著)?(?:什麼|哪些內容|些什麼)")
_WH = r"(?:這個?|這裡的?|這段(?:文字)?的?|這些字的?|目前的?|現在的?|選取的?(?:文字|字)?的?|標題的?)?(?:文字|字體|字型|字)?的?"
INFO = [(Z(_WH + r"(?:大小|字級|字號|尺寸|字體大小)?(?:是|有)?(?:多大|多少(?:號|級)?|幾號字?|幾級|什麼大小)|(?:這個?|這段)?(?:文字|字體|字型|字)(?:的)?(?:大小)?是?幾點|" + _WH + r"(?:大小|字級|字號)"), "size"),
        (Z(_WH + r"(?:顏色)?(?:是)?什麼(?:顏色|色)|" + _WH + r"顏色(?:是什麼|是哪種?|是哪個)?"), "color"),
        (Z(r"(?:這個?|這裡|這段(?:文字)?|目前|現在|選取的文字)?(?:的)?(?:是|用(?:的)?(?:是)?)?(?:什麼|哪個|哪種|哪一種)(?:字型|字體)|(?:這|目前|現在|這段|這裡)?(?:的)?(?:字型|字體)(?:名稱)?是(?:什麼|哪個|哪種|哪一種)"), "font"),
        (Z(r"(?:這篇|這份|這個|目前|現在|全文|總共|一共|文件|文章|我|裡面|已經|這|寫了|有)*(?:的)?(?:字數)(?:是|有)?(?:多少|幾個?|統計)?|(?:這篇|這份|這個|目前|現在|全文|總共|一共|文件|文章|我|裡面|已經|裡|這)*(?:有|寫了|打了)(?:多少|幾)(?:個)?(?:字|單字)|(?:計算|統計|算)(?:一下)?(?:文件的?)?字數"), "words")]
INFO_CELL = Z(r"(?:我)?(?:現在|目前)?(?:在|是|選的是|選取的是)(?:哪一?個?|什麼)(?:儲存格|格子?|單元格)|(?:這|現在|目前)(?:個)?(?:是|在)哪一?(?:個)?(?:儲存格|格子?|單元格)")


def _n(m, *g, default=1):
    v = next((m[i] for i in g if m[i]), None)
    return num(v) if v else default


def command(o, f, app):
    f2 = TAIL.sub("", f)
    o, f = o[:len(f2)], f2
    if not f:
        return None
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731
    if m := fm(UNDO):
        return checked([{"op": "undo", "count": _n(m, 1, 2, 3)}], app) or _limit()
    if m := fm(REDO):
        return checked([{"op": "redo", "count": _n(m, 1)}], app) or _limit()
    if fm(SAVE):
        return [{"op": "save"}]
    if fm(CLOSE):
        return [{"op": "close"}]
    r = calc(o, f) if app == "calc" else impress(o, f) if app == "impress" else None
    if r:
        return r
    if m := fm(CLEARF):
        x = (m[1] or m[2] or m[3] or "").strip()
        t = target_of(o[f.index(x):], x, app) if x else {}
        if t is not None:
            return checked([{"op": "clear_format", **t}], app)
    if app == "writer":
        if m := fm(NEWP):
            n = _n(m, 1)
            return checked([{"op": "new_paragraph", "count": n}], app) or _limit() if not re.match(Z(r"再?一?(?:段|行)$|段落$|段$|行$|一段$|一行$|\d").pattern, f) else None
        if fm(PAGEB):
            return [{"op": "page_break"}]
        if m := fm(TABLE):
            g = m.groups()[:4] if m[1] else m.groups()[4:]
            if not g[0]:
                raise Ask("table")
            a, b, ua, ub = num(g[0]), num(g[2]), g[1] or "", g[3] or ""
            if "栏" in ua or (ub and ub[-1] == "行" and "列" in ua and False) or ("列" in ua and "行" in ub and False):
                a, b = b, a
            elif "列" in ua and "行" in ub:      # 3列4行: the Taiwanese reading is rows first
                pass
            return checked([{"op": "insert_table", "rows": a, "cols": b}], app) or _limit()
    if app != "impress" and (m := fm(DATE)):
        return [{"op": "insert_date", "kind": "datetime" if "日期" in m[1] and "时间" in m[1] else "time" if m[1] == "时间" else "date", "lang": "zh"}]
    for rx, what in INFO:
        if fm(rx) and (what != "words" or app == "writer"):
            return [{"op": "info", "what": what}]
    r = attrs(o, f, app)
    if r:
        return r
    if app == "writer":
        if m := fm(DEL):
            g = next((i for i in (1, 2, 3) if m[i]), None)
            if g is None:
                return [{"op": "delete", "target": "auto"}] if f.startswith("删") else None
            x = m[g].strip()
            t = {"target": "all"} if re.fullmatch(Z(r"(?:文件|全文|文章)(?:的)?(?:內容|文字)|內容").pattern, x) or (re.match(Z(r"清空|清除").pattern, f) and x in ("文件", "整份文件", "全部", "整个文件", "整篇文章")) else \
                None if re.fullmatch(Z(r"(?:(?:這|那)(?:個|份)|所有的?|全部的?|整份|整個)?(?:文件|檔案)").pattern, x) else target_of(o[m.start(g):], x, app)
            return checked([{"op": "delete", **t}], app) if t else None
        if m := fm(SEL):
            g = 1 if m[1] else 2 if m[2] else 0
            t = target_of(o[m.start(g):], m[g], app) if g else {"target": "all"}
            return checked([{"op": "select", **t}], app) if t else None
        if m := fm(FIND):
            g = next(i for i in (1, 2, 3, 4) if m[i])
            return checked([{"op": "select", "target": "text", "find": unq(o[m.start(g):m.end(g)])}], app)
    if app != "impress":
        for rx, (a, b, al) in ((REPL, (2, 4, (1, 3))), (REPL2, (4, 1, (2, 3))), (REPL3, (2, 3, (1,))), (REPL4, (2, 4, (1, 3)))):
            m = fm(rx)
            if not m:
                continue
            x = m[a].strip()
            if HEARD.fullmatch(x) or _BADFIND.match(x) or _BADFIND.match(m[b]) and rx is not REPL3 or (x[0] != '"' and target_of(o, x, app)) or re.search(Z(r"標題|顏色|大小|字體|字型|欄|列").pattern, x) or len(x) > 30:
                return None
            if rx is REPL4 and (len(x) > 10 or re.match(Z(r"[我你他她它這那請]").pattern, x)):
                return None
            return checked([{"op": "replace", "find": unq(o[m.start(a):m.end(a)]), "with": final_text(o[m.start(b):m.end(b)]), "all": any(m[i] for i in al)}], app)
    if m := fm(READ):
        x = (m[1] or m[2] or "").strip()
        if not x:
            return [{"op": "read", **({"range": None} if app == "calc" else {"target": "all" if re.search(Z("什麼|哪些").pattern, f) else "auto"})}] if app != "calc" or len(f) > 1 else None
        t = {"target": "all"} if app == "writer" and re.fullmatch(Z(r"(?:這份|這個|整份|這篇|整篇)?(?:文件|文章|內容|全文)(?:的)?(?:內容)?").pattern, x) else target_of(o[m.start(1) if m[1] else m.start(2):], x, app)
        return checked([{"op": "read", **t}], app) if t is not None else None
    return None


# --- Calc ------------------------------------------------------------------------------------------------------------
_FN = [(Z(r"加總|總和|總計|合計|總額|相加|加起來|求和|總共|總數|sum").pattern, "sum"), (Z(r"平均值?數?|均值|average").pattern, "average"), (Z(r"最大值?|最高(?:值|分)?|最大的(?:數字?|值)?|max").pattern, "max"),
       (Z(r"最小值?|最低(?:值|分)?|最小的(?:數字?|值)?|min").pattern, "min"), (Z(r"計數|個數|有幾個(?:數字?|值)?|有多少個?(?:數字?|值)?|數量|count").pattern, "count")]
_FNW = "(?:" + "|".join(p for p, _ in _FN) + ")"
_IN = r"(?:輸入|填入|填上|填|寫入|寫上|寫|打上|打|放入|放上|放|改成|改為|設成|設為|設定為|設定成|等於|是|=|加入|key|變成|換成)"
_CE = rf"(?:(?:儲存格|單元格|格子)\s*)?({CELL})\s*(?:(?:這一?個?)?(?:儲存格|單元格|格子?)|這一?格|的值)?"
C_SET = Z(rf"(?:在|把|將|於)?\s*{_CE}\s*(?:裡面|裡|內|中|上|的地方)?\s*,?\s*{_IN}(?:成)?\s*(?:數字|文字|數值)?\s*(.+)")
C_SET2 = Z(rf"(?:把|將)?\s*(?:{_IN})?\s*(?:數字|文字|數值)?\s*(.+?)\s*(?:{_IN})?(?:到|在|進|入|給)\s*{_CE}\s*(?:裡面|裡|內|中)?")
C_OUT = Z(rf"(.+?)\s*(?:,\s*(?:並?把)?(?:結果|答案|總和)?)?(?:放在|寫在|放到|放進|填在|寫到|填到|顯示在|填入)\s*{_CE}(?:裡面|裡|中)?")
C_OUT2 = Z(rf"(?:在|於)?\s*{_CE}\s*(?:裡面|裡|內|中)?\s*,?\s*(?:放|寫|填入|填|輸入|計算|算出?|顯示|插入)?\s*(.+)")
C_FN = Z(rf"(?:把|將|請|對|從)?(?:計算|算出來?|算一下|算|求|插入|加入|給我|找出|做)?\s*(.*?)\s*(?:裡面|裡|內|中)?(?:的)?(?:所有)?(?:數字|數值|資料|值|儲存格)?(?:的)?(?:全部|都|全)?(?:做)?({_FNW})(?:公式|函數)?(?:是多少|多少|是什麼|算出來|起來)?")
C_FN2 = Z(rf"(?:計算|算出?|求|把|做|插入)?\s*({_FNW})\s*(.+?)")
C_ADD = Z(rf"(?:把|將|從)?\s*({CELL})\s*(?:一直)?加到\s*({CELL})(?:加總|的總和)?")
_KIND = r"(百分比|百分率|百分數|%|(?:新)?(?:台|臺)幣|nt\$?|ntd|twd|美金|美元|usd|\$|貨幣|金額|錢|日期|數字|數值|純?文字|文本)"
C_FMT = Z(rf"(?:把|將)?\s*(.*?)\s*(?:的)?(?:數字)?(?:格式)?(?:改成|改為|設成|設為|設定為|設定成|變成|顯示成|顯示為|換成|轉成|用|格式化為|格式化成|改用|以)\s*{_KIND}(?:的)?(?:格式|顯示|表示)*(?:[,\s]*({NZ})位小數)?")
C_DEC = Z(rf"(?:把|將)?\s*(.*?)\s*(?:的)?(?:數字)?(?:格式)?(?:改成|改為|設成|設為|設定為|顯示到?|取到?|保留|到|留|用|變成|四捨五入到)?(?:小數點?後?)?\s*(?:第)?({NZ})位(?:小數)?")
C_WIDTH = Z(rf"(?:把|將)?\s*(?:自動)?(?:調整|調)?\s*(.*?)\s*(?:的)?(?:自動)?(?:調整|調)?(?:欄寬|列寬|寬度|變寬|加寬|調寬|寬一點|拉寬|弄寬|寬)(?:一點|一些)?(?:(?:改成|設成|設為|調成|設定為|調整為|調到|改為|變成|為|是)?\s*(?:({NZ})\s*(mm|毫米|公釐|公分|cm|厘米)|(?:自動)?(?:調整|符合內容|最適|自動|適應)?))?")
_DESC = r"(?:由|從|按|依)?(?:大到小|高到低|多到少|新到舊|z到a)|(?:遞減|降冪|降序|倒序|反向)"
_ASC = r"(?:由|從|按|依)?(?:小到大|低到高|少到多|舊到新|a到z)|(?:遞增|升冪|升序)"
C_SORT = Z(rf"(?:把|將|請)?\s*(?:資料|表格|它|這些(?:資料)?|全部|整個表格?)?\s*(?:(.+?)\s*)??[,\s]*(?:(?:按照?|依照?|根據|以|用)\s*(.+?)(?:的值|的大小|的數值)?)?\s*[,\s]*({_DESC})?({_ASC})?\s*(?:來|做|的順序)?(?:排序|排列|排)(?:\s*(.+?))??\s*[,\s]*({_DESC})?({_ASC})?")
C_INS = Z(rf"(?:在)?\s*(?:(.+?)\s*(上面|上方|下面|下方|左邊|右邊|左側|右側|前面|後面|前|後|之前|之後|的?位置|那裡)?\s*)??(?:插入|新增|加入|增加|加上|多加|加)\s*({NZ})?\s*(?:個)?(?:新的?|空白的?|空的?)?\s*(橫?列|直?欄|直?行)")
C_DELN = Z(r"(?:刪除掉?|刪掉|移除|去掉|砍掉|刪)\s*(?:(?:這|目前|現在|那)(?:的)?一?(列|欄|行)|(.+))|(?:把|將)\s*(?:(?:這|目前|那)一?(列|欄|行)|(.+?))\s*(?:刪除掉?|刪掉|移除|去掉|砍掉|刪)")
C_CLR = Z(r"(?:清除|清空|清掉|刪除|刪掉|清)\s*(.+?)\s*(?:裡面|裡)?(?:的)?(?:內容|資料|數字|值|文字)?|(?:把|將)?\s*(.+?)\s*(?:裡面|裡)?(?:的)?(?:內容|資料|數字|值|文字)?(?:都|全部)?(?:清除|清空|清掉|刪除|刪掉)")
C_GOTO = Z(rf"(?:跳到|到|去|移到|移動到|前往|選取|選擇|選|點選?|跳去|游標移到|切換到)\s*{_CE}(?:去|那裡)?")
C_READ = Z(r"(?:念出?|唸出?|讀出?|讀取|告訴我|看一下|顯示)\s*(.+?)(?:的)?(?:內容|值|數字|是什麼|是多少|給我聽|出來)*|(.+?)(?:裡面|裡|內)?(?:的)?(?:內容|值|數字)?(?:是|有|寫|寫了)(?:什麼|多少)")


def _rng(o, f):
    f = f.strip()
    if not f or re.fullmatch(Z(r"(?:這|那|目前|現在|選取|選起來|選中)(?:的|了)?(?:個|些|幾個|一)?(?:數字|格子?|儲存格|單元格|範圍|資料|欄|列|行|數值)?(?:的)?|(?:數字|資料|它|它們|全部|上面的?數?字?|格式|儲存格)").pattern, f):
        return (None,)
    r = range_of(f)
    return (r,) if r else None


def formula(o, f):
    if m := C_ADD.fullmatch(f):
        return checked([{"op": "formula", "fn": "sum", "range": f"{cellref(m[1])}:{cellref(m[2])}", "cell": None}], "calc")

    def core(g):
        for rx, ri, fi in ((C_FN, 1, 2), (C_FN2, 2, 1)):
            m = rx.fullmatch(g)
            r = _rng(o, m[ri]) if m else None
            if r:
                return r[0], next(fn for p, fn in _FN if re.fullmatch(p, m[fi])), bool(m[ri].strip())
        return None
    c, cell = core(f), None
    if not c and (m := C_OUT.fullmatch(f)):
        c, cell = core(m[1].strip(" ,")), cellref(m[2])
    if not c and (m := C_OUT2.fullmatch(f)):
        c, cell = core(m[2]), cellref(m[1])
    if not c or (cell is None and not c[2] and re.fullmatch(Z(r"總共|總數|數量|最大|最小|最高|最低|相加").pattern, f)):
        return None
    return checked([{"op": "formula", "fn": c[1], "range": c[0], "cell": cell}], "calc")


def _kind(k):
    return ("percent" if k.startswith(("百分", "%")) else "usd" if k in ("美金", "美元", "usd", "$") else "date" if k == "日期" else "number" if k in ("数字", "数值") else
            "text" if k in ("文字", "纯文字", "文本") else "twd")


def calc(o, f):
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731
    if fm(INFO_CELL):
        return [{"op": "info", "what": "cell"}]
    if m := fm(C_GOTO):
        return checked([{"op": "goto", "cell": cellref(m[1])}], "calc")
    if m := fm(C_READ):
        g = 1 if m[1] else 2
        x = m[g].strip()
        r = range_of(x)
        if r or re.fullmatch(Z(r"(?:這|目前|現在)(?:的|個)*一?(?:格子?|儲存格|單元格)").pattern, x):
            return checked([{"op": "read", "range": r}], "calc")
    r = formula(o, f)
    if r:
        return r
    if m := fm(C_FMT):
        x = _rng(o, m[1])
        if x:
            a = {"op": "number_format", "range": x[0], "kind": _kind(m[2])}
            return checked([{**a, "decimals": num(m[3])} if m[3] else a], "calc")
    if m := fm(C_DEC):
        x = _rng(o, m[1])
        if x and "小数" in f:
            return checked([{"op": "number_format", "range": x[0], "kind": "number", "decimals": num(m[2])}], "calc")
    r = attrs(o, f, "calc")
    if r:
        return r
    if m := fm(C_WIDTH):
        x = re.sub(Z(r"^(?:這一?|目前的?)?欄$|^自動$").pattern, "", m[1].strip())
        r = _rng(o, x) or _rng(o, x + "栏")
        if r and (r[0] is None or re.fullmatch(r"([A-Z]+):\1", r[0])):
            w = num(m[2]) * (10 if m[3] in ("公分", "cm", "厘米") else 1) if m[2] else "auto"
            return checked([{"op": "col_width", "col": r[0].split(":")[0] if r[0] else None, "width": w}], "calc") or _limit()
    if m := fm(C_SORT):
        area, by = (m[1] or "").strip(), (m[2] or m[5] or "").strip()
        rg = _rng(o, area)
        br = range_of(by) or range_of(by + "栏") if by else None
        if rg is None or (by and not br):
            return None
        b, rg = re.match(r"([A-Z]*)", br)[1] if br else None, rg[0]
        if rg and not b and re.fullmatch(r"([A-Z]+):\1", rg):
            rg, b = None, rg.split(":")[0]
        return checked([{"op": "sort", "range": rg, "by": b or None, "desc": bool(m[3] or m[6])}], "calc")
    if m := fm(C_INS):
        return _insert(m)
    if m := fm(C_DELN):
        k = m[1] or m[3]
        if k:
            return [{"op": "delete_col" if k == "栏" else "delete_row", "at": None, "count": 1}]
        r = range_of((m[2] or m[4]).strip())
        if r and re.fullmatch(r"\d+:\d+", r):
            a, b = map(int, r.split(":"))
            return checked([{"op": "delete_row", "at": a, "count": b - a + 1}], "calc") or _limit()
        if r and re.fullmatch(r"[A-Z]+:[A-Z]+", r) and not re.search(Z(r"內容|資料").pattern, f):
            a, b = r.split(":")
            return checked([{"op": "delete_col", "at": a, "count": col_num(b) - col_num(a) + 1}], "calc") or _limit()
    if m := fm(C_CLR):
        x = (m[1] or m[2] or "").strip()
        r = _rng(o, x) if x else None
        if r:
            return checked([{"op": "clear_cells", "range": r[0]}], "calc")
    if m := fm(C_SET):
        return _cellact(cellref(m[1]), o[m.start(2):m.end(2)])
    if (m := fm(C_SET2)) and re.search(Z(rf"^(?:把|將|{_IN})").pattern, f):
        return _cellact(cellref(m[2]), o[m.start(1):m.end(1)])
    return None


def _insert(m):
    row = not m[4].endswith("栏")
    after = bool(m[2] and re.match(Z(r"下|右|後|之後").pattern, m[2]))
    n, x, at = num(m[3]) if m[3] else 1, (m[1] or "").strip(), None
    if x and not re.fullmatch(Z(r"(?:這|目前|現在)(?:的)?一?(?:列|欄|行|裡|格)?").pattern, x):
        r = range_of(x) or range_of(x + ("列" if row else "栏"))
        k = re.match(r"[A-Z]*(\d+)" if row else r"([A-Z]+)", r) if r else None
        if not k:
            return None
        at = int(k[1]) + after if row else col_letter(col_num(k[1]) + after)
    return checked([{"op": "insert_row" if row else "insert_col", "at": at, "count": n}], "calc") or _limit()


# --- Impress ---------------------------------------------------------------------------------------------------------
_SL2 = r"(?:投影片|幻燈片|簡報|slide|頁)"
I_NEW = Z(rf"(?:新增|加入|加上|加|插入|建立|增加|開|做|再加|多加|再來)(?:一|1)?(?:張|頁|個)?\s*(?:新的?)?\s*(空白|標題|只有標題|標題(?:和|與|及|跟)內容)?(?:的)?\s*{_SL2}?(?:頁)?"
          r"(?:[,\s]*(?:(?:標題|題目|主題)(?:是|為|叫做?|寫|用|:|設為|設成)?|叫做?|名為)[:,\s]*(.+?))??(?:[,\s。]*(?:內容|內文|正文|文字)(?:是|為|寫|用|:|設為|放)?[:,\s]*(.+))?")
I_NEW2 = Z(rf"(?:新增|加入|加|插入|建立|增加|做)(?:一|1)?(?:張|頁|個)?\s*(?:標題(?:是|為|叫做?)?|叫做?|名為|關於)\s*(.+?)\s*的\s*(?:新)?{_SL2}")
I_TITLE = Z(rf"(?:把|將)?\s*(?:這張|這頁|這一頁|這一張|目前)?(?:{_SL2})?(?:的)?\s*(?:標題|題目)\s*(?:改成|改為|設成|設為|設定為|設定成|變成|換成|寫上?|寫成|打上?|輸入|填入?|是|為|叫做?|:|改)[:,\s]*(.+)|(?:寫|輸入|加上?|加入|新增|設定?)(?:一個)?標題[:,\s]*(.+)")
I_TITLE2 = Z(r"在?標題(?:框|欄)?(?:裡面|裡|中|上)?(?:寫上?|輸入|打上?|加上?|填)[:,\s]*(.+)|(?:把|將)\s*(.+?)\s*(?:放|寫|填|打)(?:到|在|進|入)標題(?:裡|中|上|框)?")
I_BODY = Z(rf"(?:把|將|在)?\s*(?:這張|這頁|這一頁|目前)?(?:{_SL2})?(?:的)?\s*(?:內容|內文|正文|本文|文字方塊)(?:裡面|裡|中|框)?\s*(?:改成|改為|設成|設為|設定為|變成|換成|寫上?|寫成|打上?|輸入|填入?|是|為|:|加上?|加入)[:,\s]*(.+)|(?:把|將)\s*(.+?)\s*(?:放|寫|填|打)(?:到|在|進|入)(?:內容|內文|正文)(?:裡|中|框)?")
I_GO = Z(rf"(?:(?:跳|切換?|回|換|翻|移)?(?:到|去|至)?\s*)?(?:(下|上|前|後)一?(?:張|頁|個)(?:{_SL2})?|第\s*({NZ})\s*(?:張|頁)(?:{_SL2})?|(第一|最後|最前|最末)(?:面)?(?:的)?一?(?:張|頁)(?:{_SL2})?|(?:投影片|slide)\s*({NZ}))(?:去)?")
I_DEL = Z(rf"(?:把|將)?\s*(?:刪除掉?|刪掉|移除|刪)?\s*(?:(?:這|目前|現在)(?:的)?一?(?:張|頁)?(?:的)?(?:{_SL2})?|第\s*({NZ})\s*(?:張|頁)(?:的)?(?:{_SL2})?|(?:目前的?)?(?:{_SL2})\s*({NZ})?)\s*(?:刪除掉?|刪掉|移除|刪)?")


def impress(o, f):
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731

    def cut(m, *gs):
        g = next(i for i in gs if m[i])
        return final_text(o[m.start(g):m.end(g)]) if len(m[g]) < 300 else o[m.start(g):m.end(g)]
    if re.search(Z("刪|移除").pattern, f) and (m := fm(I_DEL)):
        return checked([{"op": "delete_slide", "at": _n(m, 1, 2, default=None)}], "impress")
    if m := fm(I_GO):
        to = {"下": "next", "后": "next", "上": "prev", "前": "prev", "第一": "first", "最前": "first"}.get(m[1] or m[3] or "", "last") if m[1] or m[3] else "first" if m[2] == "一" else num(m[2] or m[4])
        return checked([{"op": "goto_slide", "to": to}], "impress")
    if m := fm(I_NEW2):
        return checked([{"op": "new_slide", "layout": "title_content", "title": cut(m, 1)}], "impress")
    if (m := fm(I_NEW)) and re.search(Z(rf"{_SL2}|張").pattern, f[:m.start(2) if m[2] else m.start(3) if m[3] else len(f)]):
        lay = m[1] or ""
        a = {"op": "new_slide", "layout": "blank" if lay == "空白" else "title" if lay in ("标题", "只有标题") else "title_content"}
        if m[2]:
            a["title"] = cut(m, 2)
        if m[3]:
            a["body"] = cut(m, 3)
        return checked([a], "impress")
    r = attrs(o, f, "impress")
    if r:
        return r
    for rx, op in ((I_TITLE2, "set_title"), (I_TITLE, "set_title"), (I_BODY, "set_body")):
        if m := fm(rx):
            return checked([{"op": op, "text": cut(m, 1, 2)}], "impress")
    return None


# --- free text ---------------------------------------------------------------------------------------------------------
WRITE = Z(r"(?:幫我)?(?:寫上|寫下|寫入|寫出|寫|打上|打出|打字|打入|打(?=[\s:\"a-z0-9])|輸入|鍵入|記下)(?:文字|以下(?:文字|內容)?|這句話?|這段(?:話|文字)?|一行字?|幾個字|字)?(?:[:,]|\s)*")
INS = Z(r"(?:插入|加上|加入|新增|加|放上|填上)(?:(?:一段)?(?:文字|以下(?:文字|內容)|這句話?|這段(?:話|文字)|一行字?|一句話?|句子|字)[:,\s]*|\s*(?=\"))")
PRE = Z(r"(?:在|到)?(?:(?:文件|文章|全文)?(?:的)?(最後面?|結尾|末尾|最下面|後面|尾端|文末)|((?:新的?一段|新的?段落|新的?一行|下一行|下一段|另起一段|另起一行|換行)(?:後|之後)?)|((?:文件|這裡|這邊|游標(?:處|這裡|位置)?|writer|投影片|文字方塊|目前位置)(?:裡面|裡|中|上)?))(?:的地方|那裡|上)?(?:[,\s]|再)*(?=寫|打|輸入|加|插入|新增|鍵入|填|放)")
USE = Z(r"(?:用|以)(.{1,16}?)(?:的?(?:字體|字型|字|顏色|方式|樣式|格式))?(?:來)?(寫上|寫下|寫|打上|打|輸入)\s*[:,]?\s*(?=.)")
BADW = Z(r"(?:得|的|完|錯|好了|過|給你|什麼|在哪|不|多少|程式|代碼|作業|功課|法|手|code|python|一?個程式|一?個函[數式]|一?段(?:程式|代碼|python|code))|(?:中文|英文|日文|下來|出來|進去|字)$|(?:詩|信|歌|文章|故事|中文|英文|日文|字|程式).*嗎[?]?$|.*(?:什麼|怎麼寫)[?]?$")
_NOUN = r"(?:文字|文章|短文|作文|信|信件|電子郵件|郵件|email|e-mail|詩|新詩|故事|摘要|簡介|介紹|自我介紹|報告|段落|清單|列表|心得|演講稿|講稿|感謝信|感謝函|道歉信|邀請函|邀請信|公告|通知|說明|結論|大綱|笑話|祝福|祝福語|賀詞|履歷|日記|情書|廣告|文案|口號|標語|新聞稿|企劃|計畫|計劃|提案|食譜|評論|散文|小說|開場白|前言|歌詞|推薦信|求職信|請假單|請假信|辭職信|會議記錄|重點|描述|句子|話|內容|段子|悼詞|致詞)"
_Q = rf"(?:一|兩|幾|{NZ})?\s*"
COMPOSE = Z(rf"(?:(?:{_Q}(?:段|篇|封|首|則|份)(?!$)|(?:一些|一點|點|些)).+|{_Q}(?:個|句|行|張|小段|短段|百字|百個字|字)(?:簡短|簡單|短|小|有趣|好笑|長|正式|\d|的|左右)*.*{_NOUN}.*|{_Q}(?:句)(?:關於|描述|介紹|形容).+|(?:關於|有關).+|(?:封|篇|首|段|份|則|個|張)(?!$).*|(?:電子郵件|郵件|email|e-mail|信)給.+|給.{{1,12}}的.{{0,6}}{_NOUN}|(?:自我介紹|感謝信|感謝函|道歉信|邀請函|情書|請假單|請假信|辭職信|求職信|推薦信|信|詩|故事|作文|日記)(?:給.+)?|.{{1,20}}的(?:故事|詩|摘要|簡介|介紹|報告|文章|演講稿|信|心得|文案|大綱|作文)|(?:{_Q})(?:段|篇|封|首|則|份)(?:{_NOUN})?)")
MAKE = Z(rf"(?:產生|生成|列出|擬|草擬|撰寫|創作|想|編|做|列)(一?(?:個|段|篇|封|首|則|份|張|些)?.*(?:{_NOUN}).*)")
SUFFIX = Z(r"(.+?)[\s,]+(?:並且|並|然後|而且)?\s*((?:用|以|要|設成|改成|變成|加|變|放|置|靠|粗|斜|底線).{1,30})$")
HEADING = Z(r"(?:寫上?|加上?|加入|新增|插入|打上?|輸入|建立|做)(?:一?個)?\s*(?:([一二三123])級)?(大|主|副|小|子|次)?(標題)\s*([一二三123])?(?:是|為|叫做?|寫|[:,]|\s)+(.+)")


def literal(o, f, app, opened=True):
    wh = "cursor"
    if m := PRE.match(f):
        wh = "end" if m[1] else "new_paragraph" if m[2] else "cursor"
        o, f = o[m.end():], f[m.end():]
        f2 = re.sub(Z(r"^(?:加上|加入|加|插入|新增|放上)(?!文字|一行|一句|這|一段|以下)").pattern, "写", f)
        o, f = "寫" + o[len(f) - len(f2) + 1:] if f2 != f else o, f2
    if app == "writer" and (m := HEADING.fullmatch(f)):
        n = num(m[1] or m[4] or "1")
        st = f"heading{n}" if m[1] or m[4] else "heading2" if m[2] and m[2] in "副小子次" else "title"
        return checked([{"op": "insert_text", "text": final_text(o[m.start(5):m.end(5)])}, {"op": "para", "target": "auto", "style": st}], app)
    pre = []
    if app != "calc" and opened and (m := re.match(Z(r"用(?:中文|英文|英語)(?=寫)").pattern, f)) and (r := literal(o[m.end():], f[m.end():], app)) and isinstance(r, dict):
        r["compose"]["lang"] = "zh" if "中" in m[0] else "en"
        return r
    if app != "calc" and (m := USE.match(f)):
        pre = scan_actions(o[m.start(1):], "用" + m[1], app, TOKENS) or []
        if not pre:
            return None
        o, f = o[m.start(2):], f[m.start(2):]
    if opened and app != "calc" and (m := MAKE.fullmatch(f)) and not BADW.match(m[1]):
        return _compose(o[m.start(1):], m[1])
    m = WRITE.match(f) or INS.match(f)
    if not m or (app == "calc" and not m[0]):
        return None
    sep = bool(re.search(r"[:,\s\"]$", m[0])) and bool(re.search(r"[:\"]", m[0]))
    body, bf = o[m.end():], f[m.end():]
    if not bf.strip(" .,。!?"):
        if bf.strip().endswith("?") or not opened and not WRITE.match(f):
            return None
        raise Ask("text")
    if bf[0] not in '"' and not sep:
        if BADW.match(bf.strip(" .。!")) or re.match(Z(r"打(?:開|電|給|球|掃|折)").pattern, f):
            return None
        g = f[re.match(Z(r"(?:幫我)?(?:寫上|寫下|寫出|寫|打上|打|輸入)").pattern, f).end():] if re.match(Z(r"(?:幫我)?(?:寫|打|輸入)").pattern, f) else bf
        if app != "calc" and COMPOSE.fullmatch(g.strip(" .。!?")) and not re.match(Z(r"(?:這|以下|一行字|文字)").pattern, g):
            return _compose(o[len(o) - len(g):], g) if opened else None
        if not opened and re.match(Z(r"(?:一|兩|幾|個|封|首|篇|段|份|關於|給|詩|信|歌|故事|作文|文章|報告|日記)").pattern, bf):
            return None
    if app == "calc":
        return checked([{"op": "set_cell", "cell": None, "value": value(re.sub(r"^(?:數字|文字|数字)\s*", "", body))}], app)
    extra = list(pre)
    if not pre and (s := SUFFIX.fullmatch(bf.rstrip(" .。!"))):
        x = attrs(body[s.start(2):], s[2], app, True)
        if x:
            extra, body = x, body[:s.end(1)]
    t = final_text(body)
    return checked([{"op": "insert_text", "text": t, "where": wh}, *extra], app) if t else None


def _compose(o, f):
    req = o.strip().rstrip("。.").strip()
    lang = "en" if re.search(Z(r"英文|英語|english").pattern, f) else "zh"
    length = ("letter" if re.search(Z(r"信|郵件|email|邀請函|感謝函|e-mail|請假|報告|文章|作文|演講稿|講稿").pattern, f) else "list" if re.search(Z(r"清單|列表|大綱|重點").pattern, f) else
              "short" if re.search(Z(r"[一兩]?句|笑話|口號|標語|標題|祝福").pattern, f) else "paragraph")
    return {"compose": {"request": req, "lang": lang, "length": length, "where": "cursor"}}
