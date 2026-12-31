"""自訂詞庫：一行一個「原文=中文」，固定人名、王名、遊戲用語的翻法。"""
import re

# 韓文 MMO 語音常見用語：整理自 Inven 天堂用語集與韓、台兩邊的 HIT2 公告。第一次啟動會自動放進詞庫，可自行修改
GAME_KO = """# 首領
보스=王
필드 보스=野外王
월드 보스=世界王
영지 보스=領地首領
젠=重生
리젠=重生
젠타임=重生時間
젠 시간=重生時間
막타=尾刀
보탐=打王時間
brogy=布洛基
brogi=布洛基
borigy=布洛基
borigi=布洛基
borogi=布洛基
브로기=布洛基
브로지=布洛基
보로기=布洛基
보리기=布洛基
부로기=布洛基
구디=古迪
goody=古迪
gudi=古迪
goodi=古迪
레이드=團戰
파티=隊伍
# 韓式英文
타겟=目標
타깃=目標
어택=攻擊
디펜스=防守
푸시=推進
킬=擊殺
스폰=重生
리스폰=重生
스팟=點位
파밍=刷裝
스킬=技能
스펙=戰力
세팅=配裝
크리티컬=爆擊
포지션=位置
오더=指揮
오더워커
보이스=語音
마이크=麥克風
디코=Discord
디스코드=Discord
힐링=補血
탱킹=坦
파티원=隊友
파티장=隊長
길마=會長
부길마=副會長
엠탐=回魔
리셋=重置
# 中文同音字（中文句子也會套用）
陳曦=晨曦
陳熙=晨曦
晨熙=晨曦
晨希=晨曦
辰曦=晨曦
# 日文遊戲用語
ボス=王
フィールドボス=野外王
ワールドボス=世界王
レイドボス=團戰王
レイド=團戰
ギルド=公會
ギルマス=會長
ギルドマスター=會長
サブマス=副會長
ギルメン=會員
ギルドメンバー=會員
パーティー=隊伍
パーティ=隊伍
ソロ=單人
タンク=坦克
ヒーラー=補師
アタッカー=輸出
ヒール=補血
バフ=增益
デバフ=減益
ヘイト=仇恨
クールタイム=冷卻
リキャスト=冷卻
スキル=技能
スタン=暈眩
リスポーン=重生
リスポ=重生
リポップ=重生
湧き時間=重生時間
ラスアタ=尾刀
ドロップ=掉落
レアドロップ=稀有掉落
アイテム=道具
ポーション=藥水
強化=強化
ガチャ=抽卡
課金=課金
無課金=無課
周回=刷圖
狩り場=練功區
狩場=練功區
レベリング=練等
レベル上げ=練等
カンスト=滿等
サブキャラ=分身
メインキャラ=本尊
サーバー=伺服器
チャンネル=分流
テレポ=傳送
テレポート=傳送
ラグ=延遲
ラグい=很延遲
メンテ=維修
放置=掛機
味方=隊友
攻城戦=攻城戰
同盟=同盟
マウント=坐騎
ペット=寵物
ブロギ=布洛基
ブロギー=布洛基
ボリギ=布洛基
グディ=古迪
# 公會與戰爭
길드=公會
길드장=會長
길드원=會員
혈맹=血盟
혈맹원=盟員
총군=總指揮
성혈=城主盟
반왕=反王勢力
라인=霸主聯盟
중립=中立
연합=聯盟
동맹=同盟
적대=敵對
용병=傭兵
공성=攻城
공성전=攻城戰
수성=守城
쟁=開戰
필드쟁=野外戰
통제=包場
통제 사냥터=包場練功區
막피=亂殺
자리=位置
척살=追殺
뒤치기=偷襲
점사=集火
백업=支援
합류=會合
집결=集合
# 職業與戰鬥
탱커=坦克
탱=坦克
힐러=補師
힐=補血
딜러=輸出
딜=輸出
격수=近戰
어그로=仇恨
버프=增益
디버프=減益
쿨타임=冷卻
광역=範圍技
스턴=暈眩
메즈=控場
무적=無敵
부활=復活
귀환=回城
텔=傳送
순삭=秒殺
전멸=滅團
몹=怪
몰이=拉怪
사냥=打怪
사냥터=練功區
자사=掛機
오토=掛機
# 裝備與成長
득템=撿到寶
드랍=掉落
템=裝備
아이템=道具
물약=藥水
강화=強化
러시=衝裝
터졌=爆掉
안전 강화=安全強化
다이아=鑽石
젬=寶石
거래소=交易所
시세=行情
분배=分配
현질=課金
무과금=無課
과금=課金
뽑기=抽卡
합성=合成
변신=變身
펫=寵物
탈것=坐騎
스킬북=技能書
전투력=戰力
명중=命中
렙업=升級
만렙=滿等
부캐=分身
본캐=本尊
쪼렙=低等
고대 등급=史詩等級
전설 등급=傳說等級
영웅 등급=英雄等級
점검=維修
렉=延遲
튕겼=斷線
접속=上線
잠수=掛網
서버=伺服器
채널=分流
# 縮語（每個詞取一個字）
젠탐=重生時間
쿨탐=冷卻時間
월보=世界王
필보=野外王
길전=公會戰
인던=副本
던전=副本
풀파=滿隊
풀파티=滿隊
파사=組隊打怪
파티 사냥=組隊打怪
솔플=單刷
파밍터=刷寶點
렙=等級
겜=遊戲
즉부=立刻復活
강퇴=踢出
단톡=群組
단톡방=群組
톡방=聊天室
귓말=私訊
귓=私訊
솔까=老實說
솔까말=老實說
강추=超推薦
비추=不推薦
꿀잼=超好玩
노잼=無聊
핵노잼=超無聊
개꿀=超賺
꿀팁=小技巧
멘붕=崩潰
현타=突然覺得空虛
존버=死撐
극혐=超討厭
심쿵=心動
갑분싸=突然冷場
낄끼빠빠=看場合進退
별다줄=什麼都要縮寫
알잘딱깔센=自己看著辦好
알잘딱=自己看著辦
내로남불=雙標
얼죽아=再冷也喝冰美式
갓생=自律的生活
킹받네=氣死我了
킹받=氣死人
어쩔티비=關我什麼事
알바=打工
남친=男友
여친=女友
남사친=男生朋友
여사친=女生朋友
베프=摯友
생파=生日派對
불금=週五狂歡夜
치맥=炸雞配啤酒
혼밥=自己吃飯
셀카=自拍
인싸=社交咖
아싸=邊緣人
프사=大頭照
영통=視訊通話
컴=電腦
폰=手機
# 強化等級
몇 강=加幾
몇강=加幾
삼강=加三
사강=加四
오강=加五
육강=加六
칠강=加七
팔강=加八
구강=加九
십강=加十
3강=加3
4강=加4
5강=加5
6강=加6
7강=加7
8강=加8
9강=加9
10강=加10
11강=加11
12강=加12
13강=加13
14강=加14
15강=加15
# HIT2 專有名詞（台版官方譯名）
히트2=HIT2
조율자의 제단=協調者的祭壇
성물 점령전=聖物佔領戰
난투장=亂鬥場
오리진 서버=原始世界
클래식 서버=平衡世界
테라가드=特拉加德
트리아=特里亞
안겔로스=安葛羅斯
그란디르=科倫蒂爾
인테라=茵特拉
징벌의 흔적=懲罰的痕跡
비탄의 성지=悲嘆聖地
몰락자의 은신처=沒落者藏身處
대해의 마지막 안식처=大海的最後安息處
공허 안개 숲=虛空迷霧之森
타히라둔=塔希拉頓
베누카달=貝努喀達
잠식된=被侵蝕的
오닉스=瑪瑙
뿔피리=號角"""
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_KATA = re.compile(r"[ァ-ヶー]+")
GAME_VER = 7  # 改了上面的清單就 +1，舊使用者會自動補上新詞

