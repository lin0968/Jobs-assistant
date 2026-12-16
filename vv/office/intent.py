"""Rules only, whole sentence only (anything else is a normal chat turn):
parse_office: 「打開 Writer」 / "open Calc": a new blank document.
parse_library: 「儲存到文件庫」, 「存成季報」, 「用 Writer 打開季報」, 「編輯合約」, "save it as quarterly report", "edit the budget"."""
from __future__ import annotations

import re
from dataclasses import dataclass

_HEARD = dict.fromkeys(("rider", "ridery", "ryder", "riter"), "writer")      # how speech recognition writes "Writer"
_WRITER = "writer|" + "|".join(_HEARD)
_APP = rf"(?:libre\s*office\s*)?(?P<app>{_WRITER}|calc|impress)"
_EN = re.compile(r"^(?:(?:hey|ok|okay|please|can you|could you|would you)[\s,]+)*(?:open|start|launch)\s+(?:up\s+)?"
                 r"(?:(?:a|the)\s+)?(?:new\s+)?" + _APP + r"(?:\s+(?:document|app|for me))*(?:[\s,]+(?:please|now))*$", re.I)
_ZH = re.compile(r"^(?:請|麻煩|幫我|你|可以|能|能不能|可不可以|给我|給我|请|麻烦|帮我|[\s,，])*"
                 r"(?:打開|開啟|啟動|開|打开|开启|启动|开)\s*(?:一個|一个)?\s*(?:新的)?\s*" + _APP +
                 r"\s*(?:文件|程式)?\s*(?:好嗎|好吗|吧|嗎|吗|謝謝|谢谢)?$", re.I)


def parse_office(text: str) -> str | None:
    """"writer" | "calc" | "impress", or None."""
    t = re.sub(r"[\s。．.!！?？]+$", "", (text or "").strip())
    if len(t) > 80:
        return None
    m = _EN.match(t) or _ZH.match(t)
    return _HEARD.get(a := m.group("app").lower(), a) if m else None


# ---------------------------------------------------------------- documents library
@dataclass
class LibraryCommand:
    op: str                          # save | open; from the conversation (library.py): pick | range | cancel
    title: str = ""                  # save: the name that was said
    query: str = ""                  # open: the name that was said
    app: str | None = None           # open: "in Writer"
    sure: bool = False               # open: about a document for certain; else only if the library has such a name
    named: bool = False              # save: after the question for the name
    doc: object = None               # save: the open document that was asked about; pick: the chosen DocMeta
    kind: str = ""                   # cancel: the question that was cancelled
    count: int = 0


_APPS = {"writer": "writer", **_HEARD, "word": "writer", "calc": "calc", "excel": "calc", "impress": "impress", "powerpoint": "impress"}
_A = rf"(?:libre\s*office\s*|microsoft\s*|ms\s*)?(?P<app>{_WRITER}|word|calc|excel|impress|power\s*point)"
_PE = (r"^(?:(?:hey|ok|okay|please|and|then|now|so|can you|could you|would you|will you|i want to|i'd like to|i would like to|"
       r"i want you to|let's|help me(?: to)?)[\s,]+)*")
_PZ = r"^(?:請|请|麻煩|麻烦|幫我|帮我|幫忙|帮忙|你|可以|可不可以|能不能|能|我要|我想要?|現在|现在|然後|然后|再|[\s,，])*"
_THING_E = (r"(?:it|this|that|everything|(?:the|this|that|my)(?: (?:open|new|current|whole))? (?:document|file|doc|text|letter|spreadsheet|"
            r"sheet|table|presentation|slides|slide ?show|writer|calc|impress)(?: (?:document|file))?)")
_THING_Z = (r"(?:(?:把|將|将)?\s*(?:它|這個|这个|(?:這|这|那|目前的?|現在的?|现在的?|打開的|打开的)?(?:一)?(?:份|個|个|張|张|篇)?"
            r"(?:文件|文檔|文档|檔案|档案|檔|档|試算表|试算表|表格|簡報|简报|內容|内容)))?\s*")
