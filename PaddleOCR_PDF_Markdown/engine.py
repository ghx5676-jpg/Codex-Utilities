"""Only the GUI thread mutates the queue. Workers return immutable outcomes."""

import re, json, base64, math
from datetime import datetime, timedelta
from pathlib import Path
from dataclasses import dataclass, asdict, field
from core import choose_markdown_path, save_document_result, _atomic_write_text
from paddle_client import create_client, parse_pdf

DELAYS = [1, 2, 3, 5, 5, 10, 10, 15, 20, 30]
READY = "待识别"
BUSY = "识别中"
WAIT = "待重试"
DONE = "成功"
FAIL = "最终失败"
SKIP = "已跳过"


def protect(text):
    import win32crypt

    return base64.b64encode(
        win32crypt.CryptProtectData(text.encode(), "PaddleOCR", None, None, None, 1)
    ).decode()


def reveal(cipher):
    import win32crypt

    return win32crypt.CryptUnprotectData(base64.b64decode(cipher), None, None, None, 1)[
        1
    ].decode()


@dataclass
class Account:
    name: str
    cipher: str = field(default="", repr=False)
    enabled: bool = True
    until: float = 0
    reason: str = ""
    probes: int = 0
    ok: int = 0
    errors: int = 0

    def reset(self):
        self.until = 0
        self.reason = ""
        self.probes = 0


@dataclass
class Book:
    path: str
    out: str
    size: int
    state: str = READY
    attempt: int = 0
    owner: str = ""
    detail: str = ""
    seconds: int = 0
    started: float = 0
    deferred: bool = False


def classify(exc):
    msg = str(exc).lower()
    # Ignore incidental numbers in file names, task IDs and page counts.
    codes = [str(getattr(exc, k, "")) for k in ("code", "status_code")]
    if re.fullmatch(r"\s*\d+(?:\s+\d+)*\s*", msg):
        codes.append(msg)
    codes.extend(re.findall(r"(?:\bhttp(?:/\d\.\d)?|业务码|\bcode|\bstatus)\s*[:=]?\s*(\d+)\b", msg))
    s = " ".join(codes) + " " + re.sub(r"\d+", "", msg)
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return "file"
    if re.search(
        r"\b12001\b|每日.*上限|单日.*页数|额度耗尽|daily.*(quota|limit)|quota exceeded",
        s,
    ):
        return "quota"
    if re.search(r"\b(12002|429|10010)\b|频率过高|too many requests", s):
        return "rate"
    if re.search(r"\b(10003|10006|413)\b|file too large|文件大小超出|文件页数超过", s):
        return "file"
    if type(exc).__name__ == "AuthError" or re.search(
        r"\b(401|403)\b|invalid token|token.*(失效|无效|过期)", s
    ):
        return "auth"
    return "retry"


class ServerCode(Exception):
    pass


def preserve_code(response, **kw):
    # SDK 3.7.0 may discard code when raising an HTTP exception.
    if response.status_code == 200 or response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            return
        if isinstance(body, dict) and str(body.get("code")) in (
            "12001",
            "12002",
            "10010",
            "10003",
            "10006",
        ):
            raise ServerCode(f"百度业务码 {body['code']} HTTP {response.status_code}")


def convert(cipher, path, out, opts):
    try:
        token = reveal(cipher)
    except Exception:
        return "auth", "无法解密，请在当前 Windows 用户下重新填写 Token"
    client = None
    try:
        if Path(out).exists():
            return "skip", "输出已存在"
        client = create_client(token)
        session = getattr(getattr(client, "_http", None), "_session", None)
        if session is not None:
            session.hooks["response"].append(preserve_code)
        res = parse_pdf(client, Path(path), **opts)
        try:
            result = save_document_result(
                client, res, Path(out), opts["download_images"], False
            )
        except FileExistsError:
            return "skip", "输出已存在"
        except OSError as e:
            return "file", f"本地写入失败 {e.strerror}"
        return (
            "ok",
            f"{result.page_count} 页 · {result.image_count} 张图片 · {len(result.warnings)} 条图片警告",
        )
    except Exception as e:
        msg = str(e).replace(token, "***")
        msg = re.sub(r"https?://\S+|(?i:bearer\s+\S+)", "[隐藏]", msg)
        return classify(e), type(e).__name__ + " " + msg[:400]
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


