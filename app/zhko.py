"""反向翻譯：中文（夾雜英文也可以）→ 韓文。詞庫、常用句、報方位、清理都在這裡，中文模式完全不會用到。"""
import re

from . import glossary, hear, numfix, s2t

_HAN = re.compile(r"[\u3400-\u9fff]")
_KO = re.compile(r"[\uac00-\ud7a3]")
_JUNK = re.compile(r"[\u3400-\u9fff\u3041-\u30fa\u30fc-\u30ff\u1100-\u11ff]+")

# 遊戲用語：中文=韓文玩家的講法。同一行可以用 | 寫多個中文
_RAW = """
恩特里溫=엔트리온
飭令走獸=오더워커
赫爾金=발킨
塔烏洛斯=타우록스
凱隆=카이론
喀勒卡=쿠르카
葛林戴伊摩斯=그림데이모스
拉米亞=라미아
雷米亞=레미아
史萊姆女王=슬라임퀸
貝特里溫=벨트리온
德基=델킨
德賽曼特羅=델세멘트로
里賽曼特羅=리세멘트로
時光行者=타임워커
蜈蚣女王=스콜라펜
雪怪=예티
鯊魚牙船長=캡틴 샤크투스
鯊魚牙=샤크투스
貝努喀達=베누카달
庫爾塔曼=코르타멘
蓋爾裴洛=케르베로
加納亞克=가나야크
薩亞帕倫=사야바룬
亞拉克奈斯=아라크네스
路米亞=루미아
因費爾多斯=인페르도스
克魯斯塔=크루스타
阿爾馬努斯=아르마누스
塔希拉頓=타히라둔
雷奧萊斯=레오렉스
波里曼=폴리멘
摩爾塔納=모르타나
墓庫拉=무쿨라
卡爾扎拉克=칼자라크
薩利爾=사리엘
格溫圖斯=그웬투스
瑪雷莎=말레사
羅德阿拉恩=로드 아라운
阿拉恩=아라운
灰色漁夫=크레이피시맨
陶洛斯=타우루스
亡靈君主=망령 군주
骷髏勳爵=스켈레톤 로드
茱莉亞=율리아
克萊登=크라이튼
奧芬多爾=오펜도르
亞茲拉爾=아즈라엘
赤狼=붉은 늑대
九頭龍=휴드라
深淵捕食者=심연의 포식자
變異體=에덴의 변이체
寶物獵人=보물 사냥꾼
狂暴的=광폭한
增殖的=증식된
公會基地=협동의 전장
首領爭奪戰=토벌의 전장
生存的戰場=생존의 전장
血色裂隙=금단의 균열
跨區地城=공허의 격전지
混沌的曠野=혼돈의 광야
跨區伺服器=인터서버
太初之森=태초의 숲
虛空之城=공허의 성
茵特拉城=인테라 성
朋土納斯=폰투나스
瑞夕提研究室=레시티 연구실
瑞夕提=레시티
金沙之濱=황금 모래 해변
啟示之塔=계시의 탑
黎明殿堂=여명의 전당
安葛羅斯公墓=안겔로스 공동묘지
殉教者之森=순교자의 숲
乾沙荒地=마른 모래 황무지
霜氣高原=서리 숨결 고원
衰敗城牆的殘骸=쇠락한 성곽의 잔해
暗黑蘑菇聚落=암흑 버섯 군락지
萊茵班特的聖戰=라인반트의 성전
波濤之島=파도의 섬
長劍=대검
魔杖=지팡이
雙劍=쌍검
御劍=어검
拳甲=권갑
靈珠=보주
雙槍=쌍권총
石弩=석궁
鐮刀=낫
指令書=지령서
鬪魂=투혼
強化書=강화서
走獸=오더워커
蜈蚣=스콜라펜
史萊姆=슬라임퀸
鯊魚船長=캡틴 샤크투스
野王|野外王=필드 보스
世界王=월드 보스
領地首領=영지 보스
打王時間=보탐
王表=보스 타임표
小王=작은 보스
大王=큰 보스
尾刀=막타
重生時間|復活時間=젠 타임
重生=리젠
復活=부활
晨曦|陳曦|陳熙|晨熙|晨希|辰曦=천시
布洛基|brogy|brogi|borigy|borigi|borogi=브로기
古迪|goody|gudi|goodi=구디
公會戰=길드전
公會|工會=길드
會長=길마
副會長|副會=부길마
會員=길드원
血盟=혈맹
盟主=맹주
盟友=동맹
聯盟=연합
敵對=적
傭兵=용병
攻城戰|攻城=공성전
守城=수성
開戰=쟁
野外戰=필드쟁
包場=통제
霸主聯盟=라인
佔領=점령
號角=뿔피리
補我=힐 해 주세요
補血=힐
補師|補職|奶媽|補血的=힐러
坦克|坦職=탱커
輸出職|打手=딜러
近戰=격수
遠程=원거리
指揮=오더
隊友=팀원
隊長=파티장
滿隊|滿團=풀파
野團=막파
單刷=솔플
私訊|密我=귓말
隊伍|組隊=파티
團戰=한타
集火=점사
控場=메즈
暈眩=스턴
無敵=무적
仇恨=어그로
冷卻=쿨타임
範圍技=광역
拉怪=몰이
小怪|怪物=몹
練功區|練功點=사냥터
練功|打怪|刷怪=사냥
掛機=자사
集合點=집결지
傳送=텔
回城=귀환
偷襲=뒤치기
追殺=척살
滅團|團滅=전멸
秒殺=순삭
技能書=스킬북
坐騎=탈것
寵物=펫
變身=변신
鑽石=다이아
分鑽|分鑽石=다이아 분배
交易所=거래소
課金|儲值=현질
課了=현질했어요
沒魔了|沒魔=마나 없어요
魔量|藍量=마나
cover=엄호
無課=무과금
抽卡=뽑기
掉寶|掉落=드랍
裝備=장비
強化|衝裝=강화
爆擊=크리티컬
藥水=물약
戰力=전투력
滿等=만렙
升級|升等=렙업
分身|小號=부캐
本尊|本帳=본캐
史詩=고대 등급
伺服器=서버
分流=채널
維修|維護=점검
斷線了|斷線=튕겼어요
延遲=렉
上線=접속
攻略=공략
副本=던전
麥克風=마이크
語音=보이스
血量=피
boss timer=보스 타이머
carry=캐리
buff=버프
debuff=디버프
gank=갱
healer=힐러
tank=탱커
boss=보스
"""
# 「王」只有一個字：國王、王先生、王八這些不能當成首領
_KING = re.compile(r"(?<![國国女霸魔帝天親亲稱称姓大小老君])王(?![先小子者爷爺哥姐總总八牌國国位朝道冠室府太妃爵])")


