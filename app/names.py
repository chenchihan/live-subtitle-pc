"""人名、暱稱、遊戲 ID 照原文顯示，不要硬翻；只有一個單字的句子直接顯示。"""
import re

from . import kspace, phrases

# 後面接敬稱、但不是人名的詞
_NOT_KO = set("형 누나 언니 오빠 선생 사장 손 고객 부모 어머 아버 할머 할아버 아드 따 하느 하나 스 회원 여러분 길드장 길드원 총군 "
              "힐러 탱커 딜러 팀장 대표 부장 과장 교수 기사 의사 간호사 작가 감독 선배 후배 유저 운영자 관리자 방장 파티장 혈맹원 맹주 군주 아저 아가 날 글 솜 말 모 마음".split())
_KO = re.compile(r"(?<![가-힣])([가-힣]{2,4})(?=(?:님|씨| 씨)(?![가-힣]{3}))")
_JA = re.compile(r"([\u4e00-\u9fff\u30a1-\u30f6ー]{2,8})(?=(?:さん|くん|君|ちゃん|さま|様))")
_NOT_JA = {"皆", "皆様", "お客", "客", "母", "父", "兄", "姉", "奥", "神"}
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_'-]*[A-Za-z0-9]")
_CAP = re.compile(r"(?<=[a-z,;:] )([A-Z][a-z]{2,}(?: [A-Z][a-z]{2,})?)")
# 英文裡大寫、但應該要翻的詞
_NOT_EN = set("""Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August
September October November December English Korean Korea Japanese Japan Chinese China Taiwan Taiwanese America American
French France German Germany Spanish Spain British Britain England Europe European Asia Asian Africa Russia Russian
India Indian God Christmas Internet Mom Dad Mr Mrs Miss Sir Doctor President King Queen Boss Guild""".split())

# 韓文單字短回應：常用的直接給中文
_KO_WORDS = dict(p.split("=") for p in """네=嗯 넵=好 넹=好 예=是 응=嗯 어=嗯 음=嗯… 아=啊 오=喔 와=哇 우와=哇 헐=傻眼 아니=不是 아뇨=不是 아니요=不是 아니오=不是
맞아=沒錯 맞아요=沒錯 그래=好 그래요=好 그치=對吧 그렇지=沒錯 진짜=真的 진짜요=真的嗎 정말=真的 왜=為什麼 왜요=為什麼 뭐=什麼 뭐야=什麼啊 뭐지=什麼啊
누구=誰 어디=哪裡 언제=什麼時候 얼마=多少 잠깐=等一下 잠깐만=等一下 잠깐만요=等一下 잠시만요=等一下 빨리=快點 가자=走吧 갑시다=走吧 고고=衝 오케이=OK 오케=OK
좋아=好 좋아요=好 대박=太扯了 제발=拜託 미안=抱歉 죄송=抱歉 감사=謝謝 고마워=謝謝 안녕=你好 여보세요=喂 여기=這裡 저기=那裡 거기=那裡 지금=現在 이제=現在 다시=再一次
조심=小心 준비=準備 시작=開始 하나=一 둘=二 셋=三 끝=結束 됐어=好了 됐다=好了 아이고=哎呀 아씨=可惡 그만=停 도망=快跑 뒤=後面 앞=前面 왼쪽=左邊 오른쪽=右邊 형=哥 형님=大哥 누나=姊 언니=姊 오빠=哥""".split())
_KO_END = re.compile(r"(?:요|자|해|다|지|네|까|라|게|면|고|서|죠|니|야|아|어|워|봐|줘|와|마|래|데|님|씨|들|만|도|은|는|을|를|이|가|에|로)$")


_COMMON = set("""okay yes yeah boss raid guild healer healing tank tanker buff heal tele teleport party let let's go come here there now
wait stop please thank thanks sorry hello hey good nice the and you your what where when why how this that all one two three run
kill dead die back left right attack move time start ready item drop kingdom server channel voice mic discord""".split())


