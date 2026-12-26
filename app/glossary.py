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

_HANGUL = re.compile(r"[\uac00-\ud7a3]")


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


def substitute(text: str, found) -> str:
    """把原文裡的詞先換成中文，翻譯模型通常會照抄"""
    for a, b in found:
        text = re.sub(re.escape(a), lambda _: b, text, flags=re.I)
    return text


def accepted(zh: str, found) -> bool:
    """換過詞的翻譯可不可用：每個詞都要在，而且沒有殘留韓文"""
    return bool(zh) and not _HANGUL.search(zh) and all(b in zh for _, b in found)
