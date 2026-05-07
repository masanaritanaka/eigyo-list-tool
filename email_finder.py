"""
email_finder.py
===============
企業 Web サイトから包括的にメールアドレスを収集するモジュール。

取得優先順位:
  1. コンタクトページ  (source: contact_page,  confidence: high)
  2. IR ページ         (source: ir_page,        confidence: high)
  3. 採用ページ        (source: recruit_page,   confidence: high)
  4. 会社概要ページ    (source: company_page,   confidence: medium)
  5. メインページ      (source: main_page,      confidence: high)
  6. PDF リンク先      (source: pdf,            confidence: medium)
  7. 推定候補          (source: guessed,        confidence: low)

各メールは EmailResult(dict) として管理される:
  {
    "address":    str,   # メールアドレス
    "source":     str,   # 取得元ラベル
    "confidence": str,   # "high" | "medium" | "low"
    "suspicious": bool,  # サイトドメインとメールドメインが不一致
  }
"""

import codecs
import io
import re
import threading
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

# ─────────────────────────────────────────────────────────────────
# 正規表現定数
# ─────────────────────────────────────────────────────────────────

# メールアドレス汎用パターン（大文字小文字区別なし）
EMAIL_RE = re.compile(
    r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}',
    re.IGNORECASE,
)

# <a href="mailto:..."> 優先抽出パターン
_MAILTO_RE = re.compile(
    r'href=["\']?mailto:([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})["\'\s>?&]',
    re.IGNORECASE,
)

# 除外すべきメールパターン
_SKIP_EMAIL_RE = re.compile(
    r'\.(png|jpg|gif|svg|webp|css|js|woff|ttf|ico|eot)$'
    r'|^(noreply|no-reply|donotreply|do-not-reply|mailer-daemon'
    r'|postmaster|bounce|unsubscribe|newsletter|notifications?)@'
    r'|example\.(com|org|net|co\.jp|jp)'
    r'|@(sentry\.io|mailchimp\.com|hubspot\.com|salesforce\.com'
    r'|amazonaws\.com|cloudfront\.net|googletagmanager\.com)',
    re.IGNORECASE,
)

# ─────────────────────────────────────────────────────────────────
# クロール対象パス定義  (path, source_label, confidence)
# ─────────────────────────────────────────────────────────────────

_CRAWL_TARGETS: list = [
    # ── コンタクト系 (高信頼度) ──
    ("/contact",          "contact_page", "high"),
    ("/contact/",         "contact_page", "high"),
    ("/contact.html",     "contact_page", "high"),
    ("/contact.php",      "contact_page", "high"),
    ("/contact-us",       "contact_page", "high"),
    ("/contactus",        "contact_page", "high"),
    ("/inquiry",          "contact_page", "high"),
    ("/inquiry/",         "contact_page", "high"),
    ("/inquiry.html",     "contact_page", "high"),
    ("/inquiry.php",      "contact_page", "high"),
    ("/toiawase",         "contact_page", "high"),
    ("/toiawase/",        "contact_page", "high"),
    ("/support",          "contact_page", "high"),
    ("/support/",         "contact_page", "high"),
    ("/company/contact",  "contact_page", "high"),
    ("/company/inquiry",  "contact_page", "high"),
    ("/mailform",         "contact_page", "high"),
    # ── IR 系 (高信頼度) ──
    ("/ir",               "ir_page",      "high"),
    ("/ir/",              "ir_page",      "high"),
    ("/investor",         "ir_page",      "high"),
    ("/investors",        "ir_page",      "high"),
    ("/ir/contact",       "ir_page",      "high"),
    ("/ir/inquiry",       "ir_page",      "high"),
    # ── 採用系 (高信頼度) ──
    ("/recruit",          "recruit_page", "high"),
    ("/recruit/",         "recruit_page", "high"),
    ("/careers",          "recruit_page", "high"),
    ("/careers/",         "recruit_page", "high"),
    ("/join",             "recruit_page", "high"),
    ("/hr",               "recruit_page", "high"),
    # ── 会社概要系 (中信頼度) ──
    ("/company",          "company_page", "medium"),
    ("/company/profile",  "company_page", "medium"),
    ("/company/outline",  "company_page", "medium"),
    ("/about",            "company_page", "medium"),
    ("/about/",           "company_page", "medium"),
    ("/corporate",        "company_page", "medium"),
    ("/aboutus",          "company_page", "medium"),
]

