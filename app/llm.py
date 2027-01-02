"""電腦上的高品質翻譯：Gemma 4（口語、看得懂前後文）或 Hy-MT3 1.8B（輕量），用附的 llama.cpp 伺服器在本機執行。

只開在 127.0.0.1、每次換新的連接埠與金鑰。沒下載模型、載入失敗或逾時就回 None，由呼叫端改用 NLLB。"""
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from . import glossary, gpu, idioms, models, s2t, talk, zhko
from .config import saving

# 伺服器預設會把用過的提示存在記憶體，最多 8GB：關掉。模型只載一份，不要檔案對應＋整理過的各佔一份
EXTRA = ["-cram", "0", "-lm", "none", "--swa-full"]  # swa-full：範例和前文算過就不用重算
_FOREIGN = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3\u3041-\u30fa\u30fc-\u30ff]+")


EMPTY = re.compile(r"''|\"\"|“\s*”|‘\s*’|「\s*」|『\s*』|《\s*》|\(\s*\)|（\s*）|'\s+'(?!\w)|\"\s+\"(?!\w)")


def clean(zh: str, keep=(), src: str = ""):
    """中文字幕裡不該有的東西：未知字符號、沒翻到的韓文、日文。大半沒翻到就回 None。
    keep：要照原文顯示的名字。src：原文；翻不出來的名字、單字（原文裡有、最多兩個）直接顯示原文，不要挖成空白"""
    if src and not re.search("[（(]", src):  # 原文沒有括號：括號裡都是模型自己加的，連還沒寫完的也不要
        zh = re.sub(r"\s*[（(][^（）()]*(?:[）)]|$)", "", zh)
    held = [k for k in keep if k in zh]
    han = len(re.findall("[\u4e00-\u9fff]", zh))
    left = [x for x in dict.fromkeys(_FOREIGN.findall(zh)) if not any(x in k for k in held)]
    if src and len(left) <= 2 and all(x in src and 2 <= len(x) <= 7 for x in left) and sum(map(len, left)) <= han * 2:
        held += left
    for i, k in enumerate(held):
        zh = zh.replace(k, chr(0xE100 + i))
    zh = zh.replace("⁇", "").replace("\ufffd", "")
    left = sum(len(x) for x in _FOREIGN.findall(zh))
    if left * 3 > len(zh):
        return None
    zh = re.sub(r"\s{2,}", " ", EMPTY.sub("", _FOREIGN.sub("", zh))).strip()
    for i, k in enumerate(held):
        zh = zh.replace(chr(0xE100 + i), k)
    return zh if any(c.isalnum() for c in zh) else None


def prompt(text: str, lang: str, found, topic: str = "") -> str:
    """固定不變的說明放最前面：伺服器會記住算過的開頭，每句只需要算後面不同的部分"""
    src = topic or ("韩国网络游戏玩家的语音聊天" if lang == "ko" else "")
    head = (f"将以下{src or '文本'}翻译为中文，" + ("说话口语化，" if src or lang == "ja" else "") +
            "注意只需要输出翻译后的结果，不要额外解释。\n\n")
    ref = "参考下面的翻译：\n" + "\n".join(f"{a} 翻译成 {b}" for a, b in found) + "\n\n" if found else ""
    return head + ref + text


def _die_with_us(proc):
    """Windows：主程式不管怎麼結束，翻譯伺服器都跟著結束，不會留在背景"""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", w.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Ext(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Ext()
    info.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k.AssignProcessToJobObject(job, int(proc._handle))
    return job