# 最容易聽錯又最重要的幾個詞，固定提示給語音辨識
KEY_KO = ["보스", "길드", "레이드", "공성전", "힐러", "탱커"]


def parse(raw: str):
    """回傳 [(原文, 中文)]，長的排前面（避免「공성」先吃掉「공성전」）。# 開頭或格式不對的行略過"""
    out = {}
    for line in (raw or "").splitlines():
        if line.lstrip().startswith("#"):
            continue
        a, sep, b = line.replace("＝", "=").partition("=")
        if not sep and a.strip():  # 只寫名字、沒有等號：照原文顯示
            out[a.strip()] = a.strip()
        elif sep and a.strip() and b.strip():
            if _HANGUL.search(b) and not _HANGUL.search(a):
                continue  # 「中文=韓文」：切換成翻韓文時才用（見 zhko.py）
            out[a.strip()] = b.strip()
    return sorted(out.items(), key=lambda t: -len(t[0]))


_JOSA = "이가은는을를도에로의만과와랑요야좀나"  # 單字詞後面可以接的助詞


def _pattern(term: str):
    # 辨識出來的韓文空格不固定：三個字以上的詞，字和字之間多了空格也算
    t = re.sub(r"\s+", "", term)
    body = (r"\s?" if len(t) >= 3 and _HANGUL.match(t) else r"\s*" if " " in term else "").join(map(re.escape, t)) \
        if _HANGUL.match(t) else re.escape(term)
    if len(t) == 1 and _HANGUL.match(t):
        body += rf"(?=[{_JOSA}]|[^\uac00-\ud7a3]|$)"
    if _KATA.fullmatch(term):  # 片假名要整個詞才算（「ボストン」不是「ボス」）
        body = r"(?<![ァ-ヶー])" + body + r"(?![ァ-ヶー])"
    return re.compile(body, re.I)


