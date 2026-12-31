"""找出沒在用的舊模型和更新備份。只列清單；要不要移、移哪些由使用者決定，而且只進資源回收筒。"""
import sys
from pathlib import Path

from . import models, transcript
from .paths import MODEL_DIR

KEEP = {"ocr"}  # 讀畫面用的小模型，由辨識套件自己管理


def _mb(p: Path) -> float:
    try:
        return sum(f.stat().st_size for f in ([p] if p.is_file() else p.rglob("*")) if f.is_file()) / 1e6
    except OSError:
        return 0


def _backups():
    """更新時留的舊版程式：最新一份留著，萬一要還原"""
    if not getattr(sys, "frozen", False):
        return []
    d = Path(sys.executable).parent / "_更新備份"
    return sorted((x for x in d.glob("build*") if x.is_dir()), key=lambda x: x.stat().st_mtime)[:-1] if d.is_dir() else []


def scan(cfg, backups=None, busy=""):
    """[{name, paths, mb, old}]。old：新版已經不用的；False：只是目前的設定用不到。busy：正在執行的翻譯模型"""
    out = []

    def add(name, paths, old):
        mb = sum(map(_mb, paths))
        if mb >= 5:
            out.append(dict(name=name, paths=paths, mb=mb, old=old))
    using = {busy} - {""} | set(models.needed(cfg["lang"], "audio", models.extras(cfg, "audio"))) | set(models.BASE)
    if not all(models.ready(g) for g in using):
        return []  # 要用的還沒下載齊：舊的先當備用，都不要動
    light = next((k for k in models.HY if models.ready(k)), "")  # 翻譯太慢時換過去的，一定留著
    for d in sorted(MODEL_DIR.iterdir()):
        if d.name in KEEP or d.is_symlink():
            continue
        if d.name not in models.GROUPS:
            add(f"舊版模型 {d.name}", [d], True)
        elif d.is_dir():
            mine = {Path(f) for f in models.GROUPS[d.name][1]}
            stale = [f for f in d.rglob("*") if f.is_file() and f.name != "ok" and f.relative_to(d) not in mine
                     and not f.name.endswith((".part", ".map")) and f.relative_to(d).with_suffix("") not in mine]
            if stale:
                add(f"舊版{models.NAME[d.name]}模型", stale, True)
            if d.name not in using and models.ready(d.name):
                if d.name in models.HY and d.name != light:
                    add("舊版輕量翻譯模型", [d], True)
                elif d.name != light:
                    add(f"{models.NAME[d.name]}模型" + (f"（{models.LLM_NAME[d.name]}）" if d.name in models.LLM else ""), [d], False)
    add("更新前的舊程式備份", _backups() if backups is None else backups, True)
    return out


def remove(items):
    """丟進資源回收筒；移不進去就留著（不會改用永久刪除）。回傳留下來的"""
    left = []
    for it in items:
        # 模型先拿掉「已下載」記號，免得只移走一半卻以為還能用；沒移成功就放回去
        for p in it["paths"]:
            ok = p / "ok"
            was = p.is_dir() and ok.exists()
            if was:
                ok.unlink()
            if transcript.trash([p]):
                if was and p.is_dir():
                    ok.write_text("1")
                left.append(p)
    return left