_LIB_E = r"(?:my|the|our)\s+(?:(?:personal\s+)?(?:documents?|docs?|files?)(?:\s+(?:library|folder|page))?|library)"
_LIB_Z = (r"(?:(?:我的|個人的?|个人的?)?(?:文件|文檔|文档|檔案|档案|資料|资料)(?:庫|库|夾|夹)|我的(?:文件|文檔|文档|檔案|档案))"
          r"(?:裡面|里面|裡|里|中|內|内)?")
_STORE_Z = r"(?:另存新檔|另存新档|另存|儲存|储存|保存|存檔|存档|存)"
_INTO_Z = r"(?:(?:另存|儲存|储存|保存|存檔|存档|存|放|加|收|移)(?:起來|起来)?\s*(?:到|進去?|进去?|入|在|至)|加入|放入)\s*"
_CALLED_Z = r"(?:(?:檔名|档名|名字|名稱|名称|標題|标题)\s*(?:就)?(?:是|叫做?|為|为|用)|叫做?|取名(?:為|为)?|命名(?:為|为)?|名為|名为)"
_I = re.I
_SAVE = [re.compile(p, _I) for p in (
    _PE + r"(?:save|store|put|add|keep|file|copy|move)\s+(?:" + _THING_E + r"\s+)?(?:in|to|into)\s+" + _LIB_E +
    r"(?:[\s,]+(?:and\s+)?(?:as|under(?:\s+the\s+name)?|with\s+the\s+name|called?|named?|(?:call|name)\s+it)\s+(?P<name>.+))?$",
    _PE + r"(?:save|store)\s+(?:" + _THING_E + r"\s+)?(?:as|under\s+the\s+name(?:\s+of)?|with\s+the\s+name|under)\s+(?P<name>.+)$",
    _PZ + _THING_Z + r"(?:用|以)\s*(?P<name>.+?)\s*(?:的名字|的名稱|的名称|這個名字|这个名字|這個名稱|为名|為名)\s*(?:" + _INTO_Z + _LIB_Z + r"|" +
    _STORE_Z + r"(?:起來|起来)?)$",
    _PZ + _THING_Z + _INTO_Z + _LIB_Z + r"(?:[\s,，]*(?:並|并|然後|然后)?\s*(?:" + _CALLED_Z + r"|成|為|为)\s*(?P<name>.+))?$",
    _PZ + _THING_Z + _STORE_Z + r"\s*(?:成為|成为|成|為|为|做|作|[,，\s]*" + _CALLED_Z + r")\s*(?P<name>.+)$",
)]
_OPEN_V = r"(?:打開|打开|開啟|开启|開|开|叫出|編輯|编辑|修改)"
_EDIT_V = r"(?:編輯|编辑|修改)(?:一下)?"
_OPEN = [re.compile(p, _I) for p in (
    _PE + r"(?:open|edit|load|show(?: me)?|bring up|pull up|reopen)\s+(?:up\s+)?(?P<q>.+?)\s+(?:in|with|using|inside)\s+(?:the\s+)?" + _A + r"$",
    _PE + r"(?:use|using|in|with)\s+" + _A + r"[\s,]+(?:to\s+)?(?:open|edit|load|reopen)\s+(?P<q>.+)$",
    _PE + r"(?:open|start|launch)\s+" + _A + r"\s+(?:with|and\s+(?:open|edit|load))\s+(?P<q>.+)$",
    _PZ + r"(?:用|以|使用|在)\s*" + _A + r"\s*(?:裡面|里面|裡|里|中|上)?\s*(?:來|来|幫我|帮我)?\s*(?:把|將|将)?\s*" + _OPEN_V + r"\s*(?P<q>.+)$",
    _PZ + r"(?:用|以|使用|在)\s*" + _A + r"\s*(?:裡面|里面|裡|里|中|上)?\s*(?:把|將|将)\s*(?P<q>.+?)\s*" + _OPEN_V + r"$",
    _PZ + r"(?:把|將|将)\s*(?P<q>.+?)\s*(?:用|以|在)\s*" + _A + r"\s*(?:裡面|里面|裡|里|中|上)?\s*" + _OPEN_V + r"$",
    _PZ + _OPEN_V + r"\s*(?P<q>.+?)[\s,，]*(?:用|以|在)\s*" + _A + r"\s*(?:裡面|里面|裡|里|中|上)?(?:" + _OPEN_V + r")?$",
)]
_EDIT = [re.compile(p, _I) for p in (
    _PE + r"(?:edit|modify|revise|reopen|(?:continue|keep|go on) (?:editing|working on|with)|work on)\s+(?P<q>.+)$",
    _PE + r"(?:open|bring up|pull up)\s+(?P<q>.+?)\s+(?:for editing|to edit(?: it)?|and edit it|in the editor)$",
    _PZ + r"(?:把|將|将)\s*(?P<q>.+?)\s*(?:打開|打开|開啟|开启|叫出)(?:來|来)?\s*" + _EDIT_V + r"$",
    _PZ + r"(?:打開|打开|開啟|开启|叫出)\s*(?P<q>.+?)\s*(?:來|来|並|并|進行|进行)?\s*" + _EDIT_V + r"$",
    _PZ + _EDIT_V + r"\s*(?P<q>.+)$",
)]
# a file type is not a name: the library has the document and its PDF anyway
_FORMAT = re.compile(r"^(?:an?\s+|一個|一份)?(?:pdf|word|docx?|excel|xlsx?|powerpoint|pptx?|odt|ods|odp)(?:\s*(?:file|document|檔案?|档案?|文件|格式))?$", _I)
_PLAIN = re.compile(r"^(?:(?:the|a|an|this|that|my|new|blank|empty|another|one|it|them|again|document|documents|file|files|doc|docs|"
                    r"spreadsheet|sheet|presentation)\b\s*)*$|^(?:這|这|那|一|新|空白|的|份|個|个|張|张|它|文件|文檔|文档|檔案|档案|檔|档|試算表|试算表|簡報|简报)*$", _I)