def scan(terms, text: str):
    """找出句子裡的詞 → [(開始, 結束, 原文詞, 中文)]。
    韓文詞要從字首開始（避免「온라인」被當成「라인」），或緊接在另一個詞後面（「길드레이드」）"""
    pats = [(_pattern(a), a, b) for a, b in terms]
    out, i, after = [], 0, True
    while i < len(text):
        if after or not (_HANGUL.match(text[i]) and _HANGUL.match(text[i - 1])):
            for p, a, b in pats:
                m = p.match(text, i)
                if m and m.end() > i:
                    out.append((i, m.end(), a, b))
                    i, after = m.end(), True
                    break
            else:
                i, after = i + 1, False
            continue
        i += 1
    return out


def zh_names(zh: str, terms) -> str:
    """中文句子不翻譯，但聽錯的中文名字可以用詞庫改（陳曦=晨曦）"""
    for a, b in terms:
        if len(a) >= 2 and all("\u4e00" <= c <= "\u9fff" for c in a):
            zh = zh.replace(a, b)
    return zh


def hits(terms, text: str):
    """這句話用到的詞"""
    return list(dict.fromkeys((a, b) for _, _, a, b in scan(terms, text)))


# 直接把詞換成中文，NLLB 常會漏掉（實測 16 句只中 6 句）；換成常見縮寫則會原樣保留（16 句全中），翻完再換回來
CODES = ("DNA", "NBA", "CEO", "NPC", "VIP", "GPS")


def mask(text: str, terms):
    """把詞換成代號，回傳 (新句子, [(代號, 中文)])"""
    free = [c for c in CODES if c.lower() not in text.lower()]
    codes, out, pos = {}, "", 0
    for st, en, _, zh in scan(terms, text):
        if zh not in codes:
            if len(codes) >= len(free):
                continue
            codes[zh] = free[len(codes)]
        gap = " " if out and pos == st and out[-1:].isascii() else ""  # 兩個代號不要黏在一起
        out += text[pos:st] + gap + codes[zh]
        pos = en
    return out + text[pos:], [(c, z) for z, c in codes.items()]


def unmask(zh: str, codes):
    """把代號換回指定的中文；有代號被翻掉就回 None"""
    if not all(c in zh for c, _ in codes):
        return None
    tmp = zh
    for i, (c, _) in enumerate(codes):  # 先換成私用字元，避免中文詞裡剛好有代號
        tmp = re.sub(rf"\s*{c}\s*", chr(0xE000 + i), tmp)
    for i, (_, b) in enumerate(codes):
        tmp = tmp.replace(chr(0xE000 + i), b)
    return tmp


def hotwords(raw: str, limit=40) -> str:
    """給語音辨識的提示詞：使用者自己加的韓文詞（內建常用詞太多，全放反而會干擾辨識）"""
    builtin = {a for a, _ in parse(GAME_KO)}
    out = [a for a, _ in parse(raw) if len(a) >= 2 and "," not in a and a not in builtin]
    return ",".join((KEY_KO + out)[:limit])


def with_game_terms(raw: str) -> str:
    """把內建遊戲用語補進詞庫，已經有的詞照使用者的翻法"""
    have = {a for a, _ in parse(raw)}
    new = [ln for ln in GAME_KO.splitlines() if ln.startswith("#") or ln.partition("=")[0].strip() not in have]
    return (raw.strip() + "\n" + "\n".join(new)).strip()
