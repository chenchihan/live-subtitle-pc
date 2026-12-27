"""CI：拿真的 build 23 跑更新程式"""
import hashlib, os, subprocess, time, zipfile
from pathlib import Path
import psutil
new = Path("dist/LiveSubtitle")
H = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
zipfile.ZipFile("base/LiveSubtitlePC.zip").extractall("裝 在這裡")
d = Path("裝 在這裡/LiveSubtitle").resolve()


def up(x):
    r = subprocess.run([str(Path("LiveSubtitle-Update.exe").resolve()), "/quiet", "/dir", str(x)], capture_output=True, timeout=120)
    print("更新程式", r.returncode, r.stdout.decode("utf-8", "replace") or r.stdout, flush=True)
    return r.returncode


names = [n for n in zipfile.ZipFile("update.zip").namelist()]
before = {n: H(d / n) for n in names if (d / n).exists()}
b = d / "_internal/assets/build.txt"
b.write_text("20"); assert up(d) == 2, "太舊的版本要擋下"
b.write_text("23")
# 有檔案被鎖住：要失敗並還原
lk = d / "_internal/websockets-17.4.dist-info/RECORD"
import msvcrt
f = open(lk, "r+b"); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 100)
assert up(d) == 3
msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 100) if f.seek(0) == 0 else None; f.close()
bad = [n for n in before if n != "_internal/assets/build.txt" and H(d / n) != before[n]]
assert not bad, bad
# 程式開著也能更新
p = subprocess.Popen([str(d / "LiveSubtitle.exe")]); time.sleep(12)
assert p.poll() is None
assert up(d) == 0
time.sleep(1)
assert not [q for q in psutil.process_iter(["exe"]) if (q.info["exe"] or "").startswith(str(d))]
for q in new.rglob("*"):
    if q.is_file():
        assert H(q) == H(d / q.relative_to(new)), q
# 再更新一次：內容都一樣，只會略過，不會再多一份備份
n = len(list((d / "_更新備份").iterdir())); assert up(d) == 0 and len(list((d / "_更新備份").iterdir())) == n
assert list((d / "_更新備份").rglob("LiveSubtitle.exe"))
# 新版真的開得起來，也會記下安裝位置
p = subprocess.Popen([str(d / "LiveSubtitle.exe")]); time.sleep(15)
assert p.poll() is None
i = Path(os.environ["LOCALAPPDATA"], "LiveSubtitlePC", "install.txt")
print("安裝位置", i.read_text(encoding="utf-8")); assert Path(i.read_text(encoding="utf-8")) == d
p.kill()
print("更新程式測試通過", Path("LiveSubtitle-Update.exe").stat().st_size)