# アンカーから優先的に辿るキーワード
_PRIORITY_LINK_RE = re.compile(
    r'contact|inquiry|toiawase|recruit|career|ir\b|investor|\.pdf',
    re.I,
)

# PDF リンク検出
_PDF_LINK_RE = re.compile(r'href=["\']([^"\']*\.pdf(?:\?[^"\']*)?)["\']', re.I)

# 推定候補プレフィックス（実取得なしの最終手段）
_GUESSED_PREFIXES = ["info", "contact", "sales", "support", "recruit", "inquiry"]

# ─────────────────────────────────────────────────────────────────
# クロール制御定数
# ─────────────────────────────────────────────────────────────────

MAX_CRAWL_PAGES = 6       # 1 企業あたりの最大クロールページ数
PAGE_TIMEOUT    = 5       # 通常ページ取得タイムアウト (秒)
PDF_TIMEOUT     = 8       # PDF 取得タイムアウト (秒)
MAX_PDF_BYTES   = 2 * 1024 * 1024   # PDF 最大サイズ (2 MB)

# ─────────────────────────────────────────────────────────────────
# リクエストヘッダー
# ─────────────────────────────────────────────────────────────────

_SCRAPE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

# ─────────────────────────────────────────────────────────────────
# PDF テキスト抽出 (pdfminer.six が必要; なければスキップ)
# ─────────────────────────────────────────────────────────────────

try:
    from pdfminer.high_level import extract_text as _pdf_extract_text
    _PDF_AVAILABLE = True
except ImportError:
    _PDF_AVAILABLE = False


def _extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """PDF バイト列からテキストを抽出する。pdfminer.six が未インストールなら空文字を返す。"""
    if not _PDF_AVAILABLE:
        return ""
    try:
        return _pdf_extract_text(io.BytesIO(pdf_bytes)) or ""
    except Exception:
        return ""


# ─────────────────────────────────────────────────────────────────
# robots.txt チェック (ドメイン単位キャッシュ・スレッドセーフ)
# ─────────────────────────────────────────────────────────────────

_robots_cache: dict = {}
_robots_lock = threading.Lock()


def _is_allowed(url: str) -> bool:
    """robots.txt を参照してクロール可能か確認する。取得失敗時は許可扱い。"""
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    with _robots_lock:
        cached = _robots_cache.get(base, "MISSING")

    if cached == "MISSING":
        rp = RobotFileParser()
        rp.set_url(f"{base}/robots.txt")
        try:
            rp.read()
        except Exception:
            rp = None  # type: ignore
        with _robots_lock:
            _robots_cache[base] = rp
        cached = rp

    if cached is None:
        return True
    try:
        return cached.can_fetch(_SCRAPE_HEADERS["User-Agent"], url)
    except Exception:
        return True


# ─────────────────────────────────────────────────────────────────
# HTTP ユーティリティ
# ─────────────────────────────────────────────────────────────────

def _safe_get(url: str, timeout: int = PAGE_TIMEOUT):
    """安全な HTTP GET。失敗・非200 時は None を返す。"""
    try:
        r = requests.get(url, headers=_SCRAPE_HEADERS, timeout=timeout, allow_redirects=True)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None


def _decode_response(resp) -> str:
    """レスポンスを正しいエンコーディングでデコードする。日本語サイト対応。"""
    raw  = resp.content
    head = raw[:4096]
    m = re.search(rb'charset=["\']?\s*([^"\';\s>]+)', head, re.I)
    if m:
        enc = m.group(1).decode("ascii", errors="ignore").strip()
        try:
            codecs.lookup(enc)
            return raw.decode(enc, errors="replace")
        except Exception:
            pass
    hdr = (resp.encoding or "").lower()
    if hdr and hdr not in ("iso-8859-1", "windows-1252", "latin-1"):
        try:
            return raw.decode(hdr, errors="replace")
        except Exception:
            pass
    return raw.decode(resp.apparent_encoding or "utf-8", errors="replace")