def _load(raw):
    out = {}
    for ln in raw.strip().splitlines():
        ks, _, ko = ln.partition("=")
        for k in ks.split("|"):
            out[k] = ko
    return out


BUILTIN = _load(_RAW)
_OLD = {a for a, _ in glossary.parse(glossary.GAME_KO)}
_cache = ("", None)


def terms(raw: str):
    """內建用語＋使用者詞庫：「中文=韓文」直接用；自己加的「韓文=中文」倒過來用"""
    global _cache
    if _cache[1] is not None and _cache[0] == raw:
        return _cache[1]
    out = dict(BUILTIN)
    for ln in (raw or "").splitlines():
        a, sep, b = (x.strip() for x in ln.replace("＝", "=").partition("="))
        if ln.lstrip().startswith("#") or not a or not b:
            continue
        if _KO.search(b) and not _KO.search(a):
            out[s2t.convert(a)] = b
        elif _KO.search(a) and _HAN.search(b) and a not in _OLD and len(b) >= 2:
            out.setdefault(b, a)
    pats = []
    for a, b in sorted(out.items(), key=lambda t: -len(t[0])):
        p = re.escape(a)
        if a.isascii():
            p = rf"(?<![A-Za-z]){p}(?![A-Za-z])"
        pats.append((re.compile(p, re.I), a, b))
    if "王" not in out:
        pats.append((_KING, "王", "보스"))
    _cache = (raw, pats)
    return pats