_EN_WORDS = dict(p.split("=") for p in """she=她 he=他 it=它 they=他們 we=我們 you=你 me=我 him=他 her=她 them=他們 us=我們 this=這個 that=那個 these=這些 those=那些
here=這裡 there=那裡 what=什麼 why=為什麼 who=誰 when=什麼時候 where=哪裡 how=怎麼 which=哪個 yes=對 yeah=對 yep=對 no=不 nope=不 not=不是 please=拜託 sorry=抱歉
thanks=謝謝 hello=你好 bye=掰掰 wait=等一下 stop=停 help=救我 run=快跑 left=左邊 right=右邊 back=後退 now=現在 later=等一下 again=再一次 really=真的嗎 maybe=也許 because=因為
and=還有 but=但是 so=所以 or=或者 well=嗯 then=然後 good=不錯 nice=漂亮 great=太好了 bad=糟糕 come=過來 look=你看 see=你看 listen=聽我說 ready=準備好了 done=好了 dead=死了
everybody=大家 everyone=大家 nothing=沒事 something=有東西 nobody=沒有人 sure=當然 exactly=沒錯 never=絕不 always=總是 today=今天 tomorrow=明天 yesterday=昨天
enemy=敵人 enemies=敵人 boss=王 attack=攻擊 heal=補血 healer=補師 buff=增益 debuff=減益 tank=坦克 guild=公會 raid=團本 portal=傳送門 teleport=傳送 tele=傳送 potion=藥水
potions=藥水 mana=魔力 behind=後面 gather=集合 regroup=集合 assemble=集合 retreat=撤退 focus=集火 kill=殺 push=推進 fight=開打 defend=防守 defense=防守 party=隊伍 channel=頻道
monster=怪 monsters=怪 mob=小怪 mobs=小怪 down=下面 up=上面 front=前面 careful=小心 follow=跟上 need=需要 invite=邀請我 castle=城堡 north=北邊 south=南邊 east=東邊 west=西邊
resurrect=復活 revive=復活 stun=暈眩 stunned=被暈了 dodge=閃開 hide=躲起來 trap=陷阱 item=道具 weapon=武器 armor=防具 drop=掉寶 skill=技能 ultimate=大招 level=等級 lag=好卡
lagging=好卡 disconnected=斷線了 charge=衝 engage=開打 base=基地 server=伺服器 player=玩家 players=玩家 target=目標 reset=重置 start=開始 finish=結束 finished=結束了 win=贏了 lose=輸了 lost=輸了
victory=勝利 defeat=輸了 cancel=取消 middle=中間 center=中間 top=上面 bottom=下面 inside=裡面 outside=外面 quick=快點 quickly=快點 hurry=快點 slow=慢一點 faster=快一點 slowly=慢一點
one=一 two=二 three=三 four=四 five=五 six=六 seven=七 eight=八 nine=九 ten=十 perfect=完美 awesome=太強了 amazing=太強了 crazy=太扯了 damn=可惡 clear=清掉了 cleared=清掉了 full=滿了 empty=空的""".split())


def keep_terms(text: str, lang: str):
    """這句裡要照原文顯示的名字 → [(原文, 原文)]，用法和自訂詞庫一樣"""
    out = []
    pairs = []
    if lang == "ko":
        for m in _KO.finditer(text):  # 連敬稱一起換掉，翻譯模型比較不會弄丟
            if m[1] not in _NOT_KO and m[1] not in _KO_WORDS:
                pairs.append((m[1] + text[m.end():m.end() + (2 if text[m.end()] == " " else 1)], m[1]))
        pairs += kspace.called(text)
        # 韓文句裡的英文：像名字或 ID 才保留，一般單字（boss、raid、okay）照常翻成中文
        out += [n for n in _LATIN.findall(text) if len(n) >= 3 and n[0].isupper() and n.lower() not in _COMMON]
    elif lang == "ja":
        out += [n for n in _JA.findall(text) if n not in _NOT_JA]
    elif lang == "en":
        out += [n for n in _CAP.findall(text) if not set(n.split()) & _NOT_EN]
    return list(dict.fromkeys(pairs + [(n, n) for n in out]))


def with_names(text: str, lang: str, terms):
    """人名＋詞庫；詞庫裡有的詞一律照詞庫，不要被當成人名原文照抄（Brogy→布洛基）"""
    known = {a.lower() for a, _ in terms}
    return [p for p in keep_terms(text, lang) if p[1].lower().split("'")[0] not in known] + terms


def single(text: str, lang: str, terms):
    """只有一個單字：回傳要直接顯示的字；需要翻譯就回 None"""
    w = text.strip().strip(".,!?。，！？…~ ")
    if not w or re.search(r"\s", w):
        return None
    for a, b in terms:  # 詞庫優先
        if a.lower() == w.lower():
            return b
    if w.lower() in _EN_WORDS:  # 「She」不是名字
        return _EN_WORDS[w.lower()]
    if _LATIN.fullmatch(w) and len(w) <= 20:
        return w
    if lang == "ko":
        if w in _KO_WORDS:
            return _KO_WORDS[w]
        zh = phrases.whole(text)  # 「땡큐」「노노」：不要當成人名照抄
        if zh:
            return zh
        if re.fullmatch(r"[가-힣]{2,4}", w) and not _KO_END.search(w):
            return w  # 多半是名字
    return None