def _is_same_domain(url: str, base_domain: str) -> bool:
    """URL がベースドメインと同一または直接サブドメインか判定する。"""
    netloc = urlparse(url).netloc.lower().lstrip("www.")
    bd     = base_domain.lower().lstrip("www.")
    return netloc == bd or netloc.endswith(f".{bd}")


# ─────────────────────────────────────────────────────────────────
# メールアドレス抽出・バリデーション
# ─────────────────────────────────────────────────────────────────

def _extract_emails_from_html(html: str) -> list:
    """
    HTML から mailto: リンク優先でメールアドレスを抽出する。
    重複なし・挿入順を保持したリストを返す。
    """
    mailto_emails = _MAILTO_RE.findall(html)
    text_emails   = EMAIL_RE.findall(html)
    seen:   set  = set()
    result: list = []
    for e in mailto_emails + text_emails:
        el = e.lower()
        if el not in seen:
            seen.add(el)
            result.append(e)
    return result


def _is_valid_email(email: str) -> bool:
    """除外すべきメールアドレスでないか確認する。"""
    return not bool(_SKIP_EMAIL_RE.search(email))


def _is_suspicious(email: str, base_domain: str) -> bool:
    """
    メールドメインが企業サイトのドメインと不一致なら True。
    IR 委託先・グループ会社の可能性があるため完全除外せず suspicious フラグのみ付与。
    """
    try:
        mail_domain = email.split("@", 1)[1].lower().lstrip("www.")
        bd          = base_domain.lower().lstrip("www.")
        return not (
            mail_domain == bd
            or mail_domain.endswith(f".{bd}")
            or bd.endswith(f".{mail_domain}")
        )
    except Exception:
        return False


def _make_result(address: str, source: str, confidence: str, base_domain: str) -> dict:
    """EmailResult dict を生成する。"""
    return {
        "address":    address,
        "source":     source,
        "confidence": confidence,
        "suspicious": _is_suspicious(address, base_domain),
    }


# ─────────────────────────────────────────────────────────────────
# メインクローラ
# ─────────────────────────────────────────────────────────────────