def scan(pats, text):
    """[(開始, 結束, 韓文)]，長的優先、不重疊"""
    out, used = [], [False] * len(text)
    for p, _, b in pats:
        for m in p.finditer(text):
            if not any(used[m.start():m.end()]):
                used[m.start():m.end()] = [True] * (m.end() - m.start())
                out.append((m.start(), m.end(), b))
    return sorted(out)


def hits(pats, text):
    return list(dict.fromkeys((text[a:b], ko) for a, b, ko in scan(pats, text)))


def read(text: str, raw: str = "") -> str:
    """辨識結果（多半是簡體）→ 修正數字、轉成台灣繁體；字幕上的原文和詞庫比對都用這個"""
    return hear.fix(s2t.convert(s2t.mandarin(numfix.fix(text, "zh"))), hear.words(raw))


_back = None


def simp(text: str) -> str:
    """給翻譯模型看的簡體：實測兩個模型讀簡體都比讀繁體準"""
    global _back
    if _back is None:
        s2t.warm_up()
        _back = {}
        for k, v in s2t._dicts[0][0].items():
            if len(k) == len(v):
                for a, b in zip(k, v):
                    if a != b:
                        _back.setdefault(b, a)
        _back.update({"裡": "里", "麵": "面", "乾": "干", "著": "着", "髮": "发", "後": "后", "於": "于"})
    return "".join(_back.get(c, c) for c in text)


_NOISE = {"嗯", "啊", "呃", "哦", "喔", "欸", "唉", "額", "我", "的", "the", "i", "a", "um", "uh", "yeah"}  # 雜音最常被寫成這些單字


def wanted(text: str) -> bool:
    """只翻中文、英文和夾雜的句子；韓文、日文不處理"""
    if re.search(r"[\uac00-\ud7a3\u3041-\u30fa]", text):
        return False
    k = _key(text)
    return bool(k) and k not in _NOISE


# ---------- 報方位 ----------
_TAIL = r"(?:[吧喔哦啊啦了呀囉]|一下|好了)*"
_DIR = re.compile(r"(?:大家|我們|全部|快|先|趕快|現在|都)*(?:(往|去|到|回|衝|跑)|(來|過來))?(\d{1,2})[點点](鐘?(?:方向|那邊|這邊|位置)?)"
                  r"(?:(走|去|跑|衝|移動|前進|撤|撤退|過去)|(來|過來)|(集合|會合)|(有人|有敵人|敵人|有怪)|(有王|王在|出王|王出))?" + _TAIL)


def whole(text: str):
    """「往7點走」這種報方位的整句：直接給韓文，數字不會翻錯"""
    m = _DIR.fullmatch(text.strip(" ，。！？,.!?~"))
    if not m or not 1 <= int(m[3]) <= 12:
        return None
    if not (m[1] or m[2] or m[4] or m[5] or m[6] or m[7] or m[8] or m[9]):
        n = f"{m[3]}시"
    else:
        n = f"{m[3]}시" + (" 방향" if "方向" in m[4] else " 쪽" if re.search("[邊置]", m[4]) else "")
        if m[7]:
            n += "에서 모여요" if n.endswith(("방향", "쪽")) else "로 모여요"
        elif m[8]:
            n += "에 적 있어요" if "怪" not in m[8] else "에 몹 있어요"
        elif m[9]:
            n += "에 보스 떴어요" if "出" in m[9] else "에 보스 있어요"
        elif m[2] or m[6]:
            n += ("으로" if n[-1] in "향쪽" else "로") + " 오세요"
        elif m[5] and "撤" in m[5]:
            n += ("으로" if n[-1] in "향쪽" else "로") + " 빠져요"
        elif m[1] or m[5]:
            n += ("으로" if n[-1] in "향쪽" else "로") + " 가요"
    return n + ("?" if re.search(r"[？?嗎]\s*$", text) else "")


