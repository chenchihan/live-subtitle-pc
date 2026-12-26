"""做更新檔：只放和基準版（build 23）不同的檔案。用法：make_update.py 基準.zip 新資料夾 輸出.zip"""
import hashlib, sys, zipfile
from pathlib import Path
base, new, out = sys.argv[1:4]
new = Path(new)
H = lambda b: hashlib.sha256(b).digest()
z = zipfile.ZipFile(base)
old = {}
for i in z.infolist():
    if not i.is_dir():
        old[i.filename.replace("\\", "/").partition("/")[2]] = (i.file_size, i)
n = 0
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as o:
    for f in sorted(p for p in new.rglob("*") if p.is_file()):
        k = f.relative_to(new).as_posix()
        b = f.read_bytes()
        if k in old and old[k][0] == len(b) and H(z.read(old[k][1])) == H(b):
            continue
        o.writestr(zipfile.ZipInfo(k, (2026, 1, 1, 0, 0, 0)), b, zipfile.ZIP_DEFLATED, 9)
        n += 1
        print("更新", k, len(b))
print(f"共 {n} 個檔案，{Path(out).stat().st_size / 1e6:.1f} MB")
gone = set(old) - {p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file()}
print("舊版多出的檔案（留著無妨）", sorted(gone)[:20])
