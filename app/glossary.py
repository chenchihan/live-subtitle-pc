"""自訂詞庫：一行一個「原文=中文」，固定人名、王名、遊戲用語的翻法。"""
import re

# 韓文 MMO 語音常見用語（按「加入遊戲常用詞」才會放進詞庫，可自行修改）
GAME_KO = """보스=王
레이드=團戰
길드=公會
혈맹=血盟
공성전=攻城戰
사냥터=練功區
힐러=補師
탱커=坦克
득템=撿到寶
다이아=鑽石
강화=強化
버프=增益
리젠=重生"""


def parse(raw: str):
    """回傳 [(原文, 中文)]，長的排前面（避免「공성」先吃掉「공성전」）。# 開頭或格式不對的行略過"""
    out = {}
    for line in (raw or "").splitlines():
        if line.lstrip().startswith("#"):
            continue
        a, sep, b = line.replace("＝", "=").partition("=")
        if sep and a.strip() and b.strip():
            out[a.strip()] = b.strip()
    return sorted(out.items(), key=lambda t: -len(t[0]))


def hits(terms, text: str):
    """這句話用到的詞"""
    found = []
    rest = text.lower()
    for a, b in terms:
        if a.lower() in rest:
            found.append((a, b))
            rest = rest.replace(a.lower(), "\0")
    return found


# 直接把詞換成中文，NLLB 常會漏掉（實測 16 句只中 6 句）；換成常見縮寫則會原樣保留（16 句全中），翻完再換回來
CODES = ("DNA", "NBA", "CEO", "NPC", "VIP", "GPS")


def mask(text: str, found):
    """把詞換成代號，回傳 (新句子, [(代號, 中文)])"""
    free = [c for c in CODES if c.lower() not in text.lower()]
    codes = []
    for (a, b), c in zip(found, free):
        text = re.sub(re.escape(a), c, text, flags=re.I)
        codes.append((c, b))
    return text, codes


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