# ---------- 常用句 ----------
_SAY = """
你好|哈囉|嗨|大家好|hello|hi=안녕하세요
早安|早|早啊=좋은 아침이에요
晚安=잘 자요
掰掰|拜拜|再見|bye|bye bye|byebye=잘 가요
謝謝|感謝|謝啦|多謝|謝謝你|謝謝大家|thank you|thanks|thank you very much=고마워요
不客氣|不會=천만에요
對不起|抱歉|不好意思|sorry|歹勢|對不起對不起|sorry sorry=미안해요
沒關係|沒事|沒事沒事|沒關係沒關係=괜찮아요
辛苦了|大家辛苦了|辛苦啦|辛苦=수고하셨어요
好|好的|好喔|好啊|好哦|好好|好好好|OK|ok ok|okay|可以|可以啊|可以可以=네, 좋아요
對|對啊|對對|對對對|沒錯|是|是的|是啊|yes=맞아요
嗯|嗯嗯|恩=네
不是|不是啦=아니에요
不要|不行|不可以|no|no no|no no no=안 돼요
不用|不用了|不需要=괜찮아요
真的嗎|真的假的|真的喔|是喔|really=진짜요
真的=진짜예요
為什麼|為啥=왜요
什麼|什麼意思|蛤=뭐라고요
怎麼了|怎樣=왜 그래요
等一下|等等|等一下等一下|等我一下|等我|等等我|wait|wait wait=잠깐만요
快點|快快快|快|快一點|趕快=빨리요
快來|快過來|過來|來來來|大家過來|來這裡=빨리 오세요
王要出了|王快出了|王要重生了|王快重生了=보스 곧 떠요
走吧|走|走走走|出發|let's go|go|go go|go go go=갑시다
衝|衝啊|衝衝衝=돌격
撤退|撤|快撤|快跑|跑|跑跑跑|快跑快跑=빠져요, 빠져요
後退|退後|往後退=뒤로 빠져요
停|停一下|停停停|stop=멈춰요
開始|開始了|開打|開打了=시작해요
準備|準備好了嗎|準備好了沒=준비됐어요?
準備好了|ready=준비됐어요
救我|救命|救一下|help|help me=살려 주세요
補我|補一下|補我一下|快補|快補我|幫我補|補血|補血補血=힐 좀 주세요
我死了|我掛了|死了|掛了=저 죽었어요
我快死了|快死了=저 죽을 것 같아요
小心|小心點|注意|注意一下=조심하세요
集合|大家集合|全部集合=모이세요
王出了|王出來了|王重生了|出王了=보스 떴어요
王死了|王倒了|打完了=보스 잡았어요
敵人來了|有敵人|有人來了=적 왔어요
我回來了|回來了=저 왔어요
我先走了|我先下了|先下了|我先閃了|先走囉|我要下線了=저 먼저 갈게요
我去吃飯|我去吃飯了|我先去吃飯=밥 먹고 올게요
我去上廁所|上個廁所|我去一下廁所=화장실 좀 다녀올게요
我去洗澡|我先去洗澡|我去洗澡了=씻고 올게요
聽得到嗎|聽得到我說話嗎|有聽到嗎|聽得見嗎=제 말 들려요
聽得到|有聽到=잘 들려요
聽不到|聽不到你說話|沒聲音=안 들려요
聽不懂|我聽不懂=못 알아듣겠어요
再說一次|你說什麼|可以再說一次嗎=다시 말해 주세요
我不知道|不知道|不曉得=모르겠어요
知道了|我知道了|了解|收到|瞭解|明白=알겠어요
厲害|好強|太強了|好厲害|強|猛|太猛了|好猛=대박이에요
漂亮|讚|很棒|nice|good job|nice nice|good|太棒了=나이스
恭喜|恭喜恭喜|恭喜你=축하해요
加油|加油加油|大家加油=화이팅
傻眼|真的傻眼|傻眼貓咪=어이없네요
是在哈囉|在哈囉=뭐 하는 거예요
氣死|氣死我了=킹받네
無聊|好無聊=노잼이에요
哈哈|哈哈哈|哈哈哈哈|呵呵=ㅋㅋㅋ
笑死|笑死我了|好好笑=웃겨 죽겠어요
可惜|好可惜|太可惜了=아깝다
糟糕|完了|慘了|完蛋了|死定了=망했다
累死了|好累|好累喔=아, 힘들어요
我好lag|好lag|lag|好卡|我好卡|很卡|我lag了=렉 걸려요
斷線了|我斷線了|我斷線=튕겼어요
他斷線了=그분 튕겼어요
維修了嗎|還在維修=아직 점검 중이에요
誰拿到尾刀|尾刀是誰|誰尾刀|誰尾=막타 누구예요
幾點|幾點打王|王幾點=몇 시예요
還要多久|還有多久=얼마나 남았어요
在哪|在哪裡|哪裡|你在哪|你在哪裡=어디예요
爆了|爆掉了|又爆了|又爆掉了=또 터졌어요
幹|靠|靠北|靠腰|媽的|他媽的|操=아, 씨
"""
_NORM = re.compile(r"[\s，。！？,.!?~～、…'’]+")
_ENDS = re.compile(r"(?<=[^喔哦啊啦囉耶欸])[喔哦啊啦囉耶欸]+$")
_ASKS = {"진짜요", "왜요", "뭐라고요", "왜 그래요", "제 말 들려요", "막타 누구예요", "몇 시예요", "얼마나 남았어요", "어디예요", "뭐 하는 거예요"}