class Queue:
    def __init__(self, folder):
        self.folder = str(folder)
        self.books = []
        self.accounts = []
        self.delays = DELAYS.copy()
        self.due = 0
        self.round = 0
        self.mode = "空闲"
        self.resume = True
        self.awake = True
        self.options = {}
        self.vl18_checked = False
        self.message = ""

    def save(self, file):
        data = vars(self).copy()
        for key in ("books", "accounts"):
            data[key] = [asdict(x) for x in data[key]]
        # Keep per-book records readable by the original 1.1.0 dataclass.
        data["deferred_paths"] = [
            row["path"] for row in data["books"] if row.pop("deferred")
        ]
        _atomic_write_text(file, json.dumps(data, ensure_ascii=False))

    @classmethod
    def load(cls, file):
        data = json.loads(file.read_text("utf8"))
        q = cls(data["folder"])
        q.books = [Book(**x) for x in data.pop("books")]
        q.accounts = [Account(**x) for x in data.pop("accounts")]
        for key in vars(q):
            if key in data:
                setattr(q, key, data[key])
        deferred = set(data.get("deferred_paths", ()))
        for b in q.books:
            b.deferred = b.path in deferred
            if b.state == BUSY:
                b.state = READY
        if q.mode != "运行" or not q.resume:
            q.mode = "空闲"
        return q

    def add(self, paths):
        used = {Path(b.out).resolve() for b in self.books}
        known = {b.path.casefold() for b in self.books}
        for p in paths:
            p = p.resolve()
            if (
                str(p).casefold() in known
                or p.suffix.lower() != ".pdf"
                or not p.is_file()
            ):
                continue
            dst = choose_markdown_path(Path(self.folder), p, used, False)
            self.books.append(
                Book(
                    str(p), str(dst), p.stat().st_size, SKIP if dst.exists() else READY
                )
            )
            known.add(str(p).casefold())

    def begin(self, failed=False):
        self.round = self.due = 0
        for b in self.books:
            b.deferred = failed and b.state in (READY, WAIT)
            if failed and b.state != FAIL:
                continue
            b.state = SKIP if Path(b.out).exists() else READY
            b.attempt = b.seconds = 0
            b.detail = b.owner = ""
        for a in self.accounts:
            a.ok = a.errors = 0
        self.mode = "运行"

    def dispatch(self, now):
        """Return account/book pairs. Round barriers include all in-flight calls."""
        self.message = ""
        if self.mode != "运行":
            return []
        busy = {b.owner for b in self.books if b.state == BUSY}
        ready = [b for b in self.books if b.state == READY and not b.deferred]
        ready.sort(key=lambda b: b.attempt)
        # Probe only the front of the queue during long account waits.
        skipped = 0
        for b in ready:
            if not Path(b.out).exists():
                break
            b.state = SKIP
            skipped += 1
        if skipped:
            del ready[:skipped]
        if not ready:
            if busy:
                return []
            waiting = [b for b in self.books if b.state == WAIT and not b.deferred]
            if not waiting:
                self.due = 0
                self.mode = "完成"
                return []
            n = min(b.attempt for b in waiting)
            if not self.due or self.round != n + 1:
                self.round = n + 1
                self.due = now + 60 * self.delays[n]
            if now < self.due:
                self.message = f"第 {n+1} 轮重试 · 还有 {math.ceil(self.due-now)} 秒"
                return []
            self.due = 0
            for b in waiting:
                if b.attempt == n:
                    b.attempt += 1
                    b.state = READY
                    ready.append(b)
        # A newly appended first pass must finish before more retries start.
        if any(b.attempt == 0 and b.state == BUSY for b in self.books) or (
            ready and ready[0].attempt == 0
        ):
            ready = [b for b in ready if b.attempt == 0]
        pairs = []
        for a in self.accounts:
            if not ready:
                break
            if (
                not a.enabled
                or a.name in busy
                or a.until > now
                or a.reason == "认证异常"
            ):
                continue
            while ready and Path(ready[0].out).exists():
                ready.pop(0).state = SKIP
            if not ready:
                break
            b = ready.pop(0)
            b.owner = a.name
            b.state = BUSY
            b.started = now
            b.detail = ""
            busy.add(a.name)
            pairs.append((a, b))
        if not pairs and not busy:
            self.message = "等待账号恢复，请查看 API 管理"
        return pairs

    def finish(self, a, b, kind, detail, now):
        b.seconds = int(now - b.started)
        b.detail = detail
        if kind in ("quota", "auth", "rate"):
            b.state = READY
            a.errors += 1
            if kind == "auth":
                a.reason = "认证异常"
                a.until = 0
            elif kind == "rate":
                a.reason = "限流或队列满"
                a.until = now + 60
            else:
                a.reason = "当日额度已用完"
                dt = datetime.fromtimestamp(now)
                midnight = (dt + timedelta(days=1)).replace(
                    hour=0, minute=5, second=0, microsecond=0
                )
                a.until = min(
                    now + (1800 if a.probes < 2 else 3600), midnight.timestamp()
                )
                a.probes += 1
            return
        a.reset()
        if kind == "ok":
            a.ok += 1
            b.state = DONE
        elif kind == "skip":
            b.state = SKIP
        else:
            a.errors += 1
            b.state = FAIL if kind == "file" or b.attempt >= len(self.delays) else WAIT