def crawl_site_for_emails(base_url: str, main_html: str = "") -> list:
    """
    企業 Web サイトを巡回してメールアドレスを収集する。

    Args:
        base_url:  企業サイトのトップ URL
        main_html: 呼び出し元がすでに取得済みのメインページ HTML（二重取得を防ぐ）

    Returns:
        list of EmailResult dicts (address / source / confidence / suspicious)
        confidence 降順・source の優先度順で整列されている
    """
    if not base_url:
        return []

    parsed      = urlparse(base_url)
    base_domain = parsed.netloc
    base_origin = f"{parsed.scheme}://{parsed.netloc}"

    collected:    list = []   # EmailResult のリスト
    seen_emails:  set  = set()
    visited_urls: set  = set()
    page_count:   int  = 0

    # ── ヘルパー関数 ──────────────────────────────────────

    def add_emails(raw_emails: list, source: str, confidence: str):
        """バリデーション済みメールを collected に追加する（重複排除）。"""
        for addr in raw_emails:
            if not _is_valid_email(addr):
                continue
            key = addr.lower()
            if key not in seen_emails:
                seen_emails.add(key)
                collected.append(_make_result(addr, source, confidence, base_domain))

    def fetch_and_extract(url: str, source: str, confidence: str) -> str | None:
        """URL を取得してメールを収集し、HTML を返す。上限超過・失敗時は None。"""
        nonlocal page_count
        if url in visited_urls or page_count >= MAX_CRAWL_PAGES:
            return None
        if not _is_allowed(url):
            return None
        resp = _safe_get(url)
        if resp is None:
            return None
        visited_urls.add(url)
        page_count += 1
        html = _decode_response(resp)
        add_emails(_extract_emails_from_html(html), source, confidence)
        return html

    # ── Step 0: メインページ（渡された HTML を再利用して二重取得を防ぐ）──

    if main_html:
        visited_urls.add(base_url)
        add_emails(_extract_emails_from_html(main_html), "main_page", "high")

    # ── Step 1-4: _CRAWL_TARGETS を優先順に試す ──
    # ソースグループですでにメールが取れていれば残りのパスはスキップ

    found_sources: set = set()

    for path, src_label, confidence in _CRAWL_TARGETS:
        if page_count >= MAX_CRAWL_PAGES:
            break
        if src_label in found_sources:
            continue
        sub_url = urljoin(base_origin, path)
        if sub_url in visited_urls:
            continue
        prev_count = len(collected)
        fetch_and_extract(sub_url, src_label, confidence)
        if len(collected) > prev_count:
            found_sources.add(src_label)

    # ── Step 5: メインページのアンカーから優先リンクを辿る ──

    if page_count < MAX_CRAWL_PAGES and main_html:
        soup = BeautifulSoup(main_html, "lxml")
        for a in soup.find_all("a", href=True):
            if page_count >= MAX_CRAWL_PAGES:
                break
            href = a.get("href", "")
            text = a.get_text(strip=True)
            if not _PRIORITY_LINK_RE.search(href) and not _PRIORITY_LINK_RE.search(text):
                continue
            full = urljoin(base_origin, href)
            if not _is_same_domain(full, base_domain) or full in visited_urls:
                continue
            combined = (href + " " + text).lower()
            if re.search(r'ir\b|investor', combined):
                lbl, conf = "ir_page", "high"
            elif re.search(r'recruit|career|join|\bhr\b', combined):
                lbl, conf = "recruit_page", "high"
            elif re.search(r'contact|inquiry|toiawase|support', combined):
                lbl, conf = "contact_page", "high"
            elif href.lower().endswith(".pdf"):
                continue  # PDF は Step 6 で処理
            else:
                lbl, conf = "company_page", "medium"
            fetch_and_extract(full, lbl, conf)

    # ── Step 6: PDF 内のメール抽出 ──

    if _PDF_AVAILABLE and page_count < MAX_CRAWL_PAGES and main_html:
        pdf_urls: list = []
        for m in _PDF_LINK_RE.finditer(main_html):
            href     = m.group(1)
            full_pdf = urljoin(base_origin, href)
            if _is_same_domain(full_pdf, base_domain) and full_pdf not in pdf_urls:
                pdf_urls.append(full_pdf)
                if len(pdf_urls) >= 3:
                    break

        for pdf_url in pdf_urls[:2]:
            if page_count >= MAX_CRAWL_PAGES:
                break
            try:
                resp = requests.get(
                    pdf_url, headers=_SCRAPE_HEADERS,
                    timeout=PDF_TIMEOUT, stream=True
                )
                if resp.status_code != 200:
                    continue
                pdf_bytes = b""
                for chunk in resp.iter_content(8192):
                    pdf_bytes += chunk
                    if len(pdf_bytes) > MAX_PDF_BYTES:
                        break
                page_count += 1
                text = _extract_text_from_pdf(pdf_bytes)
                if text:
                    raw = EMAIL_RE.findall(text)
                    add_emails(raw, "pdf", "medium")
            except Exception:
                continue

    # ── Step 7: 推定候補生成（実取得ゼロの場合のみ）──

    real_emails = [e for e in collected if e["source"] != "guessed"]
    if not real_emails and base_domain:
        domain = base_domain.lstrip("www.")
        for prefix in _GUESSED_PREFIXES:
            addr = f"{prefix}@{domain}"
            key  = addr.lower()
            if key not in seen_emails:
                seen_emails.add(key)
                collected.append({
                    "address":    addr,
                    "source":     "guessed",
                    "confidence": "low",
                    "suspicious": False,
                })

    return collected


# ─────────────────────────────────────────────────────────────────
# プライマリメール選択
# ─────────────────────────────────────────────────────────────────

_CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}


def select_primary_email(emails_detail: list) -> str:
    """
    収集したメールリストから最も信頼度の高いメールを 1 件選ぶ。
    guessed (推定候補) は実取得メールが一切ない場合のみ返す。

    優先順位:
      1. high confidence + not suspicious
      2. medium confidence + not suspicious
      3. high/medium confidence (suspicious でも可)
      4. guessed (最終手段)
    """
    real = [e for e in emails_detail if e.get("source") != "guessed"]

    for e in real:
        if e.get("confidence") == "high" and not e.get("suspicious"):
            return e["address"]
    for e in real:
        if e.get("confidence") == "medium" and not e.get("suspicious"):
            return e["address"]
    for e in real:
        return e["address"]  # suspicious でも実取得優先
    for e in emails_detail:
        if e.get("source") == "guessed":
            return e["address"]
    return ""