def _key(s):
    return _NORM.sub("", s).lower()


SAY = {_key(k): v + ("?" if v in _ASKS else "") for ks, v in (x.rsplit("=", 1) for x in _SAY.strip().splitlines()) for k in ks.split("|")}


def _one(p):
    k = _key(p)
    return SAY.get(k) or SAY.get(_ENDS.sub("", k))


# 只喊一個詞（中文或英文）
_ONE_WORD = dict(p.split("=") for p in """enemy=적 enemies=적 attack=공격 heal=힐 behind=뒤 focus=점사 retreat=후퇴 kill=죽여 gather=모여요 regroup=모여요 careful=조심해요 debuff=디버프
guild=길드 raid=레이드 portal=포탈 teleport=텔 tele=텔 potion=포션 potions=포션 mana=마나 defend=수비 party=파티 channel=채널 monster=몹 monsters=몹 left=왼쪽 right=오른쪽 back=빠져요
front=앞 follow=따라와요 invite=초대해 stun=스턴 revive=부활 resurrect=부활 help=도와줘요 stop=멈춰요 run=도망가요 ready=준비됐어요 lag=렉 push=밀어요 dodge=피해요
one=하나 two=둘 three=셋 four=넷 five=다섯 six=여섯 seven=일곱 eight=여덟 nine=아홉 ten=열 敵人=적 後面=뒤 前面=앞 左邊=왼쪽 右邊=오른쪽 中間=가운데 上面=위 下面=아래""".split())


def direct(text: str, pats):
    """不用模型就能確定的句子：報方位、常用句、只喊一個用語、「晨曦往7點走」這種叫人過去的"""
    ko = whole(text) or phrase(text)
    if ko:
        return ko
    t = text.strip(" ，。！？,.!?~")
    if t.lower() in _ONE_WORD and not scan(pats, t):  # 詞庫優先
        return _ONE_WORD[t.lower()] + ("?" if re.search(r"[？?]\s*$", text) else "")
    for a, b, w in scan(pats, t)[:1]:
        if a == 0:
            rest = t[b:].lstrip(" ，,、你")
            if not rest:
                return w + ("?" if re.search(r"[？?]\s*$", text) else "")
            go = whole(rest)
            if go:
                return f"{w}, {go}"
    return None


def phrase(text: str):
    """整句（或每一小句）都是常用句才用"""
    ko = _one(text)
    if ko:
        return ko
    ps = [p for p in re.split(r"[，。！？,.!?]+", text) if _key(p)]
    got = [whole(p) or _one(p) for p in ps]
    if len(ps) > 1 and all(got):
        return ", ".join(dict.fromkeys(got))
    return None


_SWEAR = re.compile(r"^(?:幹|靠北|靠腰|靠|媽的|他媽的|操)(?:啊|喔)?[，,。！!\s]+(?=\S)")