# what "edit the ..." means inside an open document, and other things that are no documents
_PART = re.compile(
    r"^(?:(?:the|this|that|my|first|second|third|last|next|previous|whole|selected|same)\s+)*(?:titles?|headings?|headers?|footers?|text|"
    r"paragraphs?|sentences?|words?|lines?|cells?|rows?|columns?|slides?|tables?|fonts?|colou?rs?|selection|photos?|pictures?|images?|videos?|"
    r"songs?|playlists?|lists?|(?:shopping|grocery|to-?do)\s+list|reminders?|timers?|alarms?|memor(?:y|ies)|profile|settings|names?|password|"
    r"account|message|e-?mail|code|page|formula|chart)\b.*$|"
    r"^(?:(?:這|这|那|第|目前|現在|现在|選取|选取|我|的|個|个|一|二|三|兩|\d|張|张|行|段|句)*)(?:標題|标题|文字|內容|内容|段落|句子?|字體?|字体|字型|顏色|颜色|"
    r"大小|行距|欄|列|行|格子?|儲存格|储存格|單元格|单元格|表格|投影片|幻燈片|幻灯片|頁首|頁尾|頁面|页面|照片|圖片|图片|影片|音樂|歌單?|清單|清单|購物清單|"
    r"购物清单|待辦.*|待办.*|設定|设定|设置|提醒|鬧鐘|闹钟|計時器|记忆|記憶|名字|名稱|名称|密碼|密码|帳號|账号|公式|圖表|图表)(?:的.*)?$", _I)
_DOC = re.compile(r"\b(?:document|file|report|contract|budget|invoice|letter|proposal|spreadsheet|presentation|minutes|notes|agenda|plan|resume|"
                  r"manual|quote|schedule|agreement)$|(?:報告?|报告?|約|约|合同|書|书|單|单|表|紀?錄|记录|纪录|計[畫劃]|计划|企[劃划]|簡報|简报|手冊|手册|"
                  r"文件|文檔|文档|檔案?|档案?|信|履歷|履历|預算|预算|章程|大綱|大纲|筆記|笔记)$", _I)
_QUOTES = "「」『』《》\"'“”‘’`"
_TAIL = re.compile(r"(?:[\s,，]*(?:please|thanks|thank you|for me|right now|now|謝謝你?|谢谢你?|好嗎|好吗|可以嗎|可以吗|行嗎|行吗|吧|喔|哦|啦|好了|就好))+$", _I)