class LlmTranslator:
    def __init__(self, cfg, on_notice):
        self.cfg = cfg
        self.on_notice = on_notice
        self.proc = None
        self.job = None
        self.ok = False
        self.failed = False
        self.speed = 0.0
        self.kind = ""       # 正在用的模型
        self.gpu = None      # 正在用的顯示卡
        self.slow = set()    # 這次開程式後跑不動的（模型/顯示卡）
        self._late = 0
        self._patient = False  # 這次多等一下（第一次逾時後重試）
        self._died = 0       # 翻譯引擎自己當掉幾次
        self._idle = 0.0     # 從什麼時候開始沒得用
        self._gen = 0        # 每次停止 +1：舊的啟動流程看到不同就自行收掉
        self._booting = -1   # 正在啟動的是第幾次
        self._lock = threading.Lock()

    def wanted(self) -> bool:
        return bool(self.cfg.get("hymt", True)) and any(models.ready(k) for k in models.LLM)

    def usable(self) -> bool:
        """有大模型可以用（可能還在載入）：這時候寧可等它，不要拿很差的翻譯頂替。載入超過 90 秒就先不等"""
        return self.ok or (self.wanted() and not self.failed and not (self._idle and time.time() - self._idle > 90))

    def settle(self, alive=lambda: True) -> bool:
        """載入中或換模型中：等到能用為止"""
        if not self.ok and not self._idle:
            self._idle = time.time()
        while alive() and not self.ok and self.usable():
            time.sleep(0.05)
        if self.ok:
            self._idle = 0.0
        return self.ok

    def sure(self, work, alive=lambda: True):
        """一定要翻出來：第一次沒成功就多等一下再試一次。work：真正去翻的函式"""
        if not self.settle(alive):
            return None
        out = work()
        if out is None and alive():
            self._revive()
            if self.settle(alive):
                self._patient = True
                try:
                    out = work()
                finally:
                    self._patient = False
        return out

    def _revive(self):
        """翻譯引擎當掉了（顯示卡驅動重設之類）：重新啟動，最多 3 次"""
        p = self.proc
        if p is None or p.poll() is None:
            return
        self._died += 1
        self.stop()
        if self._died > 3:
            self.failed = True
            self.on_notice("翻譯引擎一直自己關掉，改用一般翻譯")
        else:
            self.ensure()

    def _plans(self, g):
        ps = models.llm_plans(self.cfg, saving(self.cfg), g)
        return sorted(ps, key=lambda p: models._tag(*p) in self.slow)

    def ensure(self):
        """需要時在背景啟動"""
        if self.ok and self.proc:
            ps = self._plans(gpu.seen())
            better = ps and (not self.gpu or models.LLM.index(ps[0][0]) < models.LLM.index(self.kind))  # 已經在顯示卡上：只往更好的換
            if better and ps[0][0] != self.kind and models._tag(*ps[0]) not in self.slow and not models.is_slow(self.cfg, *ps[0]):
                self.stop()  # 更好的模型下載好了：換過去
        with self._lock:
            if self._booting == self._gen or self.failed or not self.wanted() or (self.proc and self.proc.poll() is None):
                return
            self._booting, self.ok = self._gen, False
        threading.Thread(target=self._boot, args=(self._gen,), daemon=True, name="llm").start()

    def _boot(self, gen):
        """依序試：顯示卡＋最好的模型 → 太慢或跑不起來才換下一個；全部都慢就用最快的那個"""
        try:
            g = gpu.probe() if self.cfg["use_gpu"] and not saving(self.cfg) else None
            auto = self.cfg["mt"] not in models.LLM and not saving(self.cfg)
            plans, done, err = self._plans(g), [], None
            while plans and gen == self._gen:
                p = plans.pop(0)
                try:
                    sec = self._serve(gen, *p)
                except Exception as e:
                    if gen != self._gen:
                        return  # 中途被停掉：新的啟動流程會自己來，不要動到它的伺服器
                    err = e
                    self._kill()
                    self.slow.add(models._tag(*p))
                    continue
                if gen != self._gen:
                    return
                if auto:
                    models.note_speed(self.cfg, *p, sec)
                    done.append((sec, p))
                    if sec > models.FAST and plans:
                        self._kill()
                        continue
                    best = min(done, key=lambda t: t[0])
                    if sec > models.FAST and best[1] != p:  # 都不夠快：回到量到最快的
                        self._kill()
                        sec = self._serve(gen, *best[1])
                if gen == self._gen:
                    self.speed, self.ok = sec, True
                return
            if done and gen == self._gen:  # 後面的跑不起來：用量過最快的
                self.speed = self._serve(gen, *min(done, key=lambda t: t[0])[1])
                self.ok = gen == self._gen
                return
            if gen == self._gen:
                raise err or RuntimeError("沒有可用的翻譯模型")
        except Exception as e:
            if gen == self._gen:
                self._kill()
                self.failed = True
                self.on_notice(f"高品質翻譯無法啟動，改用一般翻譯：{e}")
        finally:
            if self._booting == gen:
                self._booting = -1

    def _serve(self, gen, kind, g=None) -> float:
        """啟動伺服器並試翻一句，回傳花的秒數"""
        gemma = kind not in models.HY
        exe = gpu.exe()
        # 沒用顯示卡時一定要明講 none，不然引擎會自己拿內建顯示來跑
        dev = ["--device", g["dev"], "-ngl", "all", "-fit", "off"] if g else ["--device", "none"]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        key = secrets.token_hex(16)
        cores = os.cpu_count() or 4
        threads = 2 if saving(self.cfg) or g else min(4, max(2, cores // 2))  # 實測 2 條和 4 條只差 0.03 秒
        proc = subprocess.Popen(
            [str(exe), "-m", str(models.group_dir(kind) / models.GROUPS[kind][1][0]), "-t", str(threads), "-c", "4096" if gemma else "2048", "-np", "1",
             "--jinja", *EXTRA, *dev, "--host", "127.0.0.1", "--port", str(port)],
            env={**os.environ, "LLAMA_API_KEY": key}, cwd=str(exe.parent), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            # 低於遊戲的優先順序：遊戲要用 CPU 時讓遊戲先
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        try:
            self.job = _die_with_us(proc)
        except Exception:
            pass
        with self._lock:
            if gen != self._gen:
                proc.kill()
                return 0.0
            self.proc, self.port, self.key, self.kind, self.gpu = proc, port, key, kind, g
        t0 = time.time()
        while time.time() - t0 < 120 and gen == self._gen:
            if proc.poll() is not None:
                raise RuntimeError(f"翻譯引擎結束（代碼 {proc.returncode}）")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2).close()
                break
            except OSError:
                time.sleep(0.3)
        else:
            raise RuntimeError("翻譯引擎載入逾時")
        test = "오늘 저녁 여덟 시에 다 같이 모여요."
        ko = self.cfg["target"] == "ko" and gemma
        if ko:
            test = "今天晚上八點大家一起集合"
        self._ask(self._content(test, ko), 120)  # 暖機，順便讓伺服器記住範例
        t0 = time.time()
        out = self._ask(self._content("明天幾點開始？我可能會晚一點" if ko else "내일은 몇 시에 시작해요? 저는 조금 늦을 것 같아요.", ko), 30)
        # 顯示卡驅動有問題時會翻出不相干的字：要真的翻對才用
        if len(re.findall("[\uac00-\ud7a3]" if ko else "[\u4e00-\u9fff]", out)) < 4 or ("내일" if ko else "明天") not in out:
            raise RuntimeError("試翻結果不正確")
        return time.time() - t0

    def _kill(self):
        with self._lock:
            p, self.proc = self.proc, None
        if p:
            try:
                p.kill()
                p.wait(5)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            self._gen += 1
            self.ok, self.failed = False, False
            p, self.proc = self.proc, None
        if p:
            try:
                p.kill()
                p.wait(3)  # 等它真的結束，顯示記憶體才會還回來
            except Exception:
                pass

    def _content(self, text, ko=False, lang="ko", terms=(), past=()):
        """terms：翻成韓文時是 zhko.terms 的樣式，否則是詞庫"""
        topic = self.cfg.get("topic", "").strip()[:100]
        found = (zhko.hits(terms, text) if ko else glossary.hits(terms, text)) + idioms.hits(text, "zh" if ko else lang)
        if self.kind in models.HY:
            return zhko.prompt(text, terms, topic, idioms.hits(text, "zh")) if ko else prompt(text, lang, found, topic)
        return talk.messages(text, past, found, topic, ko)

    def _ask(self, content, timeout: float, on_text=None) -> str:
        """on_text：邊翻邊回報目前的文字"""
        body = json.dumps({"messages": content if isinstance(content, list) else [{"role": "user", "content": content}], "temperature": 0, "repeat_penalty": 1.05,
                           **({"stop": ["\n"], "chat_template_kwargs": {"enable_thinking": False}} if self.kind not in models.HY else {}),
                           "max_tokens": 160, "stream": True, "cache_prompt": True}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", body,
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        out, t0 = "", time.time()
        with opener.open(req, timeout=timeout) as r:
            for ln in r:
                if time.time() - t0 > timeout:
                    raise TimeoutError
                if not ln.startswith(b"data: {"):
                    continue
                ch = json.loads(ln[6:]).get("choices")
                c = ch[0].get("delta", {}).get("content") if ch else None
                if c:
                    out += c
                    if on_text:
                        on_text(out)
        return out

    def translate_ko(self, text: str, pats, on_text=None, past=()):
        """中文 → 韓文"""
        return self._run(self._content(text, True, "zh", pats, past), lambda t: (k := self._tidy(t, text)) and zhko.clean(k, text), on_text)

    def translate(self, text: str, lang: str, terms=(), on_text=None, past=()):
        """沒有意義、翻不出來回空字串（不要再用別的翻）；失敗回 None。
        on_text：翻到一半就先顯示（已轉成台灣繁中、清掉外文）"""
        if not text.strip():
            return None
        keep = [b for _, b in terms]
        return self._run(self._content(text, False, lang, terms, past),
                         lambda t: (k := self._tidy(" ".join(t.split()), text)) and clean(s2t.convert(k), keep, text), on_text)

    def _tidy(self, out, src):
        return out if self.kind in models.HY else talk.tidy(out, src)

    def _limit(self) -> float:
        """最多等幾秒：平常 0.5 秒的電腦等到 4 秒就是顯示卡被遊戲佔住了，先放棄再試一次，第二次等久一點"""
        return 15.0 if self._patient else min(8.0, max(4.0, self.speed * 8))

    def behind(self, waiting: int) -> bool:
        """後面排了幾句才把幾句合成一次翻：翻得快的電腦自己追得上，不用合"""
        return waiting > max(2, min(8, int(4 / max(self.speed, .3))))

    def _pace(self, sec):
        """連續 5 句都太慢（例如遊戲把顯示卡吃滿）：換下一個"""
        self._late = self._late + 1 if sec > (4 if self.cfg["mt"] in models.LLM else 2.5) else 0
        me = models._tag(self.kind, self.gpu)
        if self._late >= 5 and me not in self.slow:
            self._late = 0
            self.slow.add(me)
            ps = [p for p in self._plans(self.gpu) if models._tag(*p) not in self.slow]
            if ps:
                self.on_notice("翻譯變慢，已自動換成較快的方式")
                self.stop()
                self.ensure()
            else:
                self.on_notice("翻譯模型太慢：到「更多設定」把翻譯模型改成輕量")

    def _run(self, content, fin, on_text):
        if not self.ok:
            return None
        last = [0.0]

        def part(t):
            if time.time() - last[0] > 0.1:
                last[0] = time.time()
                zh = fin(t)
                if zh:
                    on_text(zh)
        try:
            t0 = time.time()
            out = fin(self._ask(content, self._limit(), part if on_text else None))
            self._pace(time.time() - t0)
            return out
        except TimeoutError:
            self._pace(self._limit())
            return None
        except Exception:
            return None