def lead(text: str):
    """「幹，又爆掉了」：髒話單獨處理，不然會被翻成「乾」"""
    m = _SWEAR.match(text)
    return ("아 씨, ", text[m.end():]) if m else ("", text)


# ---------- 模型 ----------
def prompt(text: str, pats, topic: str = "", more=()) -> str:
    head = "将以下" + (topic or "网络游戏玩家的语音聊天") + "翻译为韩语，使用口语化的敬语（해요체），注意只需要输出翻译后的结果，不要额外解释。\n\n"
    found = [*hits(pats, text), *more]
    ref = "参考下面的翻译：\n" + "\n".join(f"{simp(a)} 翻译成 {b}" for a, b in found) + "\n\n" if found else ""
    return head + ref + simp(text)


def clean(ko: str, src: str = ""):
    """韓文字幕裡不該有的漢字、假名、未知符號清掉；大半沒翻到就回 None"""
    ko = " ".join(ko.replace("⁇", "").replace("\ufffd", "").split()).strip("\"“”「」")
    left = sum(len(x) for x in _JUNK.findall(ko))
    if left * 3 > len(ko):
        return None
    held = [x for x in re.findall("['\"‘“「]([\u4e00-\u9fff]{2,5})['\"’”」]", ko) if x in s2t.convert(src) or x in src]  # 引號裡翻不出來的名字：照原文
    for i, x in enumerate(held):
        ko = ko.replace(x, chr(0xE100 + i))
    ko = re.sub(r"''|\"\"|‘’|“”|「」|\(\s*\)", "", _JUNK.sub("", ko))
    for i, x in enumerate(held):
        ko = ko.replace(chr(0xE100 + i), x)
    ko = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s{2,}", " ", ko)).strip(" ,")
    if ko.endswith(".") and not ko.endswith("..") and ko.count(".") == 1:
        ko = ko[:-1]  # 字幕句尾不用句號
    if not any(c.isalnum() for c in ko):
        return None
    if _HAN.search(src) and not _KO.search(ko):
        return None  # 中文句子卻沒有翻出韓文
    return ko


_JOSA = [("이", "가"), ("은", "는"), ("을", "를"), ("과", "와")]


def josa(word: str, rest: str) -> str:
    """詞換掉之後，後面的助詞要跟著換（보스이 → 보스가）"""
    c = word[-1:]
    if not _KO.match(c):
        return rest
    tail = (ord(c) - 0xac00) % 28
    if re.match(r"(?:으로|로)(?![가-힣])", rest):
        return ("로" if tail in (0, 8) else "으로") + re.sub(r"^(?:으로|로)", "", rest)
    for a, b in _JOSA:
        if re.match(rf"[{a}{b}](?![가-힣])", rest):
            return (a if tail else b) + rest[1:]
    return rest


def mask(text: str, pats):
    free = [c for c in glossary.CODES if c.lower() not in text.lower()]
    codes, out, pos = {}, "", 0
    for st, en, ko in scan(pats, text):
        if ko not in codes:
            if len(codes) >= len(free):
                continue
            codes[ko] = free[len(codes)]
        out += text[pos:st] + codes[ko]
        pos = en
    return out + text[pos:], [(c, k) for k, c in codes.items()]


def unmask(ko: str, codes):
    if not all(c in ko for c, _ in codes):
        return None
    for c, w in codes:
        parts = ko.split(c)
        ko = parts[0] + "".join(w + josa(w, p) for p in parts[1:])
    return ko


_NUM = {1: "한 하나 일", 2: "두 둘 이", 3: "세 셋 삼", 4: "네 넷 사", 5: "다섯 오", 6: "여섯 육", 7: "일곱 칠", 8: "여덟 팔", 9: "아홉 구", 10: "열 십",
        11: "열한 십일", 12: "열두 십이"}


def lost(src: str, ko: str):
    """中文裡有、韓文卻沒有的數字"""
    have = set(re.findall(r"\d+", ko))
    return [n for n in dict.fromkeys(re.findall(r"\d+", src))
            if len(n) <= 2 and n not in have and not any(w in ko for w in _NUM.get(int(n), "").split())]
