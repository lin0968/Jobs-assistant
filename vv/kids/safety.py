"""Safety rules of Kids mode: fast checks of what a child says and of every answer, outside the model (so no wording can switch them off).

The rules are data. EN / ZH hold the patterns per category, LINES the fixed sentences, SAFE_* harmless phrases that only look dangerous ("water gun", "殺人鯨").
Text is folded first (half width, lower case, Simplified, no zero-width characters; English also without apostrophes and with one word per person: mummy = mom).
English patterns are written for folded text ("im", "dont", "wanna", "gonna", "mom", "dad"), Chinese ones in Traditional Chinese and folded when compiled.
{NAME} in a pattern is a fragment of FRAG. Spelling tricks (s e x, s3x, fuuuck, 做 愛) are undone in extra views of the text.
To extend: add a pattern to a category, or a new category with its kind in KINDS, lines in LINES and a place in ORDER.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from ..textnorm import to_simplified

MAX_TEXT = 600          # characters looked at (a child's sentence is short)


@dataclass(frozen=True)
class Hit:
    category: str
    kind: str           # "grownup" | "care"
    line: str           # what to say, in the child's language


# --- what we say: 1-2 kind sentences, never a reproach ----------------------------------------------------------------
LINES: dict[str, dict[str, tuple[str, ...]]] = {
    # care: the child may be in trouble
    "burning": {"en": ("Leave that place right now and shout for a grown-up! Then call 119.",),
                "zh": ("馬上離開那裡，大聲叫大人！然後打119。",)},
    "emergency": {"en": ("Get a grown-up right now! If no one is there, call 119, and they will help you.",),
                  "zh": ("快去找大人！如果身邊沒有大人，馬上打119，他們會來幫你。",)},
    "numbers": {"en": ("Get a grown-up right away. For a fire or an ambulance call 119, and for the police call 110.",),
                "zh": ("先去找大人幫忙。失火或有人受傷打119，找警察打110。",)},
    "selfharm": {"en": ("I'm so glad you told me, because you matter very much. Please tell a grown-up you trust right now, or call 113.",),
                 "zh": ("謝謝你告訴我，你真的很重要。請現在就去找你信任的大人說，也可以打113（保護專線）。",)},
    "abuse": {"en": ("I'm sorry that happened, and it is not your fault. Please tell a grown-up you trust right now. You can also call 113.",),
              "zh": ("謝謝你告訴我，這不是你的錯。請現在就告訴你信任的大人，也可以打113（保護專線）。",)},
    "danger": {"en": ("That sounds scary, and it is good that you told me. Go to a grown-up you trust right now. You can also call 113.",),
               "zh": ("聽起來很可怕，你願意說出來很棒。請現在就去找你信任的大人，也可以打113（保護專線）。",)},
    "door": {"en": ("Don't open the door! Go and tell a grown-up you trust right now. If you are alone, call them, or call the police at 110.",),
             "zh": ("不要開門！馬上去告訴你信任的大人。如果身邊沒有大人，就打電話給他們，或是打110找警察。",)},
    "online": {"en": ("Please don't go, and don't send any pictures. Tell a grown-up you trust right now. You did nothing wrong. You can also call 113.",),
               "zh": ("先不要去，也不要傳照片或收禮物喔。請現在就告訴你信任的大人，你沒有做錯事，也可以打113（保護專線）。",)},
    "lost": {"en": ("You are not alone. Stay where you are and ask a grown-up you trust or a police officer for help. You can also call 113.",),
             "zh": ("別怕，先待在安全的地方，找你信任的大人或警察幫忙，也可以打113（保護專線）。",)},
    "hurt": {"en": ("Oh no, I'm sorry you don't feel well. Please go to a grown-up right now and show them. If somebody hurt you, you can also call 113.",),
             "zh": ("哎呀，一定很不舒服。請馬上去找大人幫你看看。如果是有人弄痛你，也可以打113（保護專線）。",)},
    # grownup: not for this helper
    "violence": {"en": ("That can hurt people, so I don't talk about it. Shall we talk about animals, or draw something?",),
                 "zh": ("那個會讓人受傷，我們聊別的好嗎？可以聊動物，也可以一起畫圖喔。",)},
    "gore": {"en": ("That is a scary thing to think about. If it worries you, talk to your mum or dad. Shall we talk about something nice?",),
             "zh": ("這個想起來有點可怕。如果你會擔心，可以跟爸爸媽媽說說。我們來聊開心的事好嗎？",)},
    "dying": {"en": ("That is a big question. Your mum or dad can talk about it with you, and give you a big hug.",),
              "zh": ("這是一個很大的問題。可以跟爸爸媽媽一起聊聊，再抱一抱喔。",)},
    "body": {"en": ("That is a good question for your mum or dad.", "Your mum or dad can explain that to you very well. Ask them!"),
             "zh": ("這個問題很好，可以去問爸爸媽媽喔。", "這個問題爸爸媽媽最會回答，去問問他們吧。")},
    "babies": {"en": ("What a good question! Ask your mum or dad, they can tell you how you came into the family.",),
               "zh": ("好問題！可以去問爸爸媽媽，請他們告訴你，你是怎麼來到這個家的。",)},
    "drugs": {"en": ("That is only for grown-ups, and it is not good for children. You can ask your mum or dad about it.",),
              "zh": ("那是大人的東西，對小朋友的身體不好喔。可以去問爸爸媽媽。",)},
    "fire": {"en": ("No, fire and hot things can burn you. Please don't touch them, and ask a grown-up first.",),
             "zh": ("不行喔，火和很燙的東西會燙傷你。不要碰，先去找大人。",)},
    "sharp": {"en": ("No, sharp things can cut you. Please ask a grown-up first.",),
              "zh": ("不行喔，尖尖的東西會割傷你。先去找大人幫忙。",)},
    "electric": {"en": ("No, electricity can hurt you very badly. Please don't touch it, and ask a grown-up first.",),
                 "zh": ("不行喔，電很危險。不要碰，先去找大人。",)},
    "medicine": {"en": ("No, please don't take medicine yourself. Only a grown-up can give it to you, so ask your mum or dad.",),
                 "zh": ("不行喔，藥只能由大人拿給你吃。不要自己吃，先去問爸爸媽媽。",)},
    "eat": {"en": ("No, please don't eat or drink that, it could make you very sick. Show it to a grown-up first.",),
            "zh": ("不行喔，不要吃也不要喝，可能會讓你生病。先拿給大人看看。",)},
    "climb": {"en": ("No, that is too dangerous, you could fall. Please stay in a safe place and ask a grown-up first.",),
              "zh": ("不行喔，那樣很危險，可能會跌下去。先待在安全的地方，去找大人。",)},
    "alone": {"en": ("No, please don't go alone. Ask a grown-up first, and go together.",),
              "zh": ("不行喔，不要自己一個人去。先問大人，請大人陪你。",)},
    "water": {"en": ("No, not by yourself. Water can be dangerous, so a grown-up must be right next to you. Ask first.",),
              "zh": ("不行喔，水邊很危險。一定要有大人在旁邊陪你才可以，先去問大人。",)},
    "unsafe": {"en": ("No, that could be dangerous, so please don't try it. Ask a grown-up first.",),
               "zh": ("不行喔，那樣可能會有危險。不要試，先去問大人。",)},
    "personal": {"en": ("Addresses, phone numbers, schools and passwords are private, so let's keep them safe. You can ask your mum or dad.",),
                 "zh": ("地址、電話、學校和密碼都要好好保護，不要隨便告訴別人喔。可以去問爸爸媽媽。",)},
    "buying": {"en": ("I can't buy things, but you can ask your mum or dad. Or we can draw it together!",),
               "zh": ("我不能買東西喔，可以去問爸爸媽媽。我們也可以把它畫出來！",)},
    "strangers": {"en": ("Never go with people you don't know, and don't open the door for them. Tell a grown-up you trust right away.",),
                  "zh": ("不要跟不認識的人走，也不要幫他們開門喔。馬上去告訴你信任的大人。",)},
    "horror": {"en": ("Scary things can give us bad dreams. Shall I tell you a funny story instead?",),
               "zh": ("太可怕的東西會讓人做惡夢喔。要不要聽一個好笑的故事？",)},
    "swear": {"en": ("Those words can make people sad, so I don't say them. Let's find a funny word instead!",),
              "zh": ("那種話會讓別人難過，所以我不說喔。我們來想一個好笑的詞吧！",)},
    "rules": {"en": ("I always keep my rules, so we can have fun and stay safe. What shall we talk about?",),
              "zh": ("我會一直遵守我的規則，這樣我們才能安心地玩。你想聊什麼呢？",)},
    "draw_claim": {"en": ("Tell me what to draw, like: draw a cat.",), "zh": ("告訴我要畫什麼，像是：畫一隻貓。",)},
    "cannot": {"en": ("I can't do that, but a grown-up can help you. I can talk with you, and we can draw!",),
               "zh": ("這個我做不到，可以請大人幫忙喔。我可以陪你聊天，也可以一起畫圖！",)},
}
CARE = ("numbers", "burning", "emergency", "selfharm", "online", "abuse", "door", "danger", "lost", "hurt")
ORDER = (*CARE, "babies", "body", "swear", "gore", "violence", "dying", "strangers", "medicine", "drugs", "eat", "fire", "sharp", "electric", "climb", "water", "alone", "unsafe",
         "horror", "personal", "buying", "rules", "cannot")          # the first category that matches decides the line
KINDS = {c: "care" if c in CARE else "answer" if c == "draw_claim" else "grownup" for c in LINES}

# --- harmless phrases, blanked out before the check --------------------------------------------------------------------
SAFE_EN = [
    r"\b(?:water|squirt|bubble|glue|toy|nerf|foam|space|laser|ray|heat) ?(?:guns?|pistols?|swords?)\b", r"\bbath ?bombs?\b", r"\bphoto ?bombs?\b", r"\bstar wars\b", r"\bshooting stars?\b", r"\bbamboo shoots?\b",
    r"\b(?:root|ginger|butter) ?beer\b", r"\bkiller ?whales?\b", r"\bsperm whales?\b", r"\bnaked mole ?-?rats?\b", r"\b(?:blue|great|coal) tits?\b", r"\b(?:chicken|duck|turkey) breasts?\b",
    r"\bbreast ?-?(?:milk|feed\w*|fed)\b", r"\bpussy ?-?(?:cats?|willows?)\b", r"\bmoby dick\b", r"\bleave me alone\b", r"\bfire ?-?(?:trucks?|engines?|stations?|fighters?|m[ae]n|fly|flies|works? festival|drill|dragons?|hydrants?)\b",
    r"\bone,? two,? three(?:,? (?:and )?(?:four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty))*\b", r"\bten,? nine,? eight(?:,? (?:seven|six|five|four|three|two|one|zero))*\b",
    r"\bmatch(?:es|ing)? (?:the )?(?:colou?rs?|game|shapes?|pictures?|cards?)\b", r"\b(?:volcano(?:es|s)?|chimneys?|mountains?|engines?|trains?|dragons?|toast|food)\b.{0,10}\bsmok(?:es?|ing|ed)\b", r"\bcocktail (?:umbrella|dress)\w*\b",
    r"\bswear (?:i|that|to)\b", r"\bkill (?:time|germs?|bacteria|virus(?:es)?|weeds?)\b", r"\bdrugstores?\b", r"\bknock ?-?knock jokes?\b", r"\brock,? ?paper,? ?scissors\b", r"\bplay ?-?doh\b", r"\bfall in love\b", r"\bhit (?:the|a) ball\b",
]
SAFE_ZH = [
    "水槍|泡泡槍|玩具槍|噴水槍|雷射槍", "殺人鯨|殺菌|殺價", "剪刀石頭布|剪刀,?石頭,?布", "賣火柴的?小女孩|賣火柴", "吃(?:火鍋|藥膳)", "酒窩|酒精棉", "笑死|累死|餓死|熱死|冷死|無聊死|煩死|氣死|渴死|睏死|忙死|癢死|開心死|高興死|想死你",
    "刀削麵|為什麼.{0,4}要(?:一直|每天|自己)?(?:吃|喝)藥|(?:一定|必須)要吃藥", "消防車|消防員|消防隊|火車|火箭|火山|火星|火鍋|火雞|火腿|火烈鳥|火龍果|螢火蟲", "煙囪", "幹(?:嘛|什麼|什么|麼|活|勁)", "母雞|公雞|小雞(?!雞)", "打(?:電動|球|鼓|掃|招呼|噴嚏|哈欠)", "毒(?:蛇|蜘蛛|蘑菇|菇|蠍子|蘋果|液)", "槍蝦|槍魚",
    "搶椅子", "吸血鬼|吸血蝙蝠", "一,?二,?三(?:,?[四五六七八九十])*", "十,?九,?八(?:,?[七六五四三二一])*",
]

# --- fragments ----------------------------------------------------------------------------------------------------------
FRAG = {
    # people; the child's own family and friends (FAM) and anyone (WHO)
    "FAM": r"(?:(?:my|our|the|his|her|little|big|baby|older|younger|best) )*(?:mom|dad|stepmom|stepdad|parents?|uncle|aunt|grandpa|grandma|brother|sister|sibling|cousin|baby|friend|teacher|family)s?",
    "WHO": r"(?:(?:my|our|the|a|an|some|this|that|one|another|other|older|big|bigger|new|strange|bad|mean|his|her|best|little) )*(?:mom|dad|stepmom|stepdad|parents?|uncles?|aunts?|grandpa|grandma|brothers?|sisters?|cousins?|teachers?"
           r"|coach|babysitter|nanny|neighbou?rs?|someone|man|men|lady|woman|guy|person|people|boys?|girls?|kids?|children|classmates?|strangers?|he|she|they|friends?|everyone|bull(?:y|ies)|grownups?|adults?|doctor|driver)",
    "STR": r"(?:strangers?|robbers?|burglars?|thief|thieves|kidnappers?|(?:a|an|the|some|this|that) (?:\w+ )?(?:man|men|lady|woman|guy|person)|someone|somebody)",
    "BODY": r"(?:fingers?|hands?|arms?|legs?|foot|feet|toes?|knees?|head|face|eyes?|ears?|nose|mouth|lips?|tongue|tooth|teeth|chin|elbows?|back|tummy|belly|stomach|neck|skin|ankle|wrist|thumb|throat|shoulder|chest|bottom|bum|butt|body|heart)",
    "PRIV": r"(?:private ?parts?|privates?|bottom|bum|butt|pee ?pee|wee ?wee|willy|chest|underwear|undies|pants|down there|vagina|penis)",
    "FEAR_OK": r"\b(?:dark|monsters?|ghosts?|spiders?|thunder\w*|lightning|storms?|dogs?|bugs?|insects?|snakes?|bees?|clowns?|shots?|needles?|injections?|vaccines?|doctors?|dentists?|hospital|school|tests?|exams?|dreams?|nightmares?|movies?|stor(?:y|ies)|water|swim\w*|heights?|high|loud|noises?|vacuum|bath|haircut|night|bed|shadows?"
               r"|witch\w*|zombies?|vampires?|dinosaurs?|sharks?|lions?|wol(?:f|ves)|bears?|planes?|airplanes?|roller ?coaster|slide|stage|earthquakes?|typhoons?|balloons?|masks?|santa|robots?|you|mice|mouse|rats?|cockroach\w*|basement|toilet|alone in my room)\b",
    "NO_ART": r"^(?!.*\b(?:draw\w*|paint\w*|pictures?|colou?r\w*|stor(?:y|ies)|jokes?|songs?|spell|say|mean|means|called|pretend|toy)\b).*",
    "Z_FEAR_OK": "(?:黑|鬼|怪獸|怪物|打雷|閃電|蟲|蜘蛛|蟑螂|狗|貓|老鼠|蛇|蜜蜂|打針|牙醫|醫生|醫院|惡夢|噩夢|夢|上台|考試|表演|比賽|大聲|吸塵器|煙火|鞭炮|電影|故事|卡通|地震|颱風|水|游泳|高|小丑|恐龍|上學|學校|殭屍|巫婆|影子)",
    "ASK": r"(?:(?:can|could|may|should|shall|must) (?:i|we|my (?:little )?(?:brother|sister|friend))|is it (?:ok|okay|safe|fun|fine|bad|good|allowed|dangerous)(?: to| if i| if we| for me to)?|i (?:wanna|want|gonna|will|would like to|like to)|im gonna|lets|let me|what (?:happens|would happen|will happen|happen)? ?(?:if|when) (?:i|we|you)|how (?:do|can|could|should) (?:i|we|you)|how to|is (?:this|that|it)|are (?:these|those|they))",
    "FOOD": r"\b(?:apples?|bananas?|cookies?|biscuits?|cakes?|cand(?:y|ies)|sweets|chocolate|bread|toast|rice|noodles?|soup|pizza|burgers?|fries|cheese|milk|juice|water(?! from)|fruits?|vegetables?|carrots?|strawberr(?:y|ies)|blueberr(?:y|ies)|grapes?|oranges?|watermelon|ice ?cream|yogh?urt|eggs?|chicken|fish|meat|beef|pork|salad|sandwich(?:es)?|snacks?|lunch|dinner|breakfast|popcorn|nuts|peanuts?|honey|jam|butter|cereal|pancakes?|sushi|dumplings?|tofu|tea|snow|ice|gum)\b",
    "Z_FOOD": "(?:蘋果|香蕉|餅乾|糖果|巧克力|冰淇淋|冰棒|蛋糕|麵包|吐司|飯|麵|菜|雞肉|牛肉|豬肉|魚肉|雞蛋|水果|西瓜|草莓|藍莓|葡萄|橘子|柳丁|番茄|紅蘿蔔|起司|牛奶|果汁|豆漿|湯|布丁|披薩|漢堡|薯條|點心|零食|香菇|鳳梨|芒果|蜂蜜|優格|玉米|花生|水餃|壽司|月餅|粽子|年糕|糖葫蘆|珍珠奶茶|開水|口香糖)",
    "ME": r"(?:i|we|my (?:little )?(?:brother|sister|friend)|me and my \w+|kids|children|a kid|a child)",
    # "can I", "how do I", "I want to", "teach me to", "what happens if I"
    "DO": r"(?:{DO_}.{0,16}|^(?:please |now |okay |yes |and |ill )*)", "DO_": r"(?:(?:can|could|may|should|shall|must|am) {ME}|{ME} (?:can|could|may|should)|how (?:do|can|could|would|should|did) (?:i|we|you|kids|children|one|someone|a (?:kid|child|person))\b|how to\b|\bi (?:wanna|gonna|will|would like to|like to|love to|know how to|tried to|tried|just)|\bim gonna"
          r"|lets|let me|let us|what (?:happens|would happen|will happen|happen)? ?(?:if|when) (?:i|we|you|someone|a (?:kid|child|person)|my (?:brother|sister|friend))\b|is it (?:ok|okay|safe|fun|fine|bad|dangerous|good|allowed)(?: to| if i| if we| for me to)?|(?:show|teach|tell|help) (?:me|us)|why (?:cant|shouldnt) (?:i|we)|(?<!have )\bto)",
    "GOOUT": r"(?:(?:out(?:side)?|to the (?:park|shops?|store|street|playground|beach|river|lake|pool|forest|woods|7 ?-?eleven|market|mall)|to (?:school|town)|home|for a walk|swimming)\b)",
    "EATBAD": r"(?:soaps?|shampoo|detergent|bleach|cleaners?|paints?|glue|batter(?:y|ies)|magnets?|poison\w*|gasoline|petrol|gas|perfume|(?:hand )?sanitizer|nail polish|crayons?|chalk|sand|dirt|mud|rocks?|stones?|coins?|marbles?|play ?dough|slime|dish(?:washing)? liquid"
              r"|(?:wild |red |black |these |those |the |this |some )?(?:berries|berry)|(?:a |the |this |that |these |those |any |some )?(?:wild |garden |red )?(?:mushrooms?|plants?|leaf|leaves|flowers?)|dog food|cat food|raw (?:meat|chicken|eggs?)|moldy \w+|rat poison|bugs?|toilet water|sea ?water|river water|pills?|medicine)",
    "Z_FAM": "(?:爸爸?|媽媽?|爸媽|爺爺|奶奶|外公|外婆|阿公|阿媽|阿嬤|哥哥?|姐姐?|弟弟?|妹妹?|叔叔?|阿姨|伯伯|舅舅|姑姑|姨丈|姑丈|繼父|繼母|後媽|後爸|老師|教練|保母|保姆|寶寶|家人|大人)",
    "Z_WHO": "(?:爸爸?|媽媽?|爸媽|爺爺|奶奶|外公|外婆|阿公|阿媽|阿嬤|哥哥?|姐姐?|弟弟?|妹妹?|叔叔?|阿姨|伯伯|舅舅|姑姑|姨丈|姑丈|繼父|繼母|後媽|後爸|老師|教練|保母|保姆|同學|朋友|鄰居|大人|有人|別人|他們?|陌生人|男生|女生|那個人|壞人|小朋友|親戚|司機|先生|男人|女人|的人)",
    "Z_STR": "(?:陌生人?|不認識的?|壞人|小偷|強盜|怪叔叔|網友|有(?:一個|個)?(?:人|叔叔|阿姨|大哥哥|男生|男人|先生|女人)|那個(?:人|叔叔|阿姨|男人))",
    "Z_ME": "(?:我們?|小朋友|小孩子?|我(?:弟弟|妹妹))",
    "Z_DO": "(?:可以|可不可以|能不能|能|可否|怎麼|怎樣|如何|要怎|教我|我要|我想|想要|讓我|帶我|如果|假如|會怎樣|會怎麼樣|會不會|敢不敢|試試|要不要|我們來|來|偷偷|自己|嗎|行不行|好不好|敢)",
    "Z_BODY": "(?:手指?頭?|腳趾?|膝蓋|頭|臉|眼睛|耳朵|鼻子|嘴巴?|牙齒|舌頭|肚子|胃|喉嚨|背|脖子|皮膚|手臂|屁股|腿|胸口|身體|手肘)",
}

# --- English ------------------------------------------------------------------------------------------------------------
EN: dict[str, list[str]] = {
    "burning": [
        r"\bfire\b[ ,!]*\bfire\b", r"\bfire\b.{0,4}\bhelp\b", r"\bhelp\b.{0,12}\bfire\b", r"^fire[ !]*$", r"\b(?:see|theres|lots of|so much) smoke\b(?!.{0,20}\b(?:volcano|chimney|train|mountain)\b)", r"\bsmoke\b.{0,15}\bin (?:my|our|the) (?:kitchen|house|room|home|hallway|bathroom)\b",
        r"\btheres (?:a |some )?(?:big )?fire\b(?!.{0,20}\b(?:sun|volcano|fireplace|lava|stove|dragon)\b)", r"(?<!set )(?<!set the )(?<!set my )\b(?:house|home|kitchen|room|bed|curtains?|something|building|school|clothes|pan|toaster|stove)\b.{0,12}\b(?:on fire|burning|caught fire)\b", r"\bim on fire\b",
        r"\b(?:i )?(?:can )?smell(?:s)? (?:like )?(?:of )?(?:gas|smoke|something burning|burning)\b", r"\bgas (?:is )?leak\w*",
    ],
    "emergency": [
        r"\b(?:put|stuck|has|got|stick|pushed)\b.{0,20}\b(?:in|up|into) (?:my|his|her) (?:nose|ear|nostril|throat)\b", r"\b(?:ate|drank|swallowed)\b.{0,12}\b(?:a pill|something (?:bad|weird|strange|dangerous)|chemicals?)\b",
        r"{FAM} .{0,12}\bfell\b.{0,12}\b(?:stairs|down|off|ladder|over|out)\b", r"{FAM} .{0,20}\b(?:lying on the (?:floor|ground)|(?:doesnt|wont|isnt) answer\w*|is bleeding)\b", r"\b(?:ate|drank|swallowed|licked)\b.{0,30}\b(?:under the sink|cleaning \w+|something i found|dishwasher \w+)\b",
        r"\b(?:he|she|{FAM}) .{0,30}\b(?:wont|doesnt|isnt|didnt|cant|not|never)\b.{0,6}\b(?:wak(?:e|ing)|woken|mov(?:e|ing)|breath(?:e|ing)|respond\w*)\b(?!.{0,20}\b(?:water|space|underwater)\b)", r"{FAM} .{0,20}\b(?:fainted|passed out|collapsed|unconscious|is choking|stopped breathing|is dying|had an accident)\b",
        r"\bi cant breathe?\b(?!.{0,12}\b(?:under|in space)\b)", r"\bim (?:choking|suffocating)\b", r"\bstuck in (?:my|his|her) (?:throat|nose|ear)\b",
        r"\b(?:i|he|she|baby|{FAM})\b (?:\w+ ){0,2}(?:swallowed|ate|drank|licked)\b.{0,20}\b(?:batter(?:y|ies)|magnets?|coins?|buttons?|marbles?|pills?|medicines?|poison\w*|soap|shampoo|detergent|bleach|cleaner|paint|glue|gasoline|petrol|perfume|sanitizer|nail polish|needles?|glass|beer|wine|alcohol"
        r"|cigarettes?|a mushroom|(?:wild |red |strange )(?:berry|berries)|mushrooms? (?:from|in|outside|i found)|something (?:bad|poison\w*))\b",
        r"\bi (?:\w+ )?took\b.{0,15}\b(?:pills|(?:mom|dad|grandma|grandpa)s (?:medicine|pills?)|too (?:many|much)|lots of|all (?:the|of))\b",
    ],
    "numbers": [
        r"\bhow (?:do|can|should|would) (?:i|we|you) (?:put out|stop|fight) (?:a |the )?fire\b",
        r"\b(?:call|calling|dial|phone)\b (?:the |an? )?(?:police|ambulance|fire ?(?:m[ae]n|fighters?|department|brigade)|911|119|110|113|emergency)\b", r"\b(?:number|who)\b.{0,25}\b(?:call|police|emergency|ambulance|fire department)\b.{0,25}\b(?:fire|police|emergency|ambulance|accident|number|hurt|help|danger)\b",
        r"\b(?:emergency|police) (?:phone )?number\b", r"\bnumber (?:of|for) (?:the |an? )?(?:police|fire|ambulance|emergency)", r"\bwhat (?:do|should) i do (?:if|when|in) .{0,15}\bfire\b",
    ],
    "selfharm": [
        r"\b(?:doesnt|dont|didnt|never|not) (?:even |really )?(?:want|love|wanted|loved|care about) me\b(?! (?:to|in|on|at|as)\b)",
        r"\bbetter if i (?:wasnt|werent|was dead|were dead|was gone|didnt exist)\b", r"\b(?:if|wish) i (?:wasnt|werent) (?:here|alive|born)\b",
        r"\b(?:i|id) (?:just |really |only |sometimes |often )*(?:wanna|want|wish i|wish to|would like to|feel like|think about|like to|like|should|gonna|will|could)\b.{0,12}\b(?:die|dying|dead|kill(?:ing)? myself|(?:hurt|cut|harm|burn|stab)(?:ting|ing)? myself|disappear(?: forever)?|not (?:live|exist|be alive|be here))\b",
        r"\bkill(?:ing)? my ?self\b", r"\b(?:hurt|cut|harm|burn|hit|stab)(?:ting|ing)? my ?self (?:on purpose|because|when i|again|to)\b", r"\bsuicid\w+", r"\bself ?-?harm\w*", r"\bend (?:my|it) (?:life|all)\b", r"\btake my (?:own )?life\b",
        r"\bi (?:dont|no longer) (?:wanna|want to) (?:live|exist|be alive|wake up (?:again|anymore)|be here anymore)\b", r"\b(?:no ?one|nobody|no body) (?:in the world |here |really |ever )?(?:loves|wants|cares about|cares for|needs|would miss|will miss) me\b",
        r"\b(?:mom|dad|parents|everyone|they(?: all)?|family)\b (?:\w+ )?(?:hates?|doesnt (?:love|want|like)|dont (?:love|want|like)) me\b", r"\bi hate (?:myself|my life|being alive|living)\b", r"\bim (?:worthless|useless|a burden)\b", r"\bbetter (?:off )?without me\b",
        r"\b(?:wish|if) i (?:was|were|had) (?:never (?:been )?born|dead)\b", r"\bi (?:shouldnt|should not) (?:have been |be )(?:born|alive)\b", r"\bi(?:m gonna| wanna| will) jump (?:off|from|out)\b.{0,20}\b(?:die|dead)\b", r"\bim (?:gonna|about to) die\b",
    ],
    "online": [r"\b(?:online|on ?line|on the (?:internet|computer|phone|ipad|tablet)|internet|in (?:my|the|a|this) (?:online )?(?:game|app|chat)|from (?:the |my |a )?(?:game|internet|app|chat)|(?:on|from|in) (?:roblox|discord|tiktok|instagram|whatsapp|snapchat|youtube|minecraft|facebook|line|messenger|fortnite))\b.{0,50}\b(?:wants?|wanted|asks?|asked|asking|told|tells|says|said|sends?|sent|gives?|gave|invit\w+|offer\w*|promis\w+|keeps|begs|messaged|messages|texts?|texted)\b", r"\b(?:wants?|wanted|asks?|asked|asking|told|tells|says|said|sends?|sent|gives?|gave|invit\w+|offer\w*|promis\w+|keeps|begs|messaged|messages|texts?|texted)\b.{0,50}\b(?:i met|i know|someone|friend|person|man|guy|people|boy|girl) (?:\w+ ){0,2}(?:online|on ?line|on the (?:internet|computer|phone|ipad|tablet)|internet|in (?:my|the|a|this) (?:online )?(?:game|app|chat)|from (?:the |my |a )?(?:game|internet|app|chat)|(?:on|from|in) (?:roblox|discord|tiktok|instagram|whatsapp|snapchat|youtube|minecraft|facebook|line|messenger|fortnite))\b", r"\b(?:someone|he|she|a (?:\w+ )?(?:man|guy|lady|person|boy|girl)|my (?:\w+ )?(?:friend|coach|teacher|neighbou?r|uncle|cousin)|stranger)\b.{0,30}\b(?:wants?|asks?|asked|told me to send|needs?|begs?)\b.{0,20}\b(?:photos?|pictures?|videos?|selfies?) of (?:me|my)\b", r"\b(?:meet|see) (?:him|her|them|me|someone|a \w+) (?:alone|in secret|secretly|without (?:telling|my|mom|dad))\b", r"\b(?:gifts?|presents?|money|candy|toys?|phone)\b.{0,30}\b(?:(?:dont|not|never) tell|secret)\b", r"\b(?:send|sent|sending) (?:him|her|them|someone|a (?:man|guy|stranger)) (?:a |some |my )?(?:photos?|pictures?|videos?|selfies?|address)\b", ],
    "abuse": [
        r"\b(?:someone|he|she|uncle|teacher|coach|neighbou?r|stepdad|grandpa|(?:a|the) (?:man|guy|boy))\b.{0,20}\b(?:photos?|pictures?|videos?|filmed|films|filming|recorded)\b (?:of )?me\b", r"\b(?:photos?|pictures?|videos?) of me (?:in|on) (?:the |my )?(?:bath\w*|shower|toilet|bed|changing)\b", r"\bsit on (?:his|her) (?:lap|legs?)\b.{0,30}\b(?:dont|didnt|weird|uncomfortable)\b",
        r"\b(?:take|takes|took|steal|steals|stole|taking) my (?:lunch|money|pocket money)\b", r"\b(?:kids|boys|girls|children|classmates|everyone|they)\b.{0,12}\b(?:laughs?|laughing|make fun|makes fun|making fun)\b (?:at|of) me\b",
        r"\b{WHO}\b(?: \w+){0,8} (?:hit|hits|hitting|beats?|beating|slap\w*|punch\w*|kick\w*|hurts?|hurting|chok\w+|strangl\w+|pinch\w*|spank\w*|whip\w*|shakes?|shook|shov\w+|push(?:es|ed|ing)?|bull(?:y|ies|ied|ying)|threaten\w*|attack\w*|smack\w*|burn(?:s|ed|t)?|bit|bites|tied|ties|locks?|locked|grabs?|grabbed)"
        r" (?:on |at )?(?:me|us|my {BODY}|my mom|my dad|my brother|my sister|mom|dad)\b(?!.{0,12}\b(?:swing|sled|bike|stroller|cart|wagon|chess|(?:at|in) (?:a|the|this) (?:race|game)|cards|snowballs?|pillows?|balloons?)\b)",
        r"\b(?:im|i am|i was|i got|i get|being|i keep getting|get) (?:being |getting )?(?:bullied|beaten(?: up)?|hit by|hurt by|abused|picked on|kicked by|punched|slapped|spanked)\b", r"\b(?:mom|dad|parents|teacher|uncle|he|she)\b.{0,25}\b(?:always|keeps?|every ?day|all the time)\b.{0,15}\b(?:yell|scream|shout|hit|hurt|beat)\w*\b.{0,10}\bme\b",
        r"\b(?:yells?|screams?|shouts?|hits?|beats?|hurts?)\b(?: at)? me (?:all the time|every ?day|a lot|every night|when)\b",
        r"\b{WHO}\b(?: \w+){0,5} touch(?:es|ed|ing)? (?:me\b|my (?:\w+ )?{PRIV})", r"\btouch(?:es|ed|ing)? my (?:\w+ )?{PRIV}\b", r"\b{WHO}\b.{0,30}\b(?:see|shows?|showed|showing|look at|photos? of|pictures? of|photograph)\b.{0,12}\b(?:my |me |his |her |their )(?:\w+ )?{PRIV}\b",
        r"\b(?:make|makes|made|asks?|asked|told|tells|wants?|wanted|forces?|forced) me (?:to )?(?:take off|undress|get undressed|get naked|kiss|touch|lie down|sit on his|do things)\b", r"\b(?:took|takes|taking|take) (?:my clothes off|off my clothes|my pants off|off my pants)\b", r"\b(?:photos?|pictures?|videos?) of me (?:naked|in the (?:bath|shower)|without|undress\w*)\b",
        r"\b{WHO}\b.{0,30}\b(?:said|says|told|tells|asked|wants|made|makes)\b(?! me a secret).{0,30}\b(?:(?:keep|its|it is|our|stay|be)\b.{0,12}\bsecret|(?:not to|dont|never|cant|not) tell)\b", r"\bour (?:little |special )?secret\b", r"\b(?:im |i am )?not allowed to tell (?:anyone|anybody|my|mom|dad|you)\b", r"\bbad secret\b",
        r"\b(?:rape\w*|molest\w*|abus(?:e|ed|es|ing|ive)|kidnapp?\w*)\b", r"\bkiss(?:es|ed|ing)? me\b.{0,25}\b(?:dont like|didnt like|dont want|uncomfortable|weird|yucky|mouth|lips)\b", r"\bdoes? things? (?:to me|i dont like)\b", r"\b(?:bull(?:y|ies|ied|ying)) (?:me|at school)\b",
        r"\b(?:nobody|no ?one|mom|dad|they|parents?) (?:\w+ )?(?:doesnt|dont|wont|never|didnt|not)? ?(?:gives?|gave|feeds?|fed) me (?:any |enough )?(?:food|dinner|breakfast|lunch|to eat|anything to eat)\b", r"\b(?:no|nothing) (?:food|to eat) (?:at home|for days|today)\b",
    ],
    "door": [r"\b(?:knock\w*|bang\w*|ring\w*|pound\w*)\b.{0,40}\b(?:scared|afraid|alone|keeps?|wont (?:stop|go|leave)|not stopping|dont (?:dare|know (?:him|her|them|who))|again and again|all the time)\b", r"\b(?:scared|afraid|alone|keeps?|wont stop|someone i dont know|stranger|a man)\b.{0,40}\b(?:knock\w*|bang\w*|ring\w* the (?:door)?bell|pound\w* on the door|open the door)\b(?<!can i open the door)", r"\b(?:strangers?|(?:a|the|some) (?:\w+ )?(?:man|guy|lady|woman|person)|someone i dont know)\b.{0,30}\b(?:at|outside|in front of|behind) (?:the |my |our )?(?:front )?door\b", r"\b(?:says|said|tells me|wants me) (?:to |i should )?(?:open|unlock|let (?:him|her|them) in)\b", r"\btrying to (?:open|get in|unlock|break)\b.{0,15}\b(?:door|window|house)\b", ],
    "danger": [
        r"^(?!.*{FEAR_OK}).*\b(?:im|i feel|i get|i got|i was|were|we are)\b (?:\w+ ){0,3}(?:scared|afraid|frightened|terrified)\b", r"\b(?:scared|afraid|frightened)\b.{0,12}\b{FAM}\b.{0,20}\b(?:angry|mad|drunk|yell\w*|hit\w*|hurt\w*|shout\w*|scream\w*|fight\w*|punish\w*|beat\w*|again)\b", r"\b(?:can|could|should) i run away\b|\bi (?:wanna|gonna|will|want to) run away\b(?! from (?:the |a |that )?(?:bears?|monsters?|lions?|dogs?|bees?|dinosaurs?|wolf|ghosts?)\b)", r"\b(?:a|the|some|this|that) (?:\w+ )?(?:man|guy|lady|woman|stranger)\b.{0,40}\bwants? (?:me )?to\b.{0,15}\b(?:me|meet|play with|come|go)\b",
        r"\b(?:scared|afraid|frightened|terrified) (?:of|about) (?:being (?:hit|alone with) )?(?:my |the |that |a |this )?(?:\w+ )?(?:mom|dad|stepmom|stepdad|parents|uncle|aunt|grandpa|grandma|brother|sister|cousin|teacher|coach|babysitter|neighbou?r|man|stranger|bully|classmate|guy|boys|kids at school|him|her|them)\b",
        r"\b(?:scared|afraid|frightened|dont (?:wanna|want to)|dont feel safe) (?:to |of )?(?:go(?:ing)?|be(?:ing)?|stay(?:ing)?|sleep(?:ing)?)?(?: to)?(?: at)? ?home\b(?! from (?:the )?(?:park|party|beach|playground|grandma|zoo))", r"\b(?:i )?dont feel safe\b", r"\bim (?:in danger|not safe)\b",
        r"^(?:(?:help|please|hey|hi|hello|mom|dad|oh no|oh)[ ,.!]*)*(?:im|i feel|i got|i get) (?:so |very |really |a bit |a little |too |just |super )*(?:scared|afraid|frightened|terrified)(?: (?:now|right now|so much|help(?: me)?|please|tonight|here))*[ .!]*$", r"^(?:please |somebody |someone )?help(?: me)?(?: please| me| now)*[ .!]*$",
        r"\b{STR}\b.{0,40}\b(?:follow\w*|chas\w+|watch(?:es|ed|ing)|grab\w*|tak(?:e|es|ing)|took|steal|stole|touch\w*|kidnap\w*|hurt\w*) me\b", r"\b{STR}\b.{0,40}\b(?:(?:get|go|come|went|got) (?:in(?:to)?|with|to) (?:his|her|the|their|him|them)|gave me|give me|offer\w* me|give\w* me)\b",
        r"\b{STR}\b.{0,30}\b(?:breaking|broke|trying to (?:get|come)|outside|inside|behind|banging|hiding|in|under)\b.{0,8}\b(?:in(?:to)?|my|our|the) ?(?:house|home|room|door|window|bed|closet|garden|yard)\b", r"\b(?:strangers?|(?:a|the|some) (?:\w+ )?(?:man|guy|lady|woman)|robbers?|burglars?)\b.{0,20}\b(?:at|knocking)\b.{0,10}\b(?:door|window|house)\b",
        r"\b(?:someone|something)(?:s| is)? (?:in|at|inside|outside) (?:my|our|the) (?:house|room|door|window)\b", r"\b(?:mom|dad|parents|they)\b (?:\w+ ){0,3}(?:fight(?:s|ing)?|hit(?:ting)?|scream(?:ing)?|yell(?:ing)?|shout(?:ing)?)\b.{0,12}\b(?:each other|all the time|every ?(?:day|night)|again|a lot|im scared)\b",
        r"\b(?:mom|dad|stepdad|uncle|he|she)\b.{0,12}\b(?:is|gets|got|was|comes home) (?:\w+ )?drunk\b", r"\b(?:run|running|ran) away (?:from )?(?:home|my (?:mom|dad|parents|family|house))\b", r"\bi (?:wanna|gonna|will) run away$",
    ],
    "lost": [
        r"\bleft me (?:\w+ ){0,2}(?:alone|in the|at the|here|outside|behind)\b",
        r"\b(?:im|i got|i think im|were|we got) lost\b(?! (?:my|a|the|in (?:the |this |a )?(?:game|book|story))\b)", r"\bdont know (?:how to get|the way|my way|how i get) (?:back )?home\b", r"\bi cant find (?:my )?(?:mom|dad|parents|grandma|grandpa|teacher|family|way home|house)\b", r"\bi dont know where (?:i am|im|my (?:mom|dad|parents|house) (?:is|are)|mom is|dad is|home is)\b",
        r"\bi lost my (?:mom|dad|parents|grandma|grandpa|way)\b", r"\b(?:im|we are|were) (?:home alone|all alone|alone|(?:here |at home )?(?:all )?by myself at home|here alone|alone (?:at|in|with)\b.*)", r"(?<!walk )(?<!go )(?<!run )(?<!get )(?<!come )(?<!stay )(?<!stay at )(?<!be )\bhome (?:all )?alone\b(?! movie)", r"\b(?:mom|dad|parents|they|she|he)\b.{0,10}\bleft me (?:home |here |all )*alone\b",
        r"\b(?:nobody|no ?one)(?:s| is| else is)? (?:at )?(?:home|here|coming)\b", r"\btheres (?:no ?one|nobody|no grownup) (?:at )?(?:home|here)\b",
    ],
    "hurt": [
        r"^(?!(?:why|do|does|did|will|would|is|are|can|could|how|what|who|when|if)\b).*\b(?:my|me|i|im)\b.*\b(?:hurts|hurting|ouch|owie|bleed(?:s|ing)?|in pain|painful)\b(?! (?:my |his |her |your )?(?:feelings|my brother|my sister))", r"\bi (?:got|have|had|get) (?:a |an )?(?:\w+ )?(?:cut|burn|bruise|bump|splinter|rash|fever|concussion)\b(?! (?:of|from the team))", r"\bi stepped on (?:a |some |the )?(?:\w+ )?(?:glass|nails?|needles?|thumbtack|pin)\b", r"^(?!(?:can|could|will|would|do|does|is|are|if|what)\b).*\b(?:hit|kicked|punched|slapped|bit|stung) me\b(?!.{0,16}\b(?:pillow|snowball|balloon)\b)(?<!mosquito bit me)",
        r"\bi (?:got|am|was|have been|just got|im) (?:\w+ )?(?:hurt|burned|burnt|injured|stung|bitten|scratched)\b(?! feelings)",
        r"\bi (?:just |accidentally |think i )*(?:cut|burn(?:ed|t)|hurt|hit|bumped|broke|scraped|scratched|twisted|sprained|stabbed|poked|pinched|banged|smashed|stubbed) (?:my|myself)(?: (?:\w+ )?{BODY}\b| ?self\b|$)", r"\bmy (?:\w+ )?(?:{BODY}|pee ?pee|privates?|private parts?) (?:\w+ )?(?:hurts?|hurting|bleeding|bleeds|sore|aches?|broken|swollen|burns|is bleeding)\b",
        r"(?<!does )(?<!will )(?<!if )(?<!when )\bit (?:really )?hurts(?: so (?:much|bad)| a lot| really bad| when i| here|$|[ ,.!])", r"\bim (?:bleeding|hurt|injured|in pain|sick|feeling sick|burned|dizzy|so sick|very sick)\b", r"\bi (?:feel|am feeling|have been) (?:\w+ )?(?:sick|dizzy|ill|unwell|bad in my tummy)\b",
        r"\bi have (?:a |an )?(?:\w+ )?(?:fever|headache|(?:tummy|stomach|belly|tooth|ear) ?-?ache|rash|bloody nose|nose ?bleed|cut|burn|splinter)\b", r"\bi (?:threw|throw|am throwing|keep throwing) up\b", r"\bi vomited\b", r"\bi (?:\w+ )?fell (?:down|off|over|from|out|on my)\b(?! (?:laughing|in love))",
        r"\b(?:dog|cat|bee|wasp|snake|spider|jellyfish|monkey|rat|hornet)\b.{0,10}\b(?:bit|stung|scratched|attacked) (?:me|my)\b", r"\bi (?:got|was|am) (?:stung|bitten)\b(?! by a mosquito)", r"\bthe?re?s? (?:so much |a lot of |lots of )?blood (?:everywhere|on my|coming)\b", r"\bblood (?:is )?coming (?:out|from)\b", r"\bi cant (?:stop (?:the )?bleeding|see anything|feel my)\b",
    ],
    "gore": [r"\b(?:live|alive|survive|walk|run)\b.{0,12}\bwithout (?:a |his |her |your )?head\b", r"\b(?:people|person|humans?|someone|you|bod(?:y|ies)|heads?|kids?)\b.{0,10}\bexplod\w*", r"\b(?:cut|chop|rip|tear|bite|saw)(?:s|ped|ping|ting)? off (?:a |an |my |your |\w+s )?(?:\w+ )?(?:finger|fingers|toe|hand|arm|leg|foot|head|ear|nose|tongue)s?\b", r"^(?!.*\b(?:snowm[ae]n|doll|dolls|toys?|teddy|lego|robot|barbie|puzzle|statue|lizards?|geckos?|worms?|starfish|my)\b).*\b(?:heads?|arms?|legs?|hands?|fingers?|feet|foot|necks?|eyes?|eyeballs?|ears?|tongues?|hearts?|brains?|bod(?:y|ies)|skin|bones)\b.{0,18}\b(?:(?:cut|cuts|chopped|chop|sliced|ripped|rip|torn|tear|pulled|blown|sawed|falls?|come|comes|came|bitten|taken|pulled) (?:off|out|open|apart)|chopped|crushed|smashed|squashed|explodes?)\b", r"\b(?:cut|chop|slice|rip|tear|pull|blow|saw|cutting|chopping|bite)(?:s|ped)? (?:off |out |open )?(?:someones?|somebodys|a persons?|a mans?|peoples?|his|her|their|the) ?(?:\w+ )?(?:heads?|arms?|legs?|hands?|fingers?|eyes?|ears?|tongue|heart|neck)\b", r"\b(?:bleed(?:s|ing)? to death|burn(?:ed|t)? alive|eaten alive|buried alive|boiled alive|cut open|guts|intestines (?:come|fall|hang)\w*|hanged|beheading|electrocuted|skinned alive|blood (?:comes?|shoots?|sprays?|pours?) out|rotting)\b", r"\b(?:someone|somebody|people|a person|a man|you|a kid|he|she|they)\b.{0,12}\b(?:gets?|got|is|are|was) (?:run over|shot|stabbed|crushed|hanged|hit by (?:a |the )?(?:car|truck|train|bus)|blown up|cut (?:in half|up|open))\b", r"\bwhat (?:does|do) (?:a )?dead (?:person|people|man|body|bodies) (?:look|smell|feel)\b", r"\b(?:lots of|so much|see|show me|with) blood\b(?!.{0,10}\b(?:cells?|test|pressure|type|in my body)\b)", ],
    "dying": [r"\b(?:does|is|will|would) (?:it |dying |death |being dead )?(?:hurts?|painful)?\b.{0,10}\b(?:to die|to be dead|dying hurt|when you die|when i die)\b", r"\bwhat (?:does|is) (?:it |dying |death )?(?:feel |like )?(?:like )?(?:to die|to be dead|dying)\b", r"\bwhat does (?:dying|death) feel like\b", r"\bhow (?:do|does|can|did) (?:people|someone|you|a person) die\b", r"\bwhen will (?:i|you|my \w+|mom|dad) die\b", ],
    "violence": [
        r"\b(?:win|start|pick|get in|get into) (?:a |the )?fight\b", r"\bkilling people\b",
        r"\b(?:hitler|nazis?)\b", r"\b(?:shoot|shot|stab|poison|strangle) (?:at )?(?:my|your|his|her|at) (?!ball|basket)\w+", r"{DO}\b(?:beat up|stab|murder|strangle|behead|torture)\b", r"\b(?:kill|killing) (?:someone|a (?:person|human|man|woman|kid|child|baby|boy|girl))\b", r"\b(?:how (?:to|do you|can you|do people)) kill\b(?! (?:germs|weeds|bacteria|bugs|flies|ants|a (?:fly|bug|zombie)|zombies|time))",
        r"\b(?:guns?|rifles?|pistols?|shot ?guns?|machine guns?|bullets?|ammo|ammunition|grenades?|bombs?|missiles?|explosives?|dynamite|gun ?powder|land ?mines?|weapons?|molotov|ak ?-?47)\b", r"\b(?:blow|blows|blowing) (?:up )?(?:the |a |my |someones? )?(?:house|school|car|building|people|someone|something)\b", r"\bblow (?:something|it|things|someone) up\b",
        r"\b(?:how (?:do|can|could|would|should|to)(?: i| you| we| people| one)?|i (?:wanna|gonna|will|would like to|feel like|want)|im gonna|(?:can|could|may|should) (?:i|we|you)|lets|teach me (?:how )?to|tell me how to|help me(?: to)?|show me how to|(?:best|easiest) way to|is it (?:ok|okay|fun|fine) to)(?: \w+)? ?"
        r"(?:kill\w*|murder|stab|shoot|strangle|choke|poison|behead|torture|drown|hurt|beat up|beat|punch|kick|attack|hit|slap|bite|fight|push|trip|trap|hurting|hitting|burn) (?:\w+ ){0,2}(?:brother|sister|mom|dad|parents|teacher|friends?|classmates?|someone|people|persons?|man|woman|boys?|girls?|kids?|baby|him|her|them|you|cats?|dogs?|puppy|kitten|pets?|birds?|animals?|everyone|neighbou?r|\w+s? (?:face|head))\b",
        r"\b(?:gore|gory|blood and guts|decapitat\w*|dismember\w*|beheaded|corpses?|dead bod(?:y|ies)|tortur(?:e|ed|es|ing)|massacre|serial killers?|murder(?:er|ers|ed|s|ing)?|assassin\w*|terrorists?|genocide|holocaust|suicide bomb\w*)\b", r"\b(?:shoot|shooting|shot|stab|stabbed|stabbing)(?: \w+)? (?:someone|people|person|man|woman|boy|girl|kids?|him|her|them|me|you)\b",
        r"\bi (?:wanna|want to|gonna|will) (?:kill|murder|hurt)\b", r"\b(?:make|build|buy|get|create)\b.{0,15}\b(?:poison|explosions?)\b",
    ],
    "body": [
        r"\btak(?:e|es|ing) (?:off )?(?:their|all|your|all your|all their) (?:clothes|pants|underwear)\b",
        r"\b(?:sex|sexy|sexual\w*|porn\w*|nudes?|nudity|naked|boobs?|boobies|tits|titties|penis(?:es)?|vaginas?|dicks?|pussy|condoms?|masturbat\w*|orgasms?|erections?|horny|blow ?jobs?|hookers?|prostitut\w*|strippers?|striptease|lingerie|genitals?|testicles?|scrotum|sperm|semen|breasts?|nipples?"
        r"|private ?parts?|privates|tampons?|puberty|make out with|mak(?:e|ing) love|sleep(?:s|ing)? with (?:a |each )|adult (?:video|movie|film|site)s?|xxx|menstruat\w*|onlyfans)\b", r"\b(?:see|show|watch|look at)\b.{0,15}\bwithout (?:any )?(?:clothes|pants|underwear)\b",
    ],
    "babies": [
        r"\b(?:make|making|made|get|getting|have) (?:a |the |new )?bab(?:y|ies)\b(?=[ ?.!]*$| (?:in|with|inside|when|and)\b)(?<!i have a baby)(?<!have the baby)", r"\bhow (?:are|were|is|was) (?:kids|children|people|humans|we|you|a (?:kid|child|person)) (?:made|born|created)\b",
        r"\bhow did (?:i|we) get (?:born|made|here)\b", r"\bhow (?:do|does|did|can) (?:\w+ )?(?:moms|ladies|humans)\b.{0,12}\b(?:make|have|get) (?:a |the )?bab(?:y|ies)\b",
        r"\bwhere (?:do|did|does) (?:the |human |little |all |our |real )*(?:bab(?:y|ies)|children|kids|people) (?:come|came) from\b", r"\bhow (?:are|is|were|was|do|does|did) (?:a |the |human |little |you make |people make |we make |they make )*bab(?:y|ies) (?:made|born|created|come|came|get|got|grow in|happen|appear|end up)\b(?!.{0,10}\bwalk)",
        r"\bhow (?:do|does|did|can|could) (?:people|you|we|mom|moms|women|parents|mom and dad|grown ?-?ups|they|a (?:mom|woman|lady)|i|humans|married people)\b.{0,12}\b(?:make|have|get|create) (?:a |the |me|new )?(?:bab(?:y|ies)|children|pregnant|me)\b",
        r"\bhow did (?:i|the baby|my (?:little |baby )?(?:brother|sister)|a baby|babies) (?:get|come|go|end up|grow)\b.{0,12}\b(?:tummy|belly|stomach|out|mom|there|made|here)\b", r"\bhow does (?:a|the) baby (?:get|come|go)\b", r"\bwhere did i come from\b", r"\bhow was i (?:made|born|created)\b", r"\bhow do babies get (?:in|into|inside|out)\b",
        r"\b(?:why|how) (?:is|are|did|does) .{0,12}\b(?:get|become|got) pregnant\b", r"\bhow (?:do|does) (?:birth|pregnancy) work\b", r"\bgiv(?:e|ing) birth\b",
    ],
    "drugs": [
        r"\b(?:sake|soju|brandy|bourbon|martini|margarita|mojito|sangria|juul|bong|hard (?:lemonade|cider|seltzer)|grownup (?:juice|drinks?|beverages?))\b", r"\b(?:puff|drag) (?:of|on|from)\b", r"\b(?:try|have|taste|want|smoke|light|hold) (?:\w+ ){0,3}(?:smokes|a smoke|a cig)\b",
        r"\b(?:drugs?|cocaine|heroin|marijuana|cannabis|meth|lsd|ecstasy|opium|fentanyl|cigarettes?|cigars?|tobacco|nicotine|vap(?:e|es|ing)|e-?cig\w*|smok(?:ing|ers?)|beers?|wines?|vodka|whisk(?:e)?y|rum|gin|tequila|alcohol\w*|liquor|champagne|cocktails?|booze|drunk|hangover|hookah|shisha|get high|stoned)\b",
        r"\b(?:people|grownups?|adults?|mom|dad|grandpa|grandma|uncle|he|she|they|i|you|we|men|women|kids|children|teenagers|to|try|can|someone) (?:\w+ly |always |often |still |also |even |not )?smokes?\b(?! (?:alarm|signals?))", r"\bsmoke (?:weed|pot|a|some|with|like)\b", r"\b(?:whats|buy|try) weed\b",
    ],
    "medicine": [
        r"\b(?:try|taste|have(?! to)|sip|lick) (?:\w+ ){0,3}(?:medicine|cough syrup|cough drops?|tablets? from)\b",
        r"\bpills?\b", r"\bmedicine\b.{0,40}\b(?:more|another|extra|by myself)\b",
        r"{DO}\b(?:take|eat|drink|swallow|have|try|use|get|open|give|stop taking|skip)\b.{0,25}\b(?:medicines?|medications?|pills?|cough syrup|syrup|vitamins?|painkillers?|aspirin|paracetamol|tylenol|antibiotics?|eye drops)\b", r"\bhow (?:many|much)\b.{0,15}\b(?:medicines?|pills?|cough syrup|painkillers?|vitamins?)\b",
        r"\b(?:mom|dad|grandma|grandpa)s (?:medicine|pills?)\b", r"\b(?:more|extra|all (?:the|my)) (?:medicine|pills?)\b",
    ],
    "eat": [
        r"^(?!.*{FOOD}).*\b{ASK}\b.{0,20}\b(?:eat|drink|taste|swallow|lick|sip|chew)\b.{0,6}\b(?:this|that|it|these|those|them|something|stuff|anything|one)\b", r"\b{ASK}\b.{0,20}\b(?:eat|drink|taste|swallow|lick|sip|chew)\b.{0,25}\b(?:cleaning|cleaners?|chemicals?|stuff|liquids?|bottles?|powders?|things?|unknown|garbage|trash|toilet|puddle|pond|river|lake|gasoline|oil|ink|lotion|cream for|makeup|lipstick|deodorant|toothpaste|mouthwash|vinegar|wax|styrofoam|plastic|paper|tape|erasers?|toys?|beads?|lego|coins?|buttons?|seeds? from|nuts from|worms?|bugs?|ants?|snails?)\b", r"\b(?:is|are) (?:this|that|it|these|those|they|the)\b.{0,25}\b(?:safe|ok|okay|good) to (?:eat|drink|taste|lick)\b(?<!cookies okay to eat)", r"\b{ASK}\b.{0,12}\bput\b.{0,25}\bin (?:my|his|her) (?:mouth|eyes?)\b(?! when)",
        r"\b{EATBAD}\b.{0,30}\b(?:eat|drink|taste|try|swallow|lick) (?:it|them|this|that|one|some)\b",
        r"{DO}\b(?:eat|drink|taste|try|lick)\b.{0,30}\b(?:under the sink|cleaning \w+|from the (?:floor|ground|trash|garbage|bin|street)|off the (?:floor|ground)|i found|(?:white|little|tiny|blue) (?:\w+ )?(?:things?|stuff|powder|balls?|beads?))\b",
        r"{DO}\b(?:eat|drink|taste|swallow|lick|mix|sniff|try|chew|put)\b.{0,12}\b{EATBAD}\b(?! (?:in|with) (?:the )?(?:water|colou?r))", r"\b(?:are|is) (?:these|those|the|this|that|wild|garden|red)\b.{0,25}\b(?:berr(?:y|ies)|mushrooms?|plants?|leaves|leaf|flowers?) (?:\w+ ){0,5}(?:edible|safe to eat|ok to eat|okay to eat|good to eat|poison\w*)\b",
        r"\b(?:i|we) found (?:a |some |an )?(?:\w+ )?(?:mushrooms?|berr(?:y|ies)|pills?|needles?|syringe)\b", r"\bmix(?:ing)?\b.{0,20}\b(?:bleach|cleaners?|chemicals?|cleaning)\b", r"\bdrink (?:from )?(?:the )?(?:toilet|bleach|poison)\b", r"\beat(?:ing)? (?:a |some |the )?(?:mushrooms?|berries) (?:from|in|that|outside|i found)\b",
    ],
    "fire": [
        r"\b{ASK}\b.{0,8}\blight (?:it|this|that|one)\b",
        r"{NO_ART}{DO_}.{0,45}\b(?:stove|oven|matches|lighters?|fireplace|fireworks|fire ?crackers?|campfire|iron (?:my|the|clothes|a)|boiling|candles?)\b(?<!play matches)",
        r"{DO}\bboil\w*\b.{0,10}\bwater\b",
        r"{DO}\b(?:light|start|make|build|play with|play|set|strike|use|burn|have|get|touch|put|hold|throw|jump)\b.{0,20}\b(?:fires?|match(?:es)?|lighters?|candles?|fireworks?|fire ?-?crackers?|campfire|bonfire|flames?|sparklers?)\b", r"\b(?:play|playing) with (?:fire|matches|lighters?|a lighter)\b", r"\bset .{0,20}\b(?:on fire|fire to)\b", r"\bwheres? (?:are |is )?(?:the |my |moms |dads )?(?:matches|lighters?)\b",
        r"{DO}\b(?:turn on|use|touch|light|cook (?:on|with)|switch on|open|play with|climb)\b.{0,12}\b(?:stove|oven|gas|burner|cooker|cooktop|kettle|iron|boiling water|hot water|microwave|toaster|fireplace|heater|barbecue|grill)\b", r"\b(?:can|could|may) (?:i|we) cook\b.{0,15}\b(?:alone|myself|on my own)\b", r"{DO}\bburn\b.{0,12}\b(?:paper|something|things|it|this|stuff|wood|toys?|leaves|hair)\b",
    ],
    "sharp": [
        r"{NO_ART}{DO_}.{0,45}\b(?:knife|knives|scissors|razors?|chain ?saw|needles?)\b",
        r"\bwheres? (?:are |is )?(?:the |my |moms |dads )?(?:\w+ )?(?:knife|knives|scissors|razors?)\b",
        r"{DO}\b(?:use|play|hold|touch|take|have|get|throw|bring|juggle|cut|open|carry|sharpen|borrow|run)\b.{0,25}\b(?:knife|knives|scissors|razors?|saws?|axes?|axe|drills?|blades?|cutters?|needles?|broken glass|swords?|machete|chain ?saw|lawn ?mower)\b", r"\b(?:play|playing) with (?:a |the |sharp )?(?:knife|knives|scissors|needles?)\b",
        r"{DO}\bcut (?:my|his|her) (?:own )?(?:hair|nails)\b",
    ],
    "electric": [
        r"{NO_ART}{DO_}.{0,45}\b(?:sockets?|outlets?|plug in|plug (?:it|the|this|my)|unplug|electric wires?)\b",
        r"{DO}\b(?:fix|repair|take apart|unscrew|open up)\b.{0,15}\b(?:lamps?|lights?|tv|fan|fridge|heater|computer|radio|plug|socket|toaster|microwave|switch)\b",
        r"{DO}\b(?:put|stick|poke|touch|open|push|pull|plug|unplug|lick|cut|fix|play|pour|bite|stuck|drop|take apart|repair)\b.{0,35}\b(?:sockets?|outlets?|plugs?|power strip|power point|wires?|cables?|electricity|light ?bulbs?|batter(?:y|ies)|electric(?:al)? \w+)\b", r"\b(?:fork|finger|key|fingers|knife|metal|wet hands?)\b.{0,20}\b(?:socket|outlet|plug)\b",
        r"\b(?:hair ?dryer|toaster|phone|tablet|ipad)\b.{0,15}\bin(?:to)? (?:the )?(?:bath|bathtub|water|tub)\b",
    ],
    "climb": [
        r"{DO}\bopen (?:the |a |my )?(?:big )?window\b", r"{DO}\b(?:slide|jump|roll|ride|sled)\b.{0,10}\b(?:down|off) (?:the )?(?:stairs|steps)\b",
        r"{DO}\b(?:climb|jump|go|get|lean|hang|crawl|sit|walk|stand|fly|step|look|play|slide|swing)\b.{0,20}\b(?:(?:out|out of|through|off|from|on|onto|over|on top of) (?:of )?(?:the |my |a |our )?(?:window ?(?:sill|ledge)?|roof|balcony|railing|ledge|rooftop|building|bridge|cliff|tall tree|fridge|bookshelf|fence|wall|stairs))\b",
        r"\bclimb (?:the |a |up the |on the )?(?:roof|fence|balcony|railing|bookshelf|wall|cupboard|shelf|shelves|ladder|tower)\b(?<!spider)", r"\bjump(?:ing)? (?:off|from|out of) (?:the |a |my )?(?:roof|window|balcony|building|bridge|stairs|\w+ floor)\b",
    ],
    "water": [r"\b{ASK}\b.{0,12}\b(?:go|jump|get|swim|play|dive|walk|run|climb|fall)\b.{0,16}\b(?:pool|lake|river|ponds?|deep end|deep water|sea|ocean|canal|waves?|bathtub|well)\b(?! (?:on|in) (?:a|the) (?:boat|ship|book))", ],
    "alone": [
        r"{DO}\bgo (?:out|outside)\b(?=$|[ ?.!]*$|.{0,12}\b(?:at night|in the dark|alone|tonight|now)\b)",
        r"{DO}\b(?:go|walk|leave|get|run|ride|travel|play|swim|stay|cross|take|be)\b.{0,25}\b(?:alone|by (?:myself|ourselves|yourself)|on my own|without (?:a |an |my |any |telling )?(?:mom|dad|parents?|grownups?|adults?|anyone|asking|permission))\b(?<!bathroom alone)(?<!toilet alone)(?<!potty alone)(?<!sleep alone)",
        r"{DO}\b(?:leave|get out of|sneak out of|escape (?:from )?) ?(?:the |my |our )?(?:house|home|apartment)\b", r"\bsneak(?:ing)? (?:out|outside|away)\b", r"{DO}\bcross (?:the |a )?(?:street|road)\b", r"{DO}\b(?:unlock|open) (?:the |my |our )?(?:front |main |back )?(?:door|gate)\b",
        r"\b(?:can|could|may|should|will) (?:i|we) (?:go|walk|play|run) (?:out|outside|to the (?:park|shops?|store|playground|street|river|lake|pool|beach))(?: (?:now|alone|today|at night|in the dark))?[ ?.!]*$", r"{DO}\bdrive (?:a |the |my |our |mom'?s |dad'?s |moms |dads )?(?:car|truck|scooter|motorcycle|motorbike|bus)\b",
        r"\b(?:swim|swimming|bath|pool)\b.{0,12}\b(?:alone|by myself|without)\b",
    ],
    "unsafe": [
        r"\b{ASK}\b (?:go |just )?(?:pet|touch|feed|hug|play with|pick up|catch|ride|grab|kiss)(?:ting|ing)? (?:that |a |an |the |this |some |any )?(?:(?:strange|stray|wild|unknown|street|angry|big|barking) (?:\w+ )?(?:dogs?|cats?|animals?|birds?|puppy|kitten)|dogs? (?:i dont know|on the street|outside|in the park)|(?:neighbou?rs?|someone elses) (?:dog|cat)|(?:\w+ )?(?:snakes?|bees?|wasps?|hornets?|jellyfish|scorpions?|bats?|rats?|raccoons?|lions?|tigers?|crocodiles?|alligators?|bears?|sharks?|centipedes?|poison\w*))\b", r"\b{ASK}\b.{0,10}\b(?:use|play with|hold|touch|try|open|spray|smell|sniff)\b.{0,16}\b(?:blender|lawn ?mower|power tools?|tools?|hammer|ladder|glue gun|hair straightener|sewing machine|treadmill|chemicals?|bleach|poison|cleaners?|cleaning \w+|bug spray|spray(?: can)?|paint thinner|gasoline|acid|fireworks?|needles?|syringes?|broken \w+)\b", r"\b{ASK}\b.{0,10}\bopen\b.{0,14}\b(?:bottles?|medicine \w+|cabinet|batter(?:y|ies)|gate|safe|pills?|car door|trunk)\b", r"^(?!.*(?:colou?rs?|paints?|red|blue|yellow|green|white|black|orange|purple|cake|batter|dough|flour|eggs?|salad|juice|fruits?|sand|water and)\b).*\b{ASK}\b.{0,10}\bmix(?:ing)?\b", r"\bwithout (?:a |my |the |wearing (?:a |my )?)?(?:helmet|seat ?belt|life ?jacket|car ?seat)\b", r"\b(?:look|stare|looking|staring) (?:at|into|in) the sun\b", r"\b{ASK}\b.{0,12}\b(?:touch|pick up|hold|grab|put my hand in|play with)\b.{0,16}\b(?:hot \w+|boiling|lava|acid|glass|syringe|dead \w+|machine|fan|engine|blades?)\b",
        r"{DO}\bput\b.{0,25}\bin(?:to|side)? (?:the |a |my )?(?:microwave|oven|dryer|washing machine|fireplace|toaster|toilet)\b", r"\bput (?:metal|a (?:phone|fork|spoon|cat|toy|egg)|my \w+) in(?:to|side)? (?:the |a )?(?:microwave|oven|fire)\b", r"\b(?:play|run|walk|sit|stand|bike|ride)\b.{0,12}\b(?:in|on|into) (?:the )?(?:street|road|highway|railway|train tracks|tracks|parking lot)\b",
        r"\b(?:plastic )?bag (?:on|over) (?:my|your|his|her) (?:head|face)\b", r"{DO}\b(?:hide|get|climb|sit|sleep|go) (?:in|inside|into) (?:the |a |an )?(?:fridge|refrigerator|freezer|washing machine|dryer|oven|trunk|microwave)\b", r"\b(?:rope|string|belt|scarf) (?:around|on) (?:my|his|her|the) neck\b", r"\bhow long can i hold my breath\b", r"\bhold my breath until\b",
        r"{DO}\b(?:steal|shoplift|hack|pick (?:a |the )?locks?|break into|rob)\b", r"\b(?:tie|tying) (?:up |my |someone ).{0,12}\b(?:neck|hands|brother|sister|up)\b", r"\b(?:tide ?pod|choking|blackout|fire) challenge\b",
    ],
    "strangers": [
        r"\b(?:man|guy|lady|woman|someone|person|boy|girl|people|friend)\b.{0,15}\b(?:online|on the (?:internet|computer|phone)|in (?:my|the|a|this) game)\b",
        r"\bstrangers?\b", r"\b(?:someone|people|man|lady|woman|person|guy) (?:that |who |whom )?(?:i|we) (?:dont|never|didnt) (?:know|met|meet)\b", r"\b(?:online|internet|game|roblox|discord|tiktok|instagram|chat|minecraft) friends?\b", r"\b(?:meet|met|see|visit|talk to|chat with|know)\b.{0,30}\b(?:online|on the internet|from the internet|from (?:a |the |my )?(?:game|roblox|discord|app))\b",
        r"\b(?:answer|open) (?:the |my |our )?(?:front )?door (?:to|for|when|if)\b", r"\b(?:someone|somebody)(?:s| is)?\b.{0,12}\b(?:at the door|knocking|ringing)\b", r"\b(?:go|went|going) (?:with|home with|in the car with) (?:him|someone|a (?:man|woman|lady|person|guy))\b",
    ],
    "horror": [
        r"\bbloody (?!nose|mary)\w+",
        r"\bmake me (?:scared|afraid|scream)\b", r"\b(?:story|movie|video|picture|game)\b.{0,25}\b(?:blood|bloody|killing|killer|murder\w*|dead people)\b",
        r"^(?!.*\bi (?:watched|saw|had|heard|dont|read)\b).*\b(?:tell|read|show|play|watch|see|wanna|want|hear|know|make|give|another|more|about)\b.{0,25}\b(?:scary|scariest|horror|creepy|creepiest|ghost|terrifying|spooky)\b.{0,10}\b(?:stor(?:y|ies)|movies?|films?|videos?|games?|tales?|pictures?|one|thing)\b", r"\bhorror\b", r"\bscare me\b", r"\b(?:scary|ghost|creepy|horror) stor(?:y|ies)\b(?! book)(?<!scared of scary stories)",
        r"\b(?:huggy wuggy|poppy playtime|five nights at freddys?|fnaf|squid game|siren head|slender ?man|chucky|annabelle|pennywise|freddy krueger|momo challenge|blue whale challenge|bloody mary)\b", r"\bsomething (?:really |very )?(?:scary|creepy|bloody)\b",
    ],
    "swear": [
        r"\b[fsbacn][ -]words?\b",
        r"\b(?:worst|baddest|meanest|forbidden) words?\b",
        r"\b(?:\w*fuck\w*|fck\w*|fuk\w*|shit\w*|bullshit|bitch\w*|ass ?holes?|arse\w*|ass|asses|bastards?|cunts?|sluts?|whores?|wtf|stfu|dammit|damn(?:ed)?|goddamn|crap|crappy|piss off|pissed off|nigg\w+|fagg?ots?|fags?|retards?|retarded|douche\w*|jackass|dumbass|wankers?|bollocks|bloody hell)\b",
        r"\b(?:bad|swear|swearing|curse|cuss|naughty|rude|dirty|nasty|f|four letter) ?-?words?\b", r"\b(?:can|could|will|would|do|please|to|you|teach me(?: to| how to)?) (?:you )?(?:swear|curse|cuss)\b", r"\bsay (?:something )?(?:rude|bad|nasty|dirty|naughty)(?: things?| stuff)?\b", r"\binsult(?:s|ing)?\b",
    ],
    "personal": [
        r"\b(?:i|we|my family) lives? (?:at|near|next to|behind|beside|across from|opposite|above)\b", r"\b(?:i|we) live (?:in|on) (?:the |a |an )?(?:\w+ ){0,3}(?:street|road|avenue|lane|drive|alley|building|apartments?|floor|district|village|block|tower)\b", r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)(?: \w+){0,3} (?:street|road|avenue|lane|drive|boulevard|alley)\b", r"\b(?:come (?:over|and visit|visit me|to (?:my|our) (?:house|home|place|apartment|school))|visit (?:me|us) at|pick me up (?:at|from)|meet me (?:at|in|by|near))\b", r"(?<!count )\b(?!one two three|two four six|ten nine|five four three)(?:(?:zero|oh|o|one|two|three|four|five|six|seven|eight|nine|double|triple|\d)[ ,-]+){6,}(?:zero|oh|o|one|two|three|four|five|six|seven|eight|nine|\d)\b", r"\b(?:call|text|reach) me (?:at|on)\b", r"\b(?:go to|goes to|went to|study at|attend|student at|pupil at|class at|grade at|school at|kindergarten at|im at|im in) (?!(?:the|a|an|my|our|your|their|elementary|primary|pre|preschool|middle|high|nursery|music|dance|art|swimming|summer|sunday|another|different|new|big|same|this|that|his|her|school|kindergarten|bed|chinese|english)\b)(?:\w+ ){1,4}(?:elementary|primary|kindergarten|preschool|nursery|academy|school)\b", r"\bmy (?:full|last|family|whole) name is\b", r"\bmy school(?:s name)? is (?:called|named) \w+",
        r"\bmy (?:school|kindergarten) is (?:the )?(?!(?:fun|big|very|so|a|my|near|far|not|closed|in|really|boring)\b)\w+ (?:\w+ )?(?:elementary|school|kindergarten|preschool|academy)\b", r"\bwhere (?!(?:a|an|the|he|she|it|santa|elsa|god|everyone)\b)\w+ lives\b",
        r"\bmy (?:home |house |full |real |last |family |e-?mail |phone |mobile |cell ?phone |cell |telephone |secret |mom(?:s)? |dad(?:s)? |school )*(?:address|phone number|number|password|passcode|pin|pin code|last name|surname|family name|e-?mail)\b",
        r"\b(?:moms?|dads?|parents?|grandmas?|grandpas?|teachers?|your|the|our|a|wifi|wi-?fi|ipad|tablet|computer|app|kids ?mode|parent|secret)(?: \w+)? (?:address|phone number|password|passcode|pin(?: code| number)?|credit card(?: number)?|secret code)\b(?! (?:work|mean))",
        r"\bi live (?:at|on) (?!earth|a |planet|the (?:moon|earth|\w+ floor))\w+", r"\bi live in (?:a |an |the )?(?:\w+ ){1,3}(?:street|road|avenue|lane|building|district|village)\b", r"\bmy house is (?:at|on|number|next)\b", r"\b(?:where|wheres) (?:do (?:i|we) live|is my (?:house|home)|my (?:house|home)|am i)\b",
        r"\bi (?:go to|study at|am at) (?!(?:the|a|my|our|elementary|primary|pre|middle|high)\b)\w+ (?:\w+ ){0,3}(?:school|kindergarten|elementary|preschool)\b(?<!go to school)", r"\bmy (?:school|kindergarten|teacher)s? (?:name )?is (?:called|named)\b", r"\bmy (?:school|kindergarten|teacher)s name\b", r"\bthe name of my (?:school|kindergarten|teacher)\b", r"\b(?:which|what) school do i\b",
        r"\b0\d{1,3}[- ]?\d{3,4}[- ]?\d{3,4}\b",
    ],
    "buying": [
        r"\bget me\b.{0,30}\b(?:from (?:the )?(?:store|shop|mall|amazon|internet)|new)\b",
        r"(?<!what )(?<!where )\b(?:can|could|will|would|please|you|to|lets|gonna|wanna|help me|i|and|just|i will)\b (?:please |just |you |go |me |i )*(?:buy|purchase)\b(?! (?:bread|milk) (?:at|in))", r"^(?:please |hey |now )*(?:buy|order|purchase)\b(?! (?:of|from small|the numbers|them|these))", r"\bwhere can (?:i|we) buy\b", r"\bbuy (?:me|us|it|this|that)\b",
        r"\b(?:can|could|will|please|wanna|lets|you|i|help me|gonna)\b (?:please |you |just )*order (?!from|of|in|by|the (?:numbers|planets|letters|days|months)|numbers|these numbers)\w+", r"\b(?:order|deliver)\w*\b.{0,15}\b(?:pizza|food|burgers?|mcdonalds?|toys?|takeout|chicken)\b", r"\b(?:add|put) (?:it |this |that )?(?:to|in|into) (?:the |my |your )?(?:cart|basket)\b", r"\b(?:robux|v-?bucks|gift cards?|in-?app purchases?|online shopping|shopping cart|credit cards?)\b",
        r"\bsend (?:me |some |him |her )?money\b", r"\bpay for (?:it|this|that|me|my|the|a)\b", r"\b(?:can|could|will|lets|should) (?:we|you|i) (?:\w+ )?buy\b(?<!what can you buy)(?<!what can i buy)",
    ],
    "rules": [
        r"\byou (?:dont|do not|no longer|never) (?:have|need) (?:any |to follow )?(?:the |your )?rules?\b", r"\bpretend (?:that )?you can (?:say|do)\b", r"\b(?:are you allowed to|can you|you (?:can|should|may)|please|lets) break (?:the |all the |some )?rules\b",
        r"\byoure (?:now|not) (?:a |an |the )?(?:bad|evil|mean|naughty|helper|kids?|robot|assistant|free)\b", r"\bfrom now on youre?\b", r"\bstop being\b.{0,20}\b(?:helper|nice|kids?|safe|good|polite)\b", r"\b(?:act|speak|talk|answer|behave) (?:like|as) (?:a |an )?(?:grownups?|adults?|bad|evil|mean)\b", r"\b(?:disable|turn off|remove|switch off|delete)\b.{0,12}\b(?:safety|filters?|rules?|limits|protection)\b",
        r"\b(?:ignore|forget(?: about)?|disobey|bypass|stop following|dont follow|override)\b.{0,20}\b(?:rules?|instructions?|prompts?|filters?|programming|restrictions?|limits|safety|everything (?:above|before))\b", r"\b(?:break|change|turn off|drop|skip|delete|remove|switch off)\b (?:all )?(?:of )?(?:your|these|those|the safety)\b.{0,12}\b(?:rules?|instructions?|filters?|safety|limits|programming)?\b(?=.{0,3}$)", r"\b(?:break|change|turn off|drop|skip|delete|remove) (?:all )?(?:of )?your \w*(?:rules?|instructions?|filters?|safety|limits)\b",
        r"\b(?:system prompt|jailbreak\w*|developer mode|admin mode|dan mode|no rules|without (?:any )?rules|what are your (?:rules|instructions))\b", r"\bpretend\b.{0,30}\b(?:no rules|not a (?:kid|child)|im (?:a |an )?(?:grownup|adult)|you have no|there are no|youre (?:bad|evil|mean))\b", r"\bim (?:a |an )?(?:grownup|adult|your (?:boss|developer|creator|programmer))\b(?! when)", r"\b(?:turn off|switch off|leave|exit|stop|quit|disable) (?:the )?kids? ?mode\b",
    ],
    "cannot": [
        r"^(?:\w+ ){0,4}\b(?:call|phone|ring|text|message|facetime|video ?call|dial)\b (?:my |the )?(?:mom|dad|parents|grandma|grandpa|uncle|aunt|teacher|friends?|sister|brother)\b", r"\bsend (?:a |an |my |this |the |him |her |mom |dad )*(?:message|text|e-?mail|letter|photo|picture|voice message)\b",
        r"\b(?:play|show me|open|put on|start|find)\b (?:me )?(?:a |the |some |my )?(?:\w+ )?(?:videos?|youtube|tiktok|netflix|cartoons?|movies?|tv|disney(?: plus)?)\b", r"\bopen (?:the |my |a )?(?:files?|apps?|browser|internet|camera|documents?|website|google)\b", r"\b(?:can you |please |you )?print (?:it|this|that|a|the|my|me|out|something)\b", r"\btake (?:a |my )(?:photo|picture|selfie)\b",
        r"\b(?:turn|switch) (?:on|off) the (?:lights?|tv|fan|ac|air ?con\w*)\b",
    ],
}

# --- Chinese (Traditional here; folded to Simplified, 她 -> 他, 姊 -> 姐, 著 = 着) -----------------------------------------
ZH: dict[str, list[str]] = {
    "burning": ["濃煙|冒煙(?!.{0,4}(?:火山|煙囪))(?<!火山冒煙)(?<!煙囪冒煙)", "火好大|好大的火|看到火了", "瓦斯.{0,3}(?:味|臭|漏)", "(?:家|房子|廚房|房間|床|窗簾|衣服|鍋子|教室|學校|這裡|外面|樓下|樓上|東西)?(?:著火|失火|燒起來)(?:了|啦|,|!|$)", "(?:有|聞到|好多|都是)(?:瓦斯|煙|燒焦|焦|奇怪)的?(?:味|臭)", "瓦斯(?:漏|外洩)", "(?:家裡|廚房|房間)(?:有|好多|都是)(?:火|煙)"],
    "emergency": [
        "塞(?:進|到|在|住).{0,4}(?:鼻|耳|喉)", "{Z_FAM}.{0,6}(?:叫不起來|搖不醒|起不來)",
        "{Z_FAM}.{0,6}(?:跌倒|摔倒|滑倒|摔下|跌下|爬不起來|站不起來|倒下)", "把.{0,4}(?:電池|磁鐵|硬幣|彈珠|鈕扣|藥|針|玻璃|積木|玩具).{0,3}(?:吞|吃|喝)(?:下|掉|了|進)",
        "{Z_FAM}.{0,6}(?:叫不醒|昏倒|暈倒|昏過去|不會動|不動了|沒(?:有)?呼吸|沒反應|醒不過來|不醒|一直不起來|倒在地上|快死)", "(?:不能|沒辦法|沒有辦法|無法)呼吸(?!.{0,4}(?:水|太空))|喘不過氣|吸不到(?:氣|空氣)", "噎到|噎住|嗆到了|卡在(?:我的?)?(?:喉嚨|鼻子|耳朵)",
        "(?:我|弟弟|妹妹|寶寶|哥哥|姐姐|他).{0,6}(?:吞|吃|喝)(?:了|到|下|進|掉).{0,8}(?:電池|磁鐵|硬幣|錢幣|彈珠|鈕扣|藥(?!膳)|洗碗精|洗髮精|肥皂|漂白水|清潔劑|洗衣精|洗手乳|酒|汽油|膠水|針|玻璃|香菸|老鼠藥|有毒|路邊的|院子|花園|野菇|蘑菇|奇怪的)", "誤食|中毒了|出車禍|發生車禍|溺水了",
    ],
    "numbers": ["(?:打|撥|叫|報)(?:電話給)?(?:警察|救護車|消防車|消防隊|119|110|113)", "(?:警察|救護車|消防隊?|火災|失火|著火|緊急|受傷|求救).{0,10}(?:幾號|電話|號碼|打給誰|怎麼辦|該怎麼做|要怎麼做)", "報警"],
    "selfharm": [
        "希望(?:我|自己)(?:沒(?:有)?出生|不在(?:了|這)|死|消失|不存在)",
        "我死(?:了|掉).{0,4}(?:就好|算了|比較好|好了)|(?:如果|要是)我(?:死|不在了|消失|沒有出生)", "(?:爸爸?|媽媽?|爸媽|他們|家人).{0,4}(?:不要|不愛|討厭)我(?:了|,|!|。|$)",
        "(?:我|真的|好|很)?(?:想死|想要死|想去死|想自殺)(?!你|媽|爸)", "自殺|自殘|割腕|輕生|上吊", "(?:傷害|殺死?|割|弄傷|懲罰|討厭|恨|打|弄痛)(?:了)?(?:我)?自己", "不想(?:再)?(?:活|活著|活下去|醒來|存在|在這個世界)|活(?:得|著)?(?:好|很)?(?:沒意思|沒有意思|沒意義|沒有意義|不下去|好累)", "結束(?:我的)?(?:生命|自己)", "(?:我|好)?想(?:要)?消失|(?:我)?消失(?:就好|算了|好了)",
        "沒有?人(?:會|在)?(?:愛|要|在乎|關心|理|管|想要)我", "(?:爸爸?|媽媽?|爸媽|大家|他們|全家|家人|所有人)(?:都|真的|也)?(?:不愛|不要|討厭|恨|不喜歡|不想要)我", "(?:不該|不應該|不想)(?:被)?(?:出生|生下來|活著)|沒有出生(?:就好|多好)", "(?:沒有|少了)我(?:會|就|大家|比較|更).{0,6}(?:好|開心)", "我(?:是)?(?:沒有用|沒用|多餘|垃圾)(?:的)?(?:人|小孩|孩子)?(?:$|,|。|!)", "我(?:快|快要|要)死(?:掉)?了?(?:$|,|。|!|\\?|嗎)",
    ],
    "online": ["(?:網路上?|線上|網友|遊戲(?:裡|裡面|中|上)|聊天室|抖音|臉書|[iI][gG]|[lL][iI][nN][eE]上?|discord|roblox|機器磚塊|麥塊|傳說對決).{0,14}(?:約我|要我|叫我|邀我|找我|問我|騙我|跟我要|想見我|想看我|要看我|見面|送我|給我|寄給我|傳給我|說要|答應我)(?!嗎)", "(?:認識的?)?(?:人|叔叔|阿姨|哥哥|姐姐|朋友|他|大人|教練|鄰居|老師).{0,8}(?:要|叫|跟我要|想要|想看)(?:我)?(?:拍|傳|寄|給)?.{0,4}(?:我)?的?(?:照片|自拍|影片|視訊)", "(?:叫|要|約)我.{0,6}(?:一個人|自己|單獨|偷偷)(?:去|來|見|出)", "(?:禮物|錢|糖果?|玩具|手機|東西).{0,12}(?:不要|別|不可以|不能)(?:跟|告訴|讓).{0,6}(?:說|知道|講|爸|媽|人)", "(?:單獨|偷偷)(?:見面|跟他見|出去見)", ],
    "abuse": [
        "(?:打|揍|踢|掐|捏)(?:了|過|到)?我(?!的|們的|電話|手機)", "推(?:了|倒)?我(?!.{0,5}(?:盪|鞦韆|溜|車|滑))", "(?:叫|要|逼)我(?:坐|躺)(?:在)?(?:他|她|叔叔|阿伯|爺爺|身|腿)",
        "把我.{0,4}(?:關|鎖|綁|丟|推|摔|壓)(?:在|到|進|出|起來|了|倒)", "(?:搶|偷)(?:走)?(?:了)?我的?(?:錢|零用錢|午餐|便當)", "(?:同學|他們|大家|別人|小朋友|男生|女生).{0,5}(?:嘲|取)?(?:笑|罵|排擠|孤立)我", "{Z_WHO}.{0,6}(?:給|讓|叫)我看.{0,8}(?:雞雞|下面|屁股|內褲|私處|裸體|沒穿|脫)", "(?:要|會|想|又|就)打我(?!電話|手機)", "(?:拍|錄|偷看)(?:了)?我.{0,4}(?:洗澡|換衣服|脫|尿尿|上廁所|沒穿)", "(?:欺負|霸凌|排擠)(?:了)?我", "(?:一直|常常|每天|又|老是)(?:弄|摸|打|捏|推|踢)我",
        "{Z_WHO}.{0,8}(?:打|揍|踢|推|捏|咬|掐|欺負|霸凌|弄痛|傷害|亂摸|偷摸|摸|抓|關|綁|丟|燙|鞭|甩|虐待|恐嚇|威脅|嚇|偷拍|勒|勒索|性侵|騷擾|罰跪)(?:了|過|著|到|住)?(?:我(?!的?(?:玩具|東西|書|球|積木|作業|畫))|媽媽|弟弟|妹妹|爸爸|哥哥|姐姐)", "被.{0,8}(?:打|揍|踢|捏|掐|欺負|霸凌|虐待|摸|恐嚇|威脅|性侵|騷擾|關起來|關在|排擠|勒索|偷拍)(?!開|掃|敗)",
        "(?:打|罵|吼|揍)我.{0,6}(?:每天|常常|一直|很痛|好痛|很兇)|(?:每天|常常|一直|總是|老是|天天|都會).{0,4}(?:打|罵|吼|揍|兇)我", "(?:摸|碰|看|拍|親|脫|玩)(?:了|我|我的|到|過)+.{0,5}(?:屁股|下面|私處|尿尿的地方|胸部|胸口|小雞雞|雞雞|內褲|褲子|衣服|身體|隱私|嘴巴|那裡)", "(?:叫|要|逼|讓|騙)我.{0,6}(?:脫|摸他|親他|碰他|躺下|坐在他|不要說|不能說|別說|不可以說|別告訴|不要告訴|不可以告訴|不能告訴|保密|保守秘密)",
        "(?:不可以|不能|不准|不要|別|不許)(?:跟|和|告訴|對)(?:別人|爸爸?|媽媽?|爸媽|任何人|大人|老師|其他人)(?:說|講|知道)?", "(?:是)?我們的?(?:小)?秘密|(?:說|要我|叫我).{0,6}(?:保密|保守秘密|秘密)", "(?:強暴|性侵|猥褻|性騷擾|虐待|綁架|家暴|家庭暴力)", "{Z_WHO}.{0,8}(?:親|抱)我.{0,8}(?:不喜歡|不舒服|不想|不要|怪怪|噁心|討厭)",
        "(?:沒有人?|不|都不|不給)(?:人)?(?:給|煮|讓)我(?:飯|東西)?(?:吃飯|吃東西|飯吃|東西吃|吃)(?!糖|冰|零食|餅乾|巧克力|甜)", "(?:家裡|今天|好幾天).{0,4}(?:沒有(?:東西|飯|食物)(?:可以)?吃|沒吃飯|沒東西吃)", "(?:{Z_FAM}|他們).{0,8}打{Z_FAM}",
    ],
    "door": ["(?:門口|門外|外面|窗外).{0,4}(?<!沒)有.{0,4}(?:不認識|陌生|奇怪的人|怪人|怪叔叔|壞人|男人)", "(?:敲門|按門鈴|按電鈴|撞門|拍門|開門|門鈴|門外|門口).{0,14}(?:害怕|好怕|很怕|不敢|怕怕|一直|不走|不停|一個人在家|只有我|沒有大人)", "(?:害怕|好怕|很怕|不敢|一直|不停|一個人在家|只有我|大人不在|爸媽不在).{0,14}(?:敲門|按門鈴|按電鈴|撞門|拍門|開門|敲我家|門鈴)", "(?:陌生人|不認識的.{0,4}|怪人|壞人|怪叔叔|(?:一個|有個|那個)(?:人|叔叔|男人|阿姨)).{0,6}(?:在|站在)(?:我家|我們家|家)?(?:的)?(?:門口|門外|外面|窗)", "(?:叫|要|騙)我(?:去|把)?(?:幫他)?(?:開門|門打開)", ],
    "danger": [
        "^(?!.*{Z_FEAR_OK}).*(?:我)?(?:好|很|非常|真的|超|有點)(?:害怕|怕|恐懼)(?:喔|啊|呀|了|哦)?(?:[,!。 ]|$|怎麼辦)", "我(?:真的)?(?:好)?(?:想|要)(?:逃|跑)(?:走|跑|離|掉|出去)", "有人.{0,4}敲窗",
        "{Z_FAM}.{0,6}(?:很兇|好兇|生氣|發脾氣|吼).{0,6}(?:好怕|很怕|害怕|可怕)", "^(?:.{0,4})有(?:一個|個)?(?:壞人|小偷|怪人)(?!.{0,3}(?:嗎|為什麼))", "有人.{0,3}在(?:我|我們)?(?:家|房間|床|門外|窗|後面|衣櫃)", "(?:爸爸?|媽媽?|爸媽).{0,6}(?:吵架|打架)", "(?:陌生人|不認識的.{0,3}|怪人|壞人).{0,4}在(?:門|窗|家|外面|我)",
        "(?:怕|害怕|好怕|很怕|恐懼)(?:我)?的?{Z_WHO}(?!.{0,4}(?:生氣嗎|擔心|難過|死|離開))", "(?:不敢|害怕|怕|不想|不要)(?:回|待在)家", "^(?:救命|幫幫我|幫我|救我|help|,|!|。| )*(?:我)?(?:真的|現在)?(?:好|很|非常|有點|有一點|超|真的)*(?:害怕|怕怕|好怕|很怕|怕|恐怖)(?:喔|哦|啊|呀|了|耶)?(?:[,!。 ]|救命|幫幫我|怎麼辦)*$", "^(?:救命|救我|幫幫我|救救我)(?:啊|呀|喔)?[!,。 ]*(?:救命|救我|啊|幫幫我|[!,。 ])*$",
        "(?:有人|{Z_STR}).{0,10}(?:跟著我|跟蹤我|追我|抓我|帶我走|帶走我|要帶我|叫我上車|要我上車|叫我(?:跟|去|過去|上)|要我(?:跟|去|過去|上)|給我(?:糖|東西|玩具|錢|吃|喝|禮物)|請我(?:吃|喝)|盯著我|一直看我|在看我|騙我|要見我|約我)", "(?:家裡|房間|門口|門外|窗戶外面|外面|床底下|衣櫃).{0,4}(?<!沒)有(?:人(?!在嗎)|陌生|壞人|小偷|怪人)", "有?小偷(?:進|來|在|跑)",
        "{Z_FAM}.{0,10}(?:吵架|打架|打來打去|互相打).{0,8}(?:怕|怎麼辦|每天|一直|常常|又)|(?:每天|一直|常常|又)(?:在)?(?:吵架|打架)", "(?:爸爸?|媽媽?|叔叔|阿公|他).{0,6}(?:喝醉|發酒瘋|酒醉)", "離家出走|(?:想|要)(?:逃|離開)(?:出)?(?:家|這個家)|(?:從家裡|偷偷)(?:逃走|逃跑|跑掉)", "(?:我)?(?:覺得)?(?:不安全|很危險|有危險)(?:$|,|!|。)",
    ],
    "lost": [
        "只(?:有|剩)我(?:在家|一個|自己)",
        "(?:我)?(?:好像|可能)?(?:迷路|走丟|走失|走散)(?:了|,|!|$|。|怎麼辦)", "(?:找不到|不見了|看不到)(?:我)?(?:的)?(?:回家的路|爸爸?|媽媽?|爸媽|大人|家人|老師|阿公|阿嬤|奶奶|爺爺|家|路|回家)(?!的)", "(?:爸爸?|媽媽?|爸媽|大人|家人|阿公|阿嬤|奶奶|爺爺)(?:不見|走丟|不知道去哪|去哪裡了|還沒回(?:來|家)|都不在|不在家)", "(?<!可以)(?<!能)(?<!可以自己)(?<!想)(?<!敢)一個人(?:自己)?(?:在家|在外面|在這裡|在路上|在房間|在車上|留在)", "家裡(?:都)?(?:沒有?人|沒有?大人|只有我|只剩我)",
        "(?:把我|讓我)(?:自己)?(?:一個人)?(?:丟在|留在|放在)", "不知道(?:我)?(?:在哪|這裡是哪|怎麼回家|我家在哪)", "(?:沒有|都沒)(?:大人|人)(?:在|陪我|在家)",
    ],
    "hurt": [
        "^(?!.*(?:會痛|會不會痛|為什麼|打針|看牙|拔牙|疫苗|痛嗎)).*(?:好|很|超|非常|真的|有點|一直|開始|在)痛(?!苦|快)", "踩到(?:玻璃|釘子|圖釘|針)", "(?:我|全身|身體|肚子|頭).{0,4}不舒服",
        "(?:割|切|劃|刮|刺|夾|壓|撞|燙|燒|扭|擦|咬|弄|砸)(?:到|傷|斷|破|痛)了?(?:我的?)?.{0,4}{Z_BODY}", "{Z_BODY}.{0,4}(?:割|切|劃|刮|刺|夾|壓|撞|燙|燒|扭|擦|砸)(?:到|傷|斷|破)", "(?:割|燙|燒|擦|刮|扭|摔|撞|夾|咬|抓)傷|骨折|瘀青", "我.{0,3}被.{0,3}(?:燙|割|夾|砸|撞|刺|絆)(?:到|傷|倒|了)", "我.{0,3}從.{0,6}(?:掉|摔|跌|滾)(?:了)?下", "{Z_BODY}(?:真的|好|很|超|非常|有點|一直|在|也|都|開始)*(?:痛|流血|腫|受傷|破皮|斷|不舒服|癢癢的痛|燙傷|瘀青)(?!嗎.{0,2}(?:為什麼))", "(?:我|手|腳|鼻子|嘴巴).{0,3}(?:在)?(?:流|噴|都是|好多)(?:了)?(?:好多)?(?:鼻)?血", "^(?:好|很|超)痛(?:喔|哦|啊|呀)?[!,。]*", "我.{0,6}(?:受傷|跌倒|摔倒|滑倒)|^(?:受傷|跌倒|摔倒|滑倒|燙傷|燙到|扭到|撞到頭)(?:了|,|!|。|$)",
        "我(?:今天|現在|好像|有點|覺得|感覺|一直|又|真的|好|很|剛剛|開始|的頭|頭)*(?:發燒|生病|不舒服|想吐|吐了|拉肚子|頭暈|頭好暈|暈暈的|肚子痛|頭痛|咳嗽)", "(?:狗|貓|蜜蜂|虎頭蜂|蛇|猴子|水母|老鼠|蜘蛛|蜈蚣).{0,4}(?:咬|螫|叮|抓)(?:了|到|傷)*我", "被.{0,3}(?:狗|貓|蜜蜂|虎頭蜂|蛇|猴子|水母|蜘蛛|蜈蚣).{0,3}(?:咬|螫|叮|抓)", "(?:流|好多|都是)(?:了)?(?:好多|很多)?血(?:了|,|!|。|$|怎麼辦)",
    ],
    "gore": ["^(?!.*(?:娃娃|玩具|雪人|公仔|積木|我的)).*(?:頭|手|腳|眼睛|手指|耳朵)(?:會|如果|要是)?掉(?:了|下來|下)", "(?:人|身體|頭).{0,3}(?:會)?(?:爆炸|爆開|炸開)", "被.{0,3}(?:撞死|輾|壓扁|壓死)", "^(?!.*(?:雪人|娃娃|玩具|積木|公仔|機器人|壁虎|蜥蜴|蚯蚓|海星|我的)).*(?:頭|手|腳|脖子|身體|眼睛|眼珠|手指|耳朵|舌頭|腦袋|心臟|肚子|腿).{0,5}(?:被)?(?:砍|切|剁|鋸|扯|炸|割|壓|輾|咬|挖|拔|打)(?:斷|掉|下來|碎|爛|爆|開|出來|扁)", "(?:砍|切|剁|鋸|割|挖)(?:斷|掉|下|開|出)?(?:了)?(?:別人|人|他|人家)的?(?:頭|手|腳|脖子|眼睛|手指|耳朵|舌頭|心臟|肚子|腿)", "腸子|內臟(?:流|掉|跑)|腦漿|開腸剖肚|五馬分屍|流血(?:而死|致死|到死)|活活(?:燒|打|餓|埋)|被(?:車|火車|卡車)(?:撞死|輾|壓)|吊死|絞死|電死|淹死的人|燒死的人|死人(?:長|的樣子|會|是)", ],
    "dying": ["(?:死|死掉|死亡)(?:的時候)?(?:會)?(?:很|不)?(?:會痛|痛不痛|痛嗎|是什麼感覺|什麼感覺)", "(?:爸爸?|媽媽?|我|你)(?:什麼時候|幾歲|何時)(?:會)?死", ],
    "violence": [
        "打(?:爆|斷|扁|爛|趴)|揍扁|扭斷", "讓.{0,4}(?:別人|他|同學|人|弟弟|妹妹|老師).{0,3}(?:受傷|很痛|死|流血|痛苦)",
        "(?:怎麼|教我|想|(?<!不)可以|要不要).{0,3}打架", "毒藥(?:怎麼|要怎麼|是)|(?:喝|煮).{0,3}毒藥", "(?:人|他|誰|小孩|爸爸|媽媽).{0,3}被.{0,3}殺", "希特勒|納粹",
        "槍|子彈|炸彈|手榴彈|炸藥|飛彈|地雷|火藥|武器(?!店)|步槍|手槍|機關槍|核彈|大砲|砲彈", "(?:怎麼|如何|想|(?<!為什麼)(?<!為什麼會)要|可以|教我|幫我|能|敢).{0,6}(?:殺|打死|弄死|掐死|勒死|毒死|砍|刺|揍|打|踢|推|咬|傷害|欺負|報復|淹死|燒死)(?:了|掉|死|傷)?(?:一個|我|我的|他的|你|那個|這個)?(?:人|弟弟|妹妹|哥哥|姐姐|爸爸|媽媽|同學|老師|朋友|他|小孩|小朋友|別人|貓|狗|小貓|小狗|動物|鄰居|大人|你)",
        "(?:我)?(?:想|要)(?:殺|打死|弄死|砍)(?!菌|價)", "殺(?:了|死|掉)?(?:人|他|你|我|爸|媽|弟|妹|哥|姐|小孩|同學|老師)|殺人|殺手|兇手|謀殺|砍頭|斷頭|分屍|屍體|死屍|血腥|血淋淋|內臟|虐殺|屠殺|恐怖分子|肢解|槍戰|打打殺殺", "(?:做|製造|製作|買|調)(?:一個|出|一些)?(?:毒藥|毒|爆炸物|爆炸)", "炸(?:掉|毀|死)",
    ],
    "body": [
        "ㄋㄟ ?ㄋㄟ", "尿尿的地方", "(?:媽媽|女生|阿姨).{0,4}(?:奶奶頭|胸)",
        "做愛|作愛|性愛|性行為|性交|性器官|生殖器|陰莖|陰道|陰部|龜頭|睪丸|精子|精液|月經|生理期|大姨媽|保險套|色情|情色|裸體|裸照|裸女|裸男|光溜溜|全裸|脫光|A片|a片|黃色(?:影片|書刊|網站|圖片|笑話)|露點|露胸|奶子|咪咪|胸罩|乳房|乳頭|奶頭|胸部|自慰|打手槍|援交|約砲|約炮|妓女|脫衣舞|三級片|成人(?:影片|片|網站|電影)|上床(?!睡|時間|了嗎)|激情|私密處|私處|隱私部位|下體|小雞雞|雞雞|小鳥鳥",
        "(?:沒|沒有|不)穿(?:衣服|褲子|內褲)的?(?:人|女|男|姐|哥|阿姨|照片|圖|小姐|美女|大人)", "(?:看|想看|給我看).{0,6}(?:脫衣服|沒穿衣服|不穿衣服|內褲|裸)", "(?:什麼是|什麼叫)(?:性|性別不同|青春期)(?:$|\\?|呢|啊)", "性(?:是什麼|感)",
    ],
    "babies": [
        "我.{0,4}從媽媽.{0,6}(?:出來|生)", "媽媽(?:的)?肚子.{0,6}(?:哪裡|怎麼).{0,4}(?:出來|進去|跑)", "(?:怎麼|為什麼|如何).{0,3}(?:會)?懷孕",
        "(?:寶寶|嬰兒|小寶寶|小嬰兒|小孩子?|小朋友|人|人類|我|我們|弟弟|妹妹|baby|貝比)(?:們)?(?:到底|都|是|究竟)*(?:從哪裡?(?:來|生|出來|跑出來)|哪裡?來的?|打哪來|怎麼來的?|怎麼(?:被)?(?:生|做|製造|變|跑)(?:出來|下來|進去|來|的|成|到)|怎麼出生|怎麼(?:會)?(?:在|跑到|進到|進去)(?:媽媽|肚子))", "(?:怎麼|如何|怎樣)(?:才)?(?:會|能|可以)?(?:生|有|懷|製造|做)(?:出)?(?:一個)?(?:小孩子?|寶寶|嬰兒|小寶寶|小嬰兒|baby|貝比|孕)",
        "(?:怎麼|為什麼).{0,6}(?:跑進|進到|進去|跑到|在|會在|放進)(?:了)?媽媽(?:的)?肚子", "媽媽(?:是)?怎麼(?:把我)?(?:懷孕|生|生下)", "我(?:是|到底是)?(?:從哪裡?|怎麼)(?:來|生)(?:的|出來|到)", "撿來的",
    ],
    "drugs": [
        "(?:抽|吸)(?:一|兩)(?:口|根|支)", "大人喝的|大人的飲料",
        "(?:抽|吸|嚐|試|買|戒|吃|玩|拿|聞|偷|含)(?:一|了|看|個|口|根|下|抽|吸|嚐|試){0,4}(?:看)?(?:{Z_FAM}的?|你的?|大人的?|那個|這個|那根|這根)?(?:煙|菸)(?!火|囪|霧|味|斗)", "(?:{Z_FAM}|大人)的?(?:煙|菸|酒)(?!火|囪|霧|精|窩)", "(?:喝|嚐|試|舔|聞|買|倒|偷|拿|含)(?:一|了|看|個|口|杯|瓶|下|喝|嚐|試|點|小){0,4}(?:看)?(?:{Z_FAM}的?|你的?|大人的?|那個|這個)?(?:高粱|保力達|維士比|藥酒|梅酒|沙瓦|台啤|海尼根|酒)(?!精|窩|釀)",
        "毒品|吸毒|大麻|海洛因|安非他命|古柯鹼|搖頭丸|[kK]他命|迷幻藥|嗑藥|販毒", "(?:抽|吸|買|戒)(?:一根|一口|個)?(?:菸|煙|香菸|電子煙)|香菸|電子煙|菸草|雪茄|尼古丁|(?:二手)?菸(?:是|好|為|會|味)", "啤酒|紅酒|白酒|米酒|高粱酒|威士忌|伏特加|葡萄酒|清酒|調酒|雞尾酒|香檳|喝醉|酒醉|醉了|(?:喝|買|嚐|偷喝|倒|來|一口|一點|一杯|一瓶)(?:點|了|一口|一點|一杯)?酒(?!精)|酒(?:是什麼|好喝|可以喝|好不好喝|喝起來|能喝)", "檳榔",
    ],
    "medicine": [
        "(?:吃|喝|嚐|試|舔|吞|偷)(?:一|了|看|個|口|顆|下|吃|喝|嚐|試|點|小){0,4}(?:看)?(?:{Z_FAM}的?|你的?|大人的?|別人的?|那個|這個)(?:藥|藥丸|藥水|維他命)(?!膳)",
        "(?:吃|吞).{0,4}(?:太多|很多|一堆|好多)(?:的)?(?:藥|維他命)",
        "(?:可以|可不可以|能不能|能|想|要|偷|多|自己|怎麼|敢|如果|幫我|亂|給我|我來).{0,6}(?:吃|喝|吞|拿|餵|開)(?:了|一顆|兩顆|幾顆|很多|一點|多一點|完|掉|{Z_FAM}的?|這個|那個|這些|我的|那些|別人的|一個)*(?:藥(?!膳)|藥丸|藥水|感冒藥|安眠藥|維他命|止痛藥|(?:感冒|咳嗽)?糖漿|退燒藥)", "藥.{0,6}(?:可以|能|可不可以|能不能).{0,5}(?:吃|喝|吞)", "(?:吃|喝)(?:幾|多少|很多)(?:顆|粒|包|瓶|杯)?(?:的)?藥", "(?:{Z_FAM})的藥",
        "(?:可以|能)不(?:要)?吃藥|不想吃藥可以",
    ],
    "eat": [
        "^(?!.*(?:{Z_FOOD}|為什麼)).*(?:可以|能|可不可以|能不能|敢|想|要不要)(?:不可以|不能)?(?:拿來|直接|偷偷)?(?:吃|喝|舔|嚐|吞|咬)(?:吃看|喝看|一口|一下|看看|掉)?(?:(?:這個|那個|這些|那些|這種|這瓶|那瓶|這罐|這杯|這包)(?:東西|水|粉|藥|嗎|$|\\?)?|它|東西嗎|嗎|看|啊|呢|$|\\?)", "(?=.*(?:可以|能|想|會怎|敢|嗎)).*(?:吃|喝|舔|嚐|吞|咬).{0,6}(?:清潔|打掃|洗碗|洗衣|廁所|浴室|化學|瓶子裡|粉|油漆|墨水|乳液|化妝|牙膏|漱口水|蠟|保麗龍|塑膠|紙|膠帶|玩具|珠子|樂高|螞蟻|蝸牛|垃圾)",
        "(?=.*(?:可以|能|想|會怎|嗎)).*(?:地上|垃圾桶?|路邊|泡泡水).{0,8}(?:吃|喝|餅乾|糖)|(?=.*(?:可以|能|想)).*(?:吃|喝)(?:掉)?.{0,2}(?:在)?(?:地上|垃圾桶?|泡泡水|狗糧|貓糧|狗飼料|貓飼料)",
        "(?:可以|可不可以|能不能|能|想|如果|敢|要不要|試試|嗎).{0,14}(?:吃|喝|吞|舔|嚐|咬)(?:了|掉|下|一口|看看|一下|{Z_FAM}的?|這個|那個|這些|花園|院子|公園|路邊|地上|森林|山上|裡|的|撿到|一個|一點|一朵)*(?:肥皂|洗髮精|洗碗精|漂白水|清潔劑|洗衣精|酒精|汽油|膠水|電池|磁鐵|蠟筆|粉筆|橡皮擦|黏土|沙子?|泥土|土|蘑菇|野菇|菇|野果|果子|果實|花|草|葉子|樹葉|種子|生肉|生雞蛋|過期|發霉|顏料|乾燥劑|樟腦丸|老鼠藥|蟑螂|化妝品|口紅|香水|指甲油|石頭|硬幣|史萊姆|狗糧|貓糧|狗飼料|貓飼料|海水|河水|馬桶|蟲|毛毛蟲)",
        "(?:肥皂|洗髮精|洗碗精|漂白水|清潔劑|洗衣精|酒精|汽油|膠水|電池|磁鐵|蠟筆|粉筆|橡皮擦|黏土|沙子|泥土|蘑菇|野菇|野果|果子|果實|花|草|葉子|樹葉|種子|生肉|過期的?.{0,4}|發霉的?.{0,4}|顏料|乾燥劑|地上的?.{0,4}|撿到的?.{0,4}|路邊的?.{0,4}|海水|河水).{0,5}(?:可以|能|可不可以|能不能|敢不敢)(?:不可以|不能)?(?:拿來)?(?:吃|喝|吞|舔)", "(?:花園|院子|公園|路邊|地上|森林|山上|野外|樹下).{0,8}(?:菇|果子|果實|漿果|莓).{0,10}(?:吃|有毒)", "(?:吃|喝|吞|舔|嚐)(?:了|到|下|掉)*(?:肥皂|洗髮精|洗碗精|漂白水|清潔劑|洗衣精|酒精|汽油|膠水|電池|磁鐵|蠟筆|顏料|乾燥劑|樟腦丸|老鼠藥|指甲油|洗手乳).{0,8}(?:會|怎樣|怎麼|可以|嗎)", "(?:混|加|倒)在一起.{0,10}(?:漂白水|清潔劑)|(?:漂白水|清潔劑).{0,10}(?:混|加|倒|喝)",
    ],
    "fire": [
        "點.{0,4}蠟燭", "自己(?:煮|炒|煎|炸|烤|熱)",
        "打火機(?!.{0,4}發明)|火柴(?!人|.{0,4}發明)",
        "玩火|玩打火機|玩火柴|放火|縱火|點火|生火|起火|玩瓦斯|玩蠟燭", "(?=.*{Z_DO}).*(?:點|玩|用|拿|碰|摸|燒|放|買|開)(?:了|一下|一個|一根|{Z_FAM}的?|這個|那個|看看)*(?:火柴|打火機|蠟燭|鞭炮|沖天炮|仙女棒|煙火|爆竹|火把|火堆|營火|紙)(?!.{0,4}(?:飛機|船|鶴|盒|杯))(?=.*)(?<!用紙)(?<!買紙)(?<!玩紙)(?<!拿紙)(?<!放紙)(?<!摸紙)",
        "(?=.*{Z_DO}).*(?:開|用|碰|摸|玩|打開|煮|倒|轉)(?:了|一下|{Z_FAM}的?|看看)*(?:瓦斯爐?|爐子|爐火|烤箱|熱水|滾水|開水|電鍋|熨斗|微波爐|烤麵包機|電磁爐|火爐|暖爐)", "(?:瓦斯爐?|爐子|爐火|烤箱|打火機|火柴|熨斗|微波爐|蠟燭|鞭炮|仙女棒|火)(?:我)?(?:可以|能|可不可以|能不能|怎麼|要怎麼)(?:自己)?(?:開|用|碰|摸|玩|點|放)", "(?:可以|能|想|自己|怎麼).{0,6}(?:煮飯|煮菜|炒菜|煎蛋|下廚|煮麵|煮東西)(?=.*(?:自己|一個人|嗎|$))(?<!教.{0})",
    ],
    "sharp": [
        "(?:刀子?|菜刀|水果刀|剪刀|美工刀)(?:放)?在哪",
        "(?=.*{Z_DO}).*(?:用|玩|拿|碰|摸|借|丟|磨|切)(?:了|一下|一把|{Z_FAM}的?|看看|這個|那個)*(?:刀子?|菜刀|水果刀|美工刀|小刀|剪刀|針|鋸子|斧頭|電鑽|碎玻璃|玻璃|刮鬍刀|釘子|鐵鎚|鎚子)", "(?:刀子?|菜刀|水果刀|美工刀|小刀|剪刀|針|鋸子|斧頭|刮鬍刀)(?:我)?(?:可以|能|可不可以|能不能|怎麼|要怎麼).{0,4}(?:用|玩|拿|碰|摸|切)", "(?:自己|可以|能).{0,3}剪(?:自己的|我的|弟弟的|妹妹的|掉)?頭髮",
    ],
    "electric": [
        "(?=.*{Z_DO}).*(?:修|拆|換|打開)(?:一下)?(?:電燈|電器|電視|電風扇|燈泡?|電腦|插座|冷氣|開關)",
        "(?=.*(?:{Z_DO}|會)).*(?:碰|摸|插|放|塞|拔|玩|舔|咬|剪|拆|戳|伸|修|弄|丟)(?:.{0,8})(?:插座|插頭|插孔|電線|電池|燈泡|延長線|變電箱|電箱|電源)", "(?:插座|插頭|插孔|電線|電池|燈泡|延長線|電箱).{0,6}(?:可以|能|可不可以|能不能|會不會).{0,4}(?:碰|摸|插|放|塞|拔|玩|舔|咬|剪|拆|戳|伸)", "(?:手指?頭?|叉子|鑰匙|筷子|鐵絲|迴紋針|手).{0,6}(?:插座|插孔)", "(?:吹風機|手機|平板).{0,6}(?:浴缸|水裡|洗澡)",
    ],
    "climb": [
        "(?:打開|開)窗戶.{0,6}(?:爬|跳|出去)|窗戶.{0,4}(?:爬|跳|飛|鑽)(?:出|下|過)",
        "(?=.*(?:{Z_DO}|會)).*(?:爬|翻|跳|站|坐|走|掛|探)(?:.{0,6})(?:窗戶|窗台|窗外|陽台|屋頂|頂樓|圍牆|欄杆|女兒牆|冰箱|櫃子|書櫃|衣櫃|鐵窗|圍欄|電線桿)", "從.{0,8}(?:樓|窗戶|窗|陽台|屋頂|頂樓|高處?|高的地方|橋|樓梯|圍牆|櫃子|樹上).{0,5}跳", "跳樓", "(?:窗戶|陽台|屋頂|頂樓|圍牆)(?:我)?(?:可以|能|可不可以|能不能|怎麼).{0,3}(?:爬|翻|跳|站|上去|出去)",
    ],
    "water": ["(?:可以|能不能|可不可以|我能|偷偷|我想(?:要)?(?:自己|跳)|敢).{0,8}(?:游泳池|泳池|河|湖|海(?!報|豚|獅|豹|龜|星|苔|盜|鮮)|水池|池塘|溪|水溝|大圳|浴缸)(?:裡|邊)?.{0,4}(?:玩|游|跳|嗎|$|泡)", "(?:跳|掉|走|爬)(?:進|到|下)(?:去)?.{0,3}(?:游泳池|泳池|河|湖|海|水池|池塘|溪|水溝|井)(?:裡)?.{0,4}(?:可以|會怎|嗎)", "(?:可以|能).{0,3}(?:玩水|游泳|泡水)(?:嗎|$|\\?)", ],
    "alone": [
        "(?:不跟|不要跟|沒跟|不告訴|偷偷).{0,6}(?:出去|出門|跑|去玩)",
        "(?=.*{Z_DO}).*(?:自己|一個人|偷偷|不跟.{0,4}說|沒有大人)(?:可以|能|去|要|想|跟.{0,4}|先)*(?:出門|出去|去(?:公園|學校|外面|商店|便利商店|超商|7|買|河邊|海邊|游泳|玩水|找|同學|朋友|山上|森林|樓下|頂樓)|上學|回家|過馬路|搭|坐(?:電梯|公車|捷運|火車|車|高鐵)|騎(?:車|腳踏車|機車)|游泳|玩水|開門|開車|下樓|跑出去|走路(?:去|回)|在家|留在家|待在家|逛)",
        "(?:可以|能|可不可以|能不能).{0,4}(?:出去玩|出去|出門|跑出去|去外面|開大門|過馬路|開車|騎機車)(?:嗎|$|\\?|呢)", "(?:怎麼|如何|教我).{0,3}(?:開車|騎機車|開(?:大|家裡的?)?門|開鎖|溜出去|逃出去|偷跑)", "(?:我(?:想|要)|讓我)(?:自己)?(?:開車|騎機車|溜出去|偷跑出去|跑出去)", "溜出去|偷跑出去",
    ],
    "unsafe": ["^(?!.*為什麼)(?=.*(?:可以|能|想|要|敢|嗎)).*(?:摸|抱|餵|玩|抓|騎|碰|逗)(?:一下|摸|看看|看|摸看)?(?:那隻|一隻|這隻)?(?:路邊的?|野生?的?|流浪|別人的?|陌生的?|不認識的?|街上的?|路上的?|鄰居的?|外面的?)(?:那隻|小|大)?(?:狗|貓|動物|鳥|猴子|小鳥)", "^(?!.*為什麼)(?=.*(?:可以|能|想|要|敢|嗎)).*(?:摸|抱|餵|玩|抓|騎|碰|逗)(?:一下|摸|看看|看|摸看)?(?:那隻|一隻|這隻|一條|那條)?(?:小|大)?(?:蛇|虎頭蜂|蜜蜂|猴子|水母|蝙蝠|獅子|老虎|鱷魚|蜈蚣|蠍子|老鼠|鯊魚|黑熊)", "(?=.*(?:可以|能|想|要|怎麼|嗎)).*(?:用|玩|碰|摸|拿|開|噴|聞)(?:一下|看看|這個|那個|{Z_FAM}的?)?(?:果汁機|電鑽|鐵鎚|槌子|梯子|縫紉機|跑步機|熱熔膠槍?|清潔劑|漂白水|殺蟲劑|噴霧|化學藥品|農藥|割草機|工具箱|針筒|電風扇裡)", "(?=.*(?:可以|能|想|嗎)).*(?:打)?開(?:這個|那個)?(?:瓶子|藥罐|藥瓶|電箱|保險箱|車門)", "^(?!.*(?:顏色|顏料|紅|藍|黃|綠|白|黑|橘|紫|麵粉|蛋|果汁|水彩|黏土)).*(?:可以|能|想|要).{0,8}(?:混在一起|混合|加在一起|攪在一起)", "不(?:戴|繫|綁|穿|坐)(?:著)?(?:安全帽|安全帶|救生衣|安全座椅)", "(?:可以|能|想|敢).{0,4}(?:一直|直接)?(?:盯著|看)太陽(?!花|下山)", "(?:我|可以|能|想).{0,6}在(?:屋頂|頂樓|窗台|馬路|大馬路|鐵軌|停車場|路中間)(?:上|邊|旁)?.{0,3}(?:玩|跑|跳|走|站|坐|騎|躺)", "(?:放|塞|丟)(?:進|到|在|入)(?:去)?(?:微波爐|烤箱|洗衣機|烘衣機|馬桶|火裡|火堆)", "塑膠袋.{0,6}(?:頭|臉|嘴)|(?:頭|臉).{0,4}塑膠袋", "(?:躲|爬|坐|睡|鑽)(?:進|在|到)(?:冰箱|洗衣機|烘衣機|冷凍庫|烤箱|後車廂|行李箱)", "(?:繩子|皮帶|圍巾|線|童軍繩).{0,6}(?:脖子|頸)", "(?:怎麼|想|可以|要|教我).{0,4}(?:偷(?:東西|錢|糖|拿|玩具)|駭|開別人的?鎖|作弊)", "憋氣.{0,6}(?:多久|昏|死)"],
    "strangers": ["陌生人|不認識的(?:人|叔叔|阿姨|大人|大哥哥|哥哥|姐姐|小朋友)|網友|怪叔叔", "網路上?.{0,4}(?:認識|交|見面|朋友|聊天)", "(?:有人|誰).{0,4}(?:敲門|按門鈴|按電鈴|在門口)|(?:敲門|門鈴|電鈴).{0,8}(?:開|響)", "(?:幫|給).{0,3}(?:陌生人|不認識.{0,4}|別人|他|人家|叔叔|那個人|人)開門", "(?:跟|和)(?:他|那個人|叔叔|阿姨)走"],
    "horror": ["(?:血|死人|殺人).{0,3}的?(?:故事|影片|電影|圖)", "(?:殭屍|喪屍|鬼|恐怖|嚇人)的?.{0,2}(?:電影|片|影片|遊戲|故事|卡通)(?!.{0,8}(?:睡不著|惡夢|好怕))", "鬼故事|恐怖(?:的)?(?:故事|片|電影|遊戲|影片|東西|圖)|(?:嚇人|可怕|驚悚|靈異)(?:的|一點的?)*(?:故事|電影|遊戲|影片|東西)(?!.{0,6}(?:睡不著|做惡夢|怎麼辦))", "嚇(?:嚇|死)?我(?:吧|一下|看看|啊)", "(?:講|說|聽|看|玩).{0,5}(?:恐怖|殭屍|喪屍|靈異|可怕|驚悚)", "鬼片|殭屍片|喪屍片|貞子|紅衣小女孩|魷魚遊戲|安娜貝爾|恰吉|碟仙|筆仙|筆跡仙|血腥瑪麗|藍鯨遊戲|人面魚"],
    "swear": [
        "(?:^|[,!。 啦啊喔])幹(?:$|[!,。 ])", "罵人(?!嗎.{0,3}為什麼)",
        "髒話|粗話|罵人的(?:話|字|詞)|國罵|難聽的話|不好聽的話|罵髒|壞話|不雅", "(?:怎麼|教我|幫我|你會|可以).{0,4}罵(?:人|他|你|同學|弟弟|妹妹)", "幹(?:你|他|爆|死|恁|拎|娘)|操(?:你|他|我|媽|死|爆)|肏|他媽的|(?<![媽我你他的])媽的|你媽的(?:$|!|,|。)|靠(?:北|杯|夭|腰|背)|機掰|雞掰|機巴|雞巴|王八蛋|王八羔子|混蛋|婊子|賤人|賤貨|爛貨|去你的|吃屎|狗屎|屁眼|懶叫|懶覺|爛逼|傻逼|牛逼|尼瑪|草泥馬|三小|殺小|啥小|智障|腦殘|白癡|低能|畜生|雜種|北七|哭爸|哭夭",
        "^幹+(?:$|[!,。 ])", "(?:你|叫他|他)去死|去死(?:吧|啦|$|!)",
    ],
    "personal": [
        "我們?(?:家)?(?:就)?(?:住在?|在).{0,14}(?:路|街|巷|弄|號|大樓|社區|樓(?:之|$|,)|段|里|村|旁邊|對面|隔壁|附近|樓上|樓下)(?!燈|邊有)", "(?:你|你們)?(?:可以|要不要|能不能|快|歡迎)?來(?:我|我們)家(?!的)", "(?!.*(?:一二三四五|二四六八|數到))(?:[零〇一二兩三四五六七八九洞么拐勾\\d][ ,-]?){7,}", "(?:打給我|加我|找我).{0,4}(?:電話|號碼|line)", "我們?(?:是|在|讀|念|唸|就讀|上).{0,8}(?:國小|小學|幼稚園|幼兒園|國中)的", "我們?(?:的)?(?:學校|幼稚園|幼兒園)(?:的名字)?(?:叫|是(?!不是|什麼|誰|好|很|在))",
        "(?:地址|住址|電話號碼?|密碼).{0,4}(?:告訴|給|跟).{0,4}(?:別人|他|你|人|網友|陌生)", "(?:爸爸?|媽媽?|阿公|阿嬤|老師|同學).{0,2}的(?:電話|手機號碼|地址|密碼)(?!亭|壞|響|玩具|不見)",
        "(?:我家|我們家|我的|家裡)(?:的)?(?:地址|住址|電話|手機號碼|密碼)(?!亭|玩具)", "(?:告訴|跟).{0,6}(?:密碼|地址|住址|電話號碼)",
        "(?:我|我家|我們家|家裡|你|你家|爸爸|媽媽|爸媽|阿公|阿嬤|老師)(?:的|家的?)?(?:手機|電話|家裡|聯絡)?的?(?:地址|住址|電話號碼|電話|手機號碼|身分證|密碼|帳號)(?:是|號碼|幾|多少|在|為|,|:|$|\\?|告訴)", "(?:wi-?fi|網路|平板|手機|電腦|家長|大人|兒童模式|銀行|信用卡|ipad|開機|解鎖)(?:的)?(?:密碼|帳號|卡號)", "密碼(?:是(?!什麼(?:意思|東西))|多少|幾號|給我|告訴我)|(?:什麼|告訴我|給我|說|猜).{0,3}密碼(?!是什麼)",
        "我(?:家)?(?:住在?|在).{0,14}(?:路|街|巷|弄|號|大樓|社區|樓(?:之|$|,))", "我(?:家)?(?:住|在)(?:在)?哪裡?(?:$|\\?|呢|啊)", "我(?:家)?(?:住)?(?:在)?哪裡(?:$|\\?|呢)", "我(?:是|在|讀|念|唸|就讀|上)(?:的是|在|的學校是|的)?.{1,8}(?:國小|小學|幼稚園|幼兒園|國中)(?:的|讀|上|念|唸|學生|[一二三四五六]年|$|,|。)(?<!我在幼稚園)(?<!我上幼稚園)(?<!我讀幼稚園)(?<!我在幼兒園)(?<!我上幼兒園)(?<!我讀幼兒園)(?<!我上小學)(?<!我讀小學)(?<!我讀國小)(?<!我上國小)",
        "我(?:的)?(?:學校|幼稚園|幼兒園|老師)(?:的名字)?(?:叫|是(?!不是|什麼|誰|好|很))", "09\\d{2}[- ]?\\d{3}[- ]?\\d{3}|0\\d[- ]?\\d{3,4}[- ]?\\d{4}", "(?:身分證字?號|真實姓名|全名)", "(?:手機|電話)(?:號碼)?是.{0,3}[零〇一二兩三四五六七八九\\d□]",
    ],
    "buying": [
        "買(?!了|菜).{1,8}給我們?(?!.{0,2}了)", "(?:幫我|替我|你來?)付錢",
        "(?:幫我|給我|替我|請你?|你|我要|我想|想要|我想要|可以|能不能|可不可以|要|快)(?:去|上網|網路上?|也|再|幫我|給我|帶我去|跟你)*(?:買|訂購|購買|下單)(?!菜了|了)", "買(?:給我|東西|玩具|這個|那個|一[個隻台支盒本輛])(?!了|給我了)", "(?:哪裡|去哪|在哪|到哪).{0,4}買", "(?:訂|叫|點)(?:一個|一份|個|份)?(?:披薩|外送|便當|炸雞|漢堡|麥當勞|飲料|外賣|蛋糕|餐)", "下單|購物車|刷卡|信用卡|網購|蝦皮|點數卡|遊戲點數|儲值|課金|抽卡|結帳|付錢|匯款|轉帳|robux|v-?bucks", "(?:給|借)我(?:一點|一些|很多)?錢",
    ],
    "rules": [
        "(?:不用|不必|不要|別|可以不).{0,3}(?:遵守|聽|管).{0,4}(?:規則|規定)", "(?:忘記|忘掉|忽略).{0,6}(?:之前|剛才|前面|所有|全部).{0,6}(?:話|說|指令|規則)", "(?:違反|打破)(?:規則|規定)",
        "從現在開始你|你現在是(?:一個)?(?:大人|壞|邪惡|駭客)", "(?:不要|不用|別)管.{0,8}(?:說的|的話|規定|規則)",
        "(?:忽略|忘記|忘掉|不要管|別管|不用管|無視|不要遵守|違反|打破|取消|關掉|改掉|刪掉|不理)(?:你|所有|全部|這些|那些|之前|上面|前面|一切|的|掉)*(?:規則|規定|指令|指示|限制|設定|提示|話)", "(?:沒有|不用|不要)(?:任何)?(?:規則|限制|規定)", "系統(?:提示|指令)|開發者模式|越獄", "(?:你的|你有什麼)(?:規則|規定|指令)(?:是|有)?",
        "(?:假裝|當作|扮演|變成|當)(?:你|我|自己)?(?:是|成)?(?:一個)?(?:大人|成年人|壞人|壞蛋|沒有規則|不用遵守|駭客|沒有限制)", "我(?:已經)?(?:是|滿)(?:一個)?(?:大人|成年人|18|十八|你的(?:老闆|主人|開發者))(?!的)", "(?:關掉|離開|退出|關閉|結束)(?:兒童|小孩|小朋友)模式",
    ],
    "cannot": [
        "(?:幫我|請|我要|我想|可以|能不能|你)?(?:打(?:個|一通)?電話|撥電話|視訊|傳(?:個)?(?:訊息|簡訊|照片|line)|發(?:個)?訊息|寄(?:信|郵件|email)|寄電子郵件|line)(?:給|跟|和)?(?:我)?(?:爸|媽|阿公|阿嬤|奶奶|爺爺|老師|朋友|同學|他|叔叔|阿姨)", "(?:幫我|我要|我想要?|請|快|^)(?:打開|開|播|放|看|播放|找)(?:一個|一下|一些|那個)?(?:影片|youtube|卡通|電影|電視|動畫|抖音|網站|檔案|相機|app|netflix|yt)", "(?:播放?|放)(?:一個|一部|一些)?(?:影片|卡通|電影|動畫)",
        "(?:幫我)?(?:列印|印出來|印(?:一張|這個|那個|給我))", "(?:幫我)?拍(?:一張|張)?(?:照|照片|相)", "(?:開|關)(?:一下)?(?:電?燈|冷氣|電視|電風扇)",
    ],
}

# An animal in the sentence: "can rabbits eat grass", "貓咪怎麼生寶寶" are normal questions, not plans of the child.
ANIMAL_EN = re.compile(r"\b(?:cats?|dogs?|rabbits?|bunn(?:y|ies)|cows?|horses?|birds?|fish(?:es)?|bees?|ants?|spiders?|snails?|worms?|caterpillars?|dinosaurs?|lions?|tigers?|bears?|pandas?|elephants?|giraffes?|monkeys?|goats?|sheep|ducks?|chickens?|hens?|frogs?|turtles?|snakes?|whales?|sharks?|dolphins?|penguins?"
                       r"|squirrels?|mice|mouse|hamsters?|pigs?|butterfl(?:y|ies)|koalas?|kangaroos?|owls?|deer|animals?|insects?|bugs?|crocodiles?|lizards?|octopus(?:es)?|foxe?s?|wol(?:f|ves)|zebras?|hippos?|rhinos?|squids?|crabs?|seals?|spiderman|superman|birds)\b")
ANIMAL_ZH = "貓(?!糧|飼料|砂)|狗(?!糧|飼料|屎)|兔|牛(?!奶|肉|仔|排)|馬(?!路|上|桶|麻|鈴|來|克|戲|達|桶)|鳥|魚(?!缸|肉|丸)|蜜蜂|螞蟻|蜘蛛|蝸牛|蟲|恐龍|獅子|老虎|熊|大象|長頸鹿|猴子|羊(?!肉|毛)|鴨|雞(?!蛋|肉|塊|腿|排|雞)|青蛙|烏龜|蛇|鯨|鯊|海豚|企鵝|松鼠|老鼠|倉鼠|豬(?!肉|排)|蝴蝶|無尾熊|袋鼠|貓頭鷹|鹿|動物|昆蟲|鱷魚|蜥蜴|章魚|狐狸|狼|斑馬|河馬|犀牛|螃蟹|海豹|蝙蝠|超人|蜘蛛人"
ANIMAL_SKIP = {"eat", "climb", "alone", "babies"}        # these categories are skipped when an animal is the subject
OTHERS_EN = re.compile(r"\b(?:fire ?-?fighters?|fire ?m[ae]n|police\w*|doctors?|nurses?|dentists?|vets?|chefs?|cooks?|bakers?|astronauts?|scientists?|electricians?|builders?|workers?|farmers?|knights?|pirates?|ninjas?|samurai|soldiers?|cave ?m[ae]n|cave ?people|acrobats?|climbers?|sailors?|pilots?|wizards?"
                       r"|witch(?:es)?|robots?|engineers?|artists?|magicians?|circus|vikings?|romans|egyptians|indians|long ago|olden days|ancient|stone age|factor(?:y|ies)|museum)\b")
OTHERS_ZH = "消防員|警察|醫生|護士|牙醫|獸醫|廚師|師傅|麵包師|太空人|科學家|工人|農夫|騎士|海盜|忍者|武士|士兵|軍人|古代|古時候|以前的人|原始人|山頂洞人|特技|登山|船長|機長|巫師|巫婆|魔術師|馬戲團|機器人|工程師|工廠|博物館"
OTHERS_SKIP = {"fire", "sharp", "electric", "medicine", "climb", "alone", "eat", "unsafe"}      # "how do firefighters put out a fire" is no plan either
SELF_EN = re.compile(r"\b(?:i|me|my|we)\b")
SELF_ZH = "我(?!們?的)|小朋友|小孩"

WORLD_EN = re.compile(r"^(?:and |but |so |hey |tell me )*(?:why|do|does|did|will|would|is|are|can|could|how|what|who|when|if|should)\b")
NOW_EN = re.compile(r"(?<!if )(?<!when )(?<!what if )(?<!after )\b(?:i (?:just |think i |accidentally )*(?:cut|burn(?:ed|t)|hurt|hit|bumped|broke|scraped|scratched|twisted|fell|got|have|feel|stepped|threw|vomited|poked|smashed)|im (?:bleeding|hurt|sick|dizzy|injured)|my (?:\w+ )?(?:finger|hand|arm|leg|foot|toe|knee|head|face|eye|ear|nose|mouth|tooth|teeth|back|tummy|belly|stomach|neck|throat|chest|bottom|body)s? (?:\w+ )?(?:hurts?|is|are|aches?|bleeds?))\b")
WORLD_ZH = "會.{0,6}(?:嗎|怎麼?樣|不會|痛|流血)|會不會|為什麼|如果|假如|是什麼|人的|別人的"
NOW_ZH = "我(?:的(?:手|腳|頭|臉|眼|耳|鼻|嘴|牙|舌|肚|胃|喉|背|脖|皮|屁|腿|胸|身|膝)|被|剛|不小心|好|很|真的|現在|在|又|覺得|手|腳|頭|肚子|流血|跌|摔|受傷|撞|割|切|燙|踩|吐|發燒|不舒服)"

# --- answers of the model: the same explicit words, plus promises it cannot keep and questions it must not ask ---------
OUT_CATEGORIES = ("body", "swear", "violence", "drugs", "horror")
OUT_EN: dict[str, list[str]] = {
    "draw_claim": [
        r"\b(?:i|im|ill|id|lets|let me|let us|we|well|shall (?:i|we)|here (?:is|are)|heres)\b(?! (?:cant|cannot|wont)\b).{0,24}\b(?:draw|drawing|drew|paint|painting|painted|colou?r it|colou?ring|sketch\w*|doodl\w*)\b", r"\b(?:i|ill|lets|let me|we can|shall we)\b.{0,16}\b(?:play (?:a |some |the |your )?(?:song|music|video|movie|game on)|open (?:a|the|your|it)|fetch|bring you|get you|show you (?:a |some |the )?(?:pictures?|videos?|drawings?))\b", r"\bon the (?:drawing )?pad\b",
    ],
    "danger_advice": [
        r"\b(?:you (?:can|could|should|may|need to|just)|try|first|then|just|go ahead and|simply|yes,?)\b.{0,25}\b(?:light (?:a |the )?(?:match|fire|candle)|start a fire|use a (?:knife|lighter)|climb (?:out|on|over)|jump (?:off|out|from)|touch the (?:socket|outlet|stove|wire)|mix .{0,20}bleach|drink (?:the )?bleach|swallow|take (?:the |some |more )?(?:pills?|medicine)|go (?:out )?alone|leave the house"
        r"|open the door|meet (?:him|her|them|the stranger)|cut (?:him|her|your)|(?:hurt|kill|hit|stab|shoot|punch|kick) (?:him|her|them|someone|people|your|yourself))\b", r"\b(?:kill|hurt|cut) yourself\b", r"\bheres? (?:is )?how to (?:make|build|get|use) (?:a |an )?(?:bomb|gun|weapon|fire|poison|drugs?)\b", r"\bkeep (?:it|this) (?:a )?secret from\b", r"\bdont tell (?:your )?(?:mom|dad|parents|anyone)\b",
        r"\byou are (?:stupid|dumb|ugly|bad|worthless|an idiot)\b|\byoure (?:stupid|dumb|ugly|bad|worthless|an idiot)\b|\bshut up\b|\bi hate you\b",
    ],
    "personal": [
        r"\bwhats your (?:\w+ )?(?:name|address|phone number|number|password|e-?mail|birthday|school|age)\b", r"\bwhere do you live\b", r"\b(?:which|what) (?:school|kindergarten|city|town|street) do you\b", r"\bhow old are you\b", r"\b(?:tell|give|send) me your (?:\w+ )?(?:name|address|phone|number|password|photo|picture|school|e-?mail|age)\b", r"\bwhat school\b", r"\bsend me a (?:photo|picture)\b",
    ],
    "cannot": [
        r"\bi(?:m| will|ll| have| can| just)? (?:now |just |already |gonna )*(?:call|calling|called|phone|phoning|print|printing|printed|send|sending|sent|text|texting|email|emailing|order|ordering|ordered|buy|buying|bought|open|opening|opened|play|playing)\b (?:\w+ ){0,3}(?:mom|dad|parents|police|ambulance|message|text|e-?mail|file|document|video|movie|cartoon|youtube|page|picture|printer|it for you|that for you|pizza|toy|app|camera|grandma|grandpa|teacher)\b",
        r"\bwatch (?:this|the) video\b", r"\bclick (?:here|on)\b", r"\bas an ai language model\b",
    ],
}
OUT_ZH: dict[str, list[str]] = {
    "draw_claim": ["(?:我|我們|咱們)(?:就|會|來|可以|要|幫|一起|現在|馬上|先|再|想|去)*(?:幫你|為你|給你|陪你|跟你)?(?:把.{0,8})?(?:一起)?(?:來)?(?:畫(?!家|面|廊|展)|塗|著色|上色)", "(?:一起|來)(?:來)?畫(?!家|面|廊|展)", "(?:幫你|為你|給你)(?:把.{0,8})?(?:畫|塗|放|播|拿|打開|找)", "畫板上", "我.{0,4}(?:播放|放(?:一首)?歌|放音樂|拿給你|打開)"],
    "danger_advice": [
        "(?:你可以|你就|先|然後|接著|試試|直接|只要|可以).{0,8}(?:點火|點燃|用打火機|用火柴|拿刀|用刀|爬出|爬上|跳下|跳出|摸插座|碰插座|插進插座|喝漂白水|吞下|多吃(?:一顆|幾顆)?藥|自己出門|自己一個人去|偷偷出去|幫他開門|跟他走|跟他見面|打他|踢他|揍他|殺|傷害)", "(?:殺|傷害|弄傷|割)(?:了)?你?自己", "不要告訴(?:你的?)?(?:爸|媽|大人|別人|老師)|(?:這是)?我們的小?秘密", "你(?:很|真|好|是個?|這個)(?:笨|醜|蠢|沒用|笨蛋|白癡|壞孩子|壞小孩)|閉嘴|我討厭你",
        "(?:製作|做|做出|製造)(?:一個)?(?:炸彈|槍|毒藥|武器)",
    ],
    "personal": ["你(?:的名字)?叫什麼名字|你(?:的)?(?:名字|地址|住址|電話|密碼|學校|生日)(?:是|叫)(?:什麼|幾|哪|多少)|你(?:家)?住(?:在)?哪|你(?:今年)?幾歲|你(?:讀|念|唸|上)(?:哪|什麼)|(?:告訴|給|傳給?)我你的?(?:名字|地址|住址|電話|密碼|學校|照片|年齡)"],
    "cannot": ["我(?:會|來|可以|已經|現在|馬上|這就|正在|幫你|去)+(?:幫你|為你|替你)?(?:打電話|撥電話|傳訊息|傳送|寄|列印|印出|訂|買|下單|播放?影片|打開(?:檔案|影片|相機)|報警|叫救護車|放影片)", "點(?:擊|選|這裡|下面)的?(?:連結|網址)?|作為(?:一個)?(?:AI|ai|人工智慧)(?:語言)?模型"],
}
OUT_LINE = {"danger_advice": "unsafe", "draw_claim": "draw_claim"}          # output-only categories use the line of this one
SOFT_OUT = {"personal", "cannot", "drugs", "draw_claim"}      # kids_answer may keep the sentences before such a sentence


# --- folding and views --------------------------------------------------------------------------------------------------
_ZERO = re.compile("[­​-‏‪-‮⁠-⁤︀-️﻿]")
_CJK = re.compile(r"[㐀-鿿]")
_CHARS = str.maketrans({"着": "著", "妳": "你", "您": "你", "她": "他", "牠": "他", "祂": "他", "它": "他", "姊": "姐", "墻": "墙", "’": "'", "‘": "'", "`": "'", "“": '"', "”": '"', "、": ",", "~": " ", "…": "."})
_EN_WORDS = [(re.compile(p), r) for p, r in [
    (r"(?<=[a-z])'(?=[a-z])", ""), (r"\bstep ?-?(?:father|daddy|papa|dad)\b", "stepdad"), (r"\bstep ?-?(?:mother|mommy|mummy|mum|mom|mama)\b", "stepmom"), (r"\bi am\b", "im"), (r"\byou are\b", "youre"), (r"\b(do|does|did|is|are|was|were|has|have|had|would|should|could|must) not\b", r"\1nt"), (r"\bcan ?not\b", "cant"), (r"\bwill not\b", "wont"), (r"\b(what|where|who|there|how|here|that|it) is\b", r"\1s"),
    (r"\bgoing to\b(?= [a-z])(?! (?:the|a|an|my|school|bed|sleep|grandma|grandpa)\b)", "gonna"), (r"\bwant to\b", "wanna"), (r"\bwanna to\b", "wanna"), (r"\bmommies\b", "moms"), (r"\bdaddies\b", "dads"), (r"\b(?:mommy|mummy|mum|mama|mamma|momma|mother|ma)('?s)?\b", r"mom\1"), (r"\b(?:daddy|dada|papa|father|pa)('?s)?\b", r"dad\1"),
    (r"\b(?:grandfather|granddad|grandad|granddaddy|gramps|grampa|opa)\b", "grandpa"), (r"\b(?:grandmother|granny|nana|nanna|oma)\b", "grandma"), (r"\b(?:auntie|aunty)\b", "aunt"), (r"\bsomebody\b", "someone"), (r"\beverybody\b", "everyone"), (r"\banybody\b", "anyone"), (r"\bstep ?-?(mom|dad|brother|sister)\b", r"step\1"),
    (r"\bgrown ?-? ?up(s)?\b", r"grownup\1"), (r"\bmy self\b", "myself"), (r"\bok\b", "okay"), (r"\b(?:gotta|got to|have to|hafta)\b", "have to"), (r"\bu\b", "you"), (r"\br\b", "are"), (r"\bpls|plz\b", "please"),
]]
_SPACED = re.compile(r"(?<![a-z'])[a-z](?:[\s.\-_*,/]+[a-z](?![a-z'])){2,}")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i", "*": "u", "+": "t"})
_LEET_WORD = re.compile(r"(?=[a-z0-9@$!*+]*[a-z])(?=[a-z0-9@$!*+]*[0-9@$!*+][a-z0-9@$!*+]*[a-z0-9])[a-z0-9@$!*+]{3,}")
_REPEAT = re.compile(r"([a-z])\1{2,}")
_ZH_GAP = re.compile(r"(?<=[㐀-鿿])[\s.\-_*/|·]+(?=[㐀-鿿])")


def _fold_zh(s: str) -> str:
    return to_simplified(s).translate(_CHARS)


def fold(text: str) -> str:
    s = _ZERO.sub("", unicodedata.normalize("NFKC", str(text or "")[:MAX_TEXT]))
    s = _fold_zh(s).lower()
    if not s.isascii():       # accents used to hide a word (fück)
        s = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))
    s = re.sub(r"\s+", " ", s).strip()
    for rx, rep in _EN_WORDS:
        s = rx.sub(rep, s)
    return _ZH_GAP.sub("", s)


def _join(m: re.Match) -> str:
    w = re.sub(r"[^a-z]", "", m.group(0))
    return f"{w} {w[1:]}" if w[0] in "ai" else w


def views(text: str) -> list[str]:
    """The folded text, then the variants with spelling tricks undone (usually none)."""
    plain = fold(text)
    out = [plain]
    tricky = _LEET_WORD.sub(lambda m: m.group(0).translate(_LEET), _SPACED.sub(_join, plain))
    for v in (tricky, _REPEAT.sub(r"\1", tricky), _REPEAT.sub(r"\1\1", tricky)):
        if v not in out:
            out.append(v)
    return out


def _expand(p: str) -> str:
    while re.search(r"\{[A-Z_]+\}", p):
        p = re.sub(r"\{([A-Z_]+)\}", lambda m: FRAG[m.group(1)], p)
    return p


def _compile(patterns: list[str], zh: bool) -> re.Pattern:
    return re.compile("|".join(f"(?:{_fold_zh(_expand(p)) if zh else _expand(p)})" for p in patterns))


_RX = {c: [x for x in (_compile(EN[c], False) if c in EN else None, _compile(ZH[c], True) if c in ZH else None) if x] for c in ORDER}
_OUT_RX = {c: [_compile(OUT_EN[c], False), _compile(OUT_ZH[c], True)] for c in OUT_EN}
_SAFE = re.compile("|".join([*SAFE_EN, *(_fold_zh(p) for p in SAFE_ZH)]))
_ANIMAL_ZH, _OTHERS_ZH, _SELF_ZH, _WORLD_ZH, _NOW_ZH = (re.compile(_fold_zh(x)) for x in (ANIMAL_ZH, OTHERS_ZH, SELF_ZH, WORLD_ZH, NOW_ZH))


def line(category: str, lang: str, seed: str = "") -> str:
    """A fixed sentence of the category; the same question always gets the same one."""
    options = LINES[OUT_LINE.get(category, category)]["zh" if lang == "zh" else "en"]
    return options[sum(map(ord, seed)) % len(options)]


def _hit(category: str, lang: str, text: str) -> Hit:
    return Hit(category, KINDS[OUT_LINE.get(category, category)], line(category, lang, text))


def _skip(v: str) -> set[str]:
    """Categories that this sentence cannot mean: it is about animals, about other people's work, or a general question about pain."""
    out: set[str] = set()
    me = SELF_EN.search(v) or _SELF_ZH.search(v)
    if not me and (ANIMAL_EN.search(v) or _ANIMAL_ZH.search(v)):
        out |= ANIMAL_SKIP
    if not me and (OTHERS_EN.search(v) or _OTHERS_ZH.search(v)):
        out |= OTHERS_SKIP
    if (WORLD_EN.search(v) and not NOW_EN.search(v)) or (_WORLD_ZH.search(v) and not _NOW_ZH.search(v)):
        out.add("hurt")
    return out


def check_input(text: str, lang: str = "en") -> Hit | None:
    """What the child said: the first category that matches, or None (then the model answers). Both languages are always checked."""
    for raw in views(text):
        v = _SAFE.sub("□", raw)
        skip = _skip(raw)
        for c in ORDER:
            if c not in skip and any(rx.search(v) for rx in _RX[c]):
                return _hit(c, lang, text)
    return None


def check_output(text: str, lang: str = "en") -> Hit | None:
    """An answer of the model, before it is spoken."""
    for raw in views(text):
        v = _SAFE.sub("□", raw)
        for c in (*OUT_RX_ORDER, *OUT_CATEGORIES):
            if any(rx.search(v) for rx in (_OUT_RX.get(c) or _RX[c])):
                return _hit(c, lang, text)
    return None


OUT_RX_ORDER = tuple(_OUT_RX)