def _tidy(text: str) -> str:
    t = re.sub(r"[\s。．.!！?？,，]+$", "", re.sub(r"[’`]", "'", (text or "").strip()))
    return re.sub(r"[\s。．.!！?？,，]+$", "", _TAIL.sub("", t))


def _name(s: str) -> str:
    s = re.sub(r"[\s,，]*(?:放|存)?(?:到|進|进|在|in|to|into)\s*(?:" + _LIB_Z + r"|" + _LIB_E + r")$", "", s.strip(), flags=_I)
    s = re.sub(r"^(?:the\s+)(?=\S)", "", s.strip(" \t" + _QUOTES), flags=_I).strip(" \t" + _QUOTES)
    return "" if _FORMAT.match(s) or _PLAIN.match(s) else s


def _query(s: str) -> str:
    s = s.strip(" \t,，" + _QUOTES)
    m = re.match(r"^(?:(?:the|my|a)\s+)?(?:document|file|doc|spreadsheet|presentation)\s+(?:called|named|with the name)\s+(.+)$", s, _I) or \
        re.match(r"^(?:那|這|这|一)?(?:份|個|个)?\s*(?:名字|名稱|名称)?叫做?\s*(.+?)\s*(?:的(?:那[份個个])?(?:文件|檔案?|档案?|文檔|文档)?)?$", s)
    s = m.group(1) if m else s
    s = re.sub(r"^(?:the|my|our|an?)\s+", "", s.strip(_QUOTES), flags=_I)
    s = re.sub(r"^(?:我的|那份|那個|那个|這份|这份|一份)(?=.)", "", s)
    s = re.sub(r"(?<=\S)(?:\s+(?:document|file|doc)|的?(?:文件|檔案|档案|文檔|文档))$", "", s, flags=_I)
    return s.strip(" \t,，的" + _QUOTES)


def parse_library(text: str) -> LibraryCommand | None:
    t = _tidy(text)
    if not t or len(t) > 160:
        return None
    for rx in _SAVE:
        if m := rx.match(t):
            return LibraryCommand("save", title=_name(m.group("name") or ""))
    for rx in _OPEN:
        if m := rx.match(t):
            q = _query(m.group("q"))
            return None if not q or _PLAIN.match(m.group("q").strip()) else \
                LibraryCommand("open", query=q, app=_APPS[re.sub(r"\s", "", m.group("app").lower())], sure=True)
    for rx in _EDIT:
        if m := rx.match(t):
            raw, q = m.group("q").strip(), _query(m.group("q"))
            if not q or _PLAIN.match(raw) or _PART.match(q):
                return None
            return LibraryCommand("open", query=q, sure=bool(_DOC.search(raw)))
    return None


_CALL = re.compile(
    r"^(?:(?:please|just|ok|okay|um|uh|yes|let's|let us)[\s,]+)*(?:(?:call|name|title|save)\s+(?:it|this|that|the (?:document|file))(?:\s+(?:as|under))?|"
    r"(?:the|its)\s+(?:name|title)\s+(?:is|should be|will be)|it's\s+(?:called|named)|it\s+(?:is|should be|will be)\s+(?:called|named))\s+(?P<n>.+)$|"
    r"^(?:請|请|幫我|帮我|那|嗯|好|[\s,，])*(?:它|這份文件|这份文件|這個文件|这个文件|文件)?\s*(?:就)?\s*(?:" + _CALLED_Z + r")\s*(?P<z>.+)$", _I)


_ASKS = re.compile(r"^(?:what|who|when|where|why|how|which|is|are|can|could|do|does|did|will|would|should)\b.*[?？]\W*$|"
                   r"(?:什麼|什么|幾點|几点|哪|誰|谁|怎麼|怎么|為何|为何|多少).*[?？]\W*$|[嗎吗呢]\W*$", _I)


def spoken_name(text: str) -> str | None:
    """The name in the answer to "What should I call this document?"; None when the sentence is no name. Speech
    recognition also ends names with "?" or a comma, so a question mark alone does not make it a question."""
    if len(text or "") > 120 or _ASKS.search((text or "").strip()):
        return None               # a question to the assistant
    t = _tidy(text)
    m = _CALL.match(t)
    return (m.group("n") or m.group("z") if m else t).strip(" \t,，" + _QUOTES) or None
