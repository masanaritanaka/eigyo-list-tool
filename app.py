import os
import re
import csv
import codecs
import io
import json
import time
import uuid
import threading
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
from flask import Flask, render_template, request, jsonify, send_file, Response, stream_with_context
from dotenv import load_dotenv
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS
import email_finder as _email_finder

# launcher.py (PyInstaller) が DOTENV_PATH をセットした場合はそちらを優先
_dotenv_path = os.environ.get("DOTENV_PATH")
if _dotenv_path:
    load_dotenv(_dotenv_path, override=True)
else:
    load_dotenv()

_tmpl_folder = os.environ.get("FLASK_TEMPLATE_FOLDER")
app = Flask(__name__, template_folder=_tmpl_folder) if _tmpl_folder else Flask(__name__)

GBIZ_API_TOKEN = os.getenv("GBIZ_API_TOKEN", "")
GBIZ_BASE_URL = "https://info.gbiz.go.jp/hojin/v1/hojin"
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "")
GMAPS_FIND_URL = "https://maps.googleapis.com/maps/api/place/findplacefromtext/json"
GMAPS_DETAIL_URL = "https://maps.googleapis.com/maps/api/place/details/json"

# 日本標準産業分類 大分類コード
INDUSTRY_CODES = {
    "": "すべての業種",
    "A": "農業、林業",
    "B": "漁業",
    "C": "鉱業、採石業、砂利採取業",
    "D": "建設業",
    "E": "製造業",
    "F": "電気・ガス・熱供給・水道業",
    "G": "情報通信業",
    "H": "運輸業、郵便業",
    "I": "卸売業、小売業",
    "J": "金融業、保険業",
    "K": "不動産業、物品賃貸業",
    "L": "学術研究、専門・技術サービス業",
    "M": "宿泊業、飲食サービス業",
    "N": "生活関連サービス業、娯楽業",
    "O": "教育、学習支援業",
    "P": "医療、福祉",
    "Q": "複合サービス事業",
    "R": "サービス業（他に分類されないもの）",
}

# 業態
BUSINESS_TYPES = [
    "", "メーカー（製造業）", "卸売業", "小売業", "商社",
    "建設・工事業", "IT・情報通信", "コンサルティング", "金融・保険",
    "不動産", "医療・福祉", "飲食・宿泊", "教育・学習支援", "その他サービス",
]

# 都道府県 (APIはコード番号で指定)
PREFECTURES = [
    {"code": "", "name": "すべてのエリア"},
    {"code": "01", "name": "北海道"},
    {"code": "02", "name": "青森県"},
    {"code": "03", "name": "岩手県"},
    {"code": "04", "name": "宮城県"},
    {"code": "05", "name": "秋田県"},
    {"code": "06", "name": "山形県"},
    {"code": "07", "name": "福島県"},
    {"code": "08", "name": "茨城県"},
    {"code": "09", "name": "栃木県"},
    {"code": "10", "name": "群馬県"},
    {"code": "11", "name": "埼玉県"},
    {"code": "12", "name": "千葉県"},
    {"code": "13", "name": "東京都"},
    {"code": "14", "name": "神奈川県"},
    {"code": "15", "name": "新潟県"},
    {"code": "16", "name": "富山県"},
    {"code": "17", "name": "石川県"},
    {"code": "18", "name": "福井県"},
    {"code": "19", "name": "山梨県"},
    {"code": "20", "name": "長野県"},
    {"code": "21", "name": "岐阜県"},
    {"code": "22", "name": "静岡県"},
    {"code": "23", "name": "愛知県"},
    {"code": "24", "name": "三重県"},
    {"code": "25", "name": "滋賀県"},
    {"code": "26", "name": "京都府"},
    {"code": "27", "name": "大阪府"},
    {"code": "28", "name": "兵庫県"},
    {"code": "29", "name": "奈良県"},
    {"code": "30", "name": "和歌山県"},
    {"code": "31", "name": "鳥取県"},
    {"code": "32", "name": "島根県"},
    {"code": "33", "name": "岡山県"},
    {"code": "34", "name": "広島県"},
    {"code": "35", "name": "山口県"},
    {"code": "36", "name": "徳島県"},
    {"code": "37", "name": "香川県"},
    {"code": "38", "name": "愛媛県"},
    {"code": "39", "name": "高知県"},
    {"code": "40", "name": "福岡県"},
    {"code": "41", "name": "佐賀県"},
    {"code": "42", "name": "長崎県"},
    {"code": "43", "name": "熊本県"},
    {"code": "44", "name": "大分県"},
    {"code": "45", "name": "宮崎県"},
    {"code": "46", "name": "鹿児島県"},
    {"code": "47", "name": "沖縄県"},
]

# 資本金 下限選択肢
CAPITAL_RANGES_FROM = [
    {"label": "下限なし", "value": ""},
    {"label": "100万円以上", "value": "1000000"},
    {"label": "500万円以上", "value": "5000000"},
    {"label": "1,000万円以上", "value": "10000000"},
    {"label": "3,000万円以上", "value": "30000000"},
    {"label": "5,000万円以上", "value": "50000000"},
    {"label": "1億円以上", "value": "100000000"},
    {"label": "5億円以上", "value": "500000000"},
    {"label": "10億円以上", "value": "1000000000"},
]

# 資本金 上限選択肢
CAPITAL_RANGES_TO = [
    {"label": "上限なし", "value": ""},
    {"label": "100万円以下", "value": "1000000"},
    {"label": "500万円以下", "value": "5000000"},
    {"label": "1,000万円以下", "value": "10000000"},
    {"label": "3,000万円以下", "value": "30000000"},
    {"label": "5,000万円以下", "value": "50000000"},
    {"label": "1億円以下", "value": "100000000"},
    {"label": "5億円以下", "value": "500000000"},
    {"label": "10億円以下", "value": "1000000000"},
]


@app.route("/")
def index():
    return render_template(
        "index.html",
        industry_codes=INDUSTRY_CODES,
        business_types=BUSINESS_TYPES,
        prefectures=PREFECTURES,
        capital_ranges_from=CAPITAL_RANGES_FROM,
        capital_ranges_to=CAPITAL_RANGES_TO,
        gmaps_key=GOOGLE_MAPS_API_KEY,
    )


@app.route("/setup")
def setup():
    return render_template("setup.html")


@app.route("/api/save-keys", methods=["POST"])
def save_keys():
    """セットアップページからAPIキーを保存し .env に書き込む"""
    global GBIZ_API_TOKEN, GOOGLE_MAPS_API_KEY
    data = request.json or {}
    gbiz = data.get("gbiz_token", "").strip()
    gmaps = data.get("gmaps_key", "").strip()

    if not gbiz:
        return jsonify({"success": False, "error": "gBizINFO APIトークンは必須です。"})

    env_path = os.environ.get("DOTENV_PATH") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), ".env"
    )
    lines = [
        f"GBIZ_API_TOKEN={gbiz}\n",
        f"GOOGLE_MAPS_API_KEY={gmaps}\n",
    ]
    try:
        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        # 実行中のグローバル変数にも反映
        GBIZ_API_TOKEN = gbiz
        GOOGLE_MAPS_API_KEY = gmaps
        os.environ["GBIZ_API_TOKEN"] = gbiz
        os.environ["GOOGLE_MAPS_API_KEY"] = gmaps
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


def fetch_detail(corporate_number, headers):
    """法人番号で詳細情報を取得する"""
    try:
        resp = requests.get(f"{GBIZ_BASE_URL}/{corporate_number}", headers=headers, timeout=10)
        if resp.status_code == 200:
            items = resp.json().get("hojin-infos", [])
            return items[0] if items else {}
    except Exception:
        pass
    return {}


def format_number(val):
    if isinstance(val, (int, float)):
        return f"{int(val):,}"
    return ""


def format_capital(val):
    """資本金を人間が読みやすい形式でフォーマット"""
    if not isinstance(val, (int, float)) or val <= 0:
        return ""
    v = int(val)
    if v >= 100000000:
        oku = v / 100000000
        return f"{int(oku)}億円" if oku == int(oku) else f"{oku:.1f}億円"
    elif v >= 10000:
        man = v / 10000
        return f"{int(man):,}万円" if man == int(man) else f"{man:,.1f}万円"
    else:
        return f"{v:,}円"


# ---- 資本金抽出 ----
_ZEN_DIGIT = str.maketrans("０１２３４５６７８９，", "0123456789,")
CAPITAL_RE = re.compile(
    r'資本金[^0-9０-９\n]{0,20}([0-9０-９,，]+(?:\.[0-9０-９]+)?)\s*(億円?|万円?|円)',
    re.IGNORECASE,
)


def extract_capital(text: str):
    """テキストから資本金を抽出し、整数(円)で返す。見つからない場合は None"""
    text_n = text.translate(_ZEN_DIGIT)
    m = CAPITAL_RE.search(text_n)
    if not m:
        return None
    num_str = m.group(1).replace(",", "")
    unit = m.group(2)
    try:
        num = float(num_str)
        if "億" in unit:
            return int(num * 100_000_000)
        elif "万" in unit:
            return int(num * 10_000)
        else:
            return int(num)
    except ValueError:
        return None


@app.route("/api/search", methods=["POST"])
def search():
    if not GBIZ_API_TOKEN:
        return jsonify({"success": False, "error": "APIトークンが設定されていません。.envファイルにGBIZ_API_TOKENを設定してください。"})

    body = request.json or {}
    industry = body.get("industry", "")
    area = body.get("area", "")
    capital_from = body.get("capital_from", "")
    capital_to = body.get("capital_to", "")
    keyword = body.get("keyword", "").strip()
    exclude_public = body.get("exclude_public", True)
    exclude_no_capital = body.get("exclude_no_capital", False)
    page = int(body.get("page", 1))

    # 絞り込み条件が何もない場合のみエラー
    if not keyword and not industry and not area and not capital_from and not capital_to:
        return jsonify({"success": False, "error": "業種・エリア・キーワードなど、少なくとも一つの絞り込み条件を指定してください。"})

    base_params = {"limit": 50}
    if keyword:
        base_params["name"] = keyword
    if industry:
        base_params["industry_code"] = industry
    if area:
        base_params["prefecture"] = area
    if capital_from:
        base_params["capital_stock_from"] = capital_from
    if capital_to:
        base_params["capital_stock_to"] = capital_to

    headers = {"X-hojinInfo-api-token": GBIZ_API_TOKEN}

    # ページ1を取得（エラーチェックはここだけ）
    try:
        resp = requests.get(GBIZ_BASE_URL, params={**base_params, "page": 1}, headers=headers, timeout=15)
    except requests.RequestException as e:
        return jsonify({"success": False, "error": f"通信エラー: {e}"})

    if resp.status_code == 401:
        return jsonify({"success": False, "error": "APIトークンが無効です。gBizINFOでトークンを取得してください。"})
    if resp.status_code == 404:
        # gBizINFO API は検索結果が0件のとき 404 を返す仕様
        return jsonify({"success": True, "data": [], "total": 0})
    if resp.status_code != 200:
        return jsonify({"success": False, "error": f"APIエラー (HTTP {resp.status_code})\n{resp.text[:200]}"})

    raw_list = resp.json().get("hojin-infos", [])

    # ページ1が満杯(50件)ならページ2・3も並列取得（最大150件）
    if len(raw_list) >= 50:
        def fetch_extra_page(pnum):
            try:
                r = requests.get(GBIZ_BASE_URL, params={**base_params, "page": pnum},
                                 headers=headers, timeout=15)
                if r.status_code == 200:
                    return r.json().get("hojin-infos", [])
            except Exception:
                pass
            return []

        with ThreadPoolExecutor(max_workers=2) as ex:
            for items in ex.map(fetch_extra_page, [2, 3]):
                raw_list.extend(items)

    if not raw_list:
        return jsonify({"success": True, "data": [], "total": 0})

    # 詳細情報を並列取得（最大20スレッド）
    corp_numbers = [c["corporate_number"] for c in raw_list]
    details = {}
    with ThreadPoolExecutor(max_workers=20) as executor:
        future_map = {executor.submit(fetch_detail, cn, headers): cn for cn in corp_numbers}
        for future in as_completed(future_map):
            cn = future_map[future]
            details[cn] = future.result()

    companies = []
    seen_cn = set()  # 法人番号で重複排除
    for c in raw_list:
        cn = c.get("corporate_number", "")
        if cn in seen_cn:
            continue
        seen_cn.add(cn)

        # 公的機関フィルター
        if exclude_public and _is_public_entity(c.get("name", "")):
            continue

        d = details.get(cn, {})

        # 業種×事業概要のセマンティックフィルタ
        if industry and _is_industry_mismatch(c.get("name", ""), d.get("business_summary", ""), industry):
            continue

        # 資本金・従業員でフィルタ（詳細取得後に適用）
        capital = d.get("capital_stock")
        employees = d.get("employee_number")
        capital_raw = int(capital) if isinstance(capital, (int, float)) else None

        # 資本金不明を除外
        if exclude_no_capital and capital_raw is None:
            continue

        # 資本金範囲フィルタ（資本金不明は capital_from 指定時に除外）
        if capital_from:
            if capital_raw is None or capital_raw < int(capital_from):
                continue
        if capital_to:
            if capital_raw is not None and capital_raw > int(capital_to):
                continue

        location = c.get("location", "")
        pref_name = ""
        for p in PREFECTURES:
            if p["code"] == area and location.startswith(p["name"]):
                pref_name = p["name"]
                break
        if not pref_name and location:
            for p in PREFECTURES:
                if p["name"] and location.startswith(p["name"]):
                    pref_name = p["name"]
                    break

        companies.append({
            "会社名": c.get("name", ""),
            "法人番号": cn,
            "代表者名": d.get("representative_name", ""),
            "業種": d.get("business_summary", ""),
            "都道府県": pref_name,
            "住所": location,
            "資本金": format_capital(capital_raw) if capital_raw else "",
            "_capital_raw": capital_raw or 0,
            "従業員数": format_number(employees),
            "設立年月日": d.get("date_of_establishment", ""),
            "事業概要": "",
            "WebサイトURL": d.get("company_url", ""),
            "電話番号": "",
            "メールアドレス": "",
            "採用情報": "",
            "採用ページURL": "",
            "SNS_Twitter": "",
            "SNS_Facebook": "",
            "SNS_Instagram": "",
            "SNS_TikTok": "",
            "SNS_Line": "",
            "_lat": "",
            "_lng": "",
        })

    return jsonify({"success": True, "data": companies, "total": len(companies)})


# ---- ジョブ管理 ----
_jobs: dict = {}
_ddgs_lock = threading.Lock()

SCRAPE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

# 全角→半角変換テーブル
_ZEN2HAN = str.maketrans(
    "０１２３４５６７８９ー－−‐",
    "0123456789----"
)

PHONE_RE = re.compile(
    r'(?<!\d)(0\d{1,4}[-\u30FC\uff0d\-\s]\d{1,4}[-\u30FC\uff0d\-\s]\d{3,4})(?!\d)'
)
EMAIL_RE = re.compile(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}')
SKIP_DOMAINS = [
    "facebook.com", "twitter.com", "x.com", "linkedin.com", "youtube.com",
    "wikipedia.org", "indeed.com", "mynavi.jp", "rikunabi.com",
    "toukibo.com", "nikkei.com", "bloomberg.co.jp", "yahoo.co.jp",
    "google.com", "instagram.com", "tiktok.com",
]
# メール除外: 画像/メディア拡張子・既知ノイズドメイン・サンプル文字列
_EMAIL_SKIP_EXTS = re.compile(
    r'\.(png|jpe?g|gif|svg|webp|avif|ico|bmp|mp4|webm|mov|pdf|docx?|xlsx?|zip|ttf|woff2?|eot|css|js|map)$',
    re.I,
)
_EMAIL_NOISE_DOMAINS = {
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com",
    "zhihu.com", "weibo.com", "qq.com", "163.com", "126.com",
    "gmail.com", "googlemail.com",          # 企業連絡先にGmailはまれ
    "hotmail.com", "outlook.com", "yahoo.com", "yahoo.co.jp",
    "icloud.com", "me.com",
}
_EMAIL_NOISE_WORDS = {"example", "noreply", "no-reply", "donotreply", "test", "sample",
                      "dummy", "foobar", "placeholder", "hoge", "spam"}
# ローカル部が32文字以上の16進数はSentryのIDなどノイズ
_EMAIL_HEX_LOCAL = re.compile(r'^[0-9a-f]{24,}$', re.I)


def _is_valid_email(addr: str) -> bool:
    """メールアドレスが連絡先として有効かを判定する"""
    if _EMAIL_SKIP_EXTS.search(addr):
        return False
    local, _, domain = addr.rpartition("@")
    domain_lower = domain.lower()
    if domain_lower in _EMAIL_NOISE_DOMAINS:
        return False
    # サブドメイン含む既知ノイズドメインチェック
    for nd in _EMAIL_NOISE_DOMAINS:
        if domain_lower.endswith("." + nd):
            return False
    local_lower = local.lower()
    if any(w in local_lower for w in _EMAIL_NOISE_WORDS):
        return False
    if any(w in domain_lower for w in ("example", "sample", "test", "dummy")):
        return False
    if _EMAIL_HEX_LOCAL.match(local_lower):
        return False
    return True

# 公的機関・非営利団体を示す会社名パターン（デフォルトで除外）
_PUBLIC_ENTITY_RE = re.compile(
    r'役所|役場|'
    r'裁判所|検察|'
    r'農業協同組合|漁業協同組合|森林組合|生活協同組合|'
    r'連合会|'
    r'警察署|消防署|消防本部|'
    r'教育委員会|公安委員会|社会福祉協議会|'
    r'市議会|区議会|町議会|村議会|県議会|都議会|道議会|府議会|'
    # 省庁・行政機関（末尾マッチ）
    r'省$|庁$|'
    # 各種委員会・審議会・本部
    r'委員会$|審議会$|推進本部|整備本部|対策本部|'
    # 内閣・国会関連
    r'内閣府|内閣官房|内閣法制局|国立国会|国会図書館|衆議院|参議院|'
    # 公共施設
    r'図書館$|博物館$|美術館$|'
    # 公営法人・特殊法人
    r'財産区|企業団|工業用水道|水道局|'
    # 都道府県庁
    r'都庁|道庁|府庁|県庁|'
    # 協同組合・共済・労働組合
    r'事業協同組合|協同組合|共済組合|労働組合|信用組合|'
    # 商工団体・業界団体
    r'商工会議所|商工会$|同業組合|'
    # 振興・促進・協議会系
    r'振興会|振興組合|促進会|協議会$|推進協議会|'
    # 互助・後援
    r'互助会|後援会|'
    # 広域連合・一部事務組合
    r'広域.{0,10}組合|一部事務組合',
    re.IGNORECASE,
)

# 市区町村名パターン: 会社種別語を含まず市区町村で終わる短い名称
_MUNICIPALITY_RE = re.compile(
    r'^(?!.*(株式|有限|合同|合資|社団|財団|NPO|LLC|LLP|（|\()).{1,15}[都道府県市区町村]$'
)


def _is_public_entity(name: str) -> bool:
    """公的機関・自治体かどうかを判定する"""
    if _PUBLIC_ENTITY_RE.search(name):
        return True
    if _MUNICIPALITY_RE.match(name):
        return True
    return False


# 業種フィルタ（全18業種対応）
# pos: 一致すれば業種適合の強いシグナル
# neg: 一致すれば他業種の強いシグナル
# ロジック: neg に一致 かつ pos に一致しない → 除外
_INDUSTRY_KW: dict = {
    'A': {  # 農業、林業
        'pos': re.compile(r'農業|農園|農場|農産|林業|造林|森林|木材|畜産|養鶏|養豚|果樹|野菜栽培|農耕', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|アプリ開発|建設工事|土木工事|医療|介護|飲食店|不動産', re.I),
    },
    'B': {  # 漁業
        'pos': re.compile(r'漁業|水産|養殖|漁船|水産物|魚介|漁協', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|医療|介護|不動産|飲食', re.I),
    },
    'C': {  # 鉱業、採石業、砂利採取業
        'pos': re.compile(r'鉱業|採石|砂利|採掘|鉱山|砂利採取|砕石', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|医療|介護|飲食|不動産', re.I),
    },
    'D': {  # 建設業
        'pos': re.compile(r'建設|建築|土木|工事|施工|リフォーム|解体|塗装|内装|外装|大工|電気工事|管工事|舗装|基礎工事|造園|設備工事|防水工事', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|アプリ開発|医療機関|介護施設|訪問看護|保育園|農業|漁業|卸売|小売|飲食店', re.I),
    },
    'E': {  # 製造業
        'pos': re.compile(r'製造|加工|生産|部品|金属|機械|化学|食品製造|プラスチック|鉄鋼|鋳造|鍛造|成型|印刷|組立|工場', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|土木工事|医療機関|介護施設|保育園|学習塾|飲食店', re.I),
    },
    'F': {  # 電気・ガス・熱供給・水道業
        'pos': re.compile(r'電力|電気事業|ガス事業|熱供給|水道事業|エネルギー供給', re.I),
        'neg': re.compile(r'システム開発|建設工事|農業|医療|介護|飲食|不動産', re.I),
    },
    'G': {  # 情報通信業
        'pos': re.compile(r'システム|ソフトウェア|プログラム|アプリ|IT|ICT|DX|クラウド|ネットワーク|AI|SaaS|Web|インターネット|通信|情報処理|データ|セキュリティ|デジタル|開発', re.I),
        'neg': re.compile(r'建設工事|土木工事|農業|農産|農園|農場|栽培|畜産|漁業|水産|採掘|介護施設|訪問看護|保育園|調剤薬局|病院|クリニック|運送|物流|飲食店|不動産仲介', re.I),
    },
    'H': {  # 運輸業、郵便業
        'pos': re.compile(r'運送|運輸|物流|配送|輸送|宅配|トラック|航空|海運|倉庫|港湾|引越|郵便|配達|貨物', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|農業|漁業|製造|医療|介護|飲食', re.I),
    },
    'I': {  # 卸売業、小売業
        'pos': re.compile(r'卸売|小売|販売|流通|商社|問屋|仕入|店舗|ショップ|通販|EC|量販|貿易|輸出入|商品販売', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|土木工事|農業|漁業|医療|介護', re.I),
    },
    'J': {  # 金融業、保険業
        'pos': re.compile(r'銀行|証券|保険|信託|融資|貸付|投資|ファンド|リース|クレジット|金融|キャピタル|VC|資産運用', re.I),
        'neg': re.compile(r'建設工事|土木工事|農業|漁業|製造|医療|介護|飲食', re.I),
    },
    'K': {  # 不動産業、物品賃貸業
        'pos': re.compile(r'不動産|賃貸|仲介|分譲|マンション|アパート|土地|建物管理|レンタル|物品賃貸|宅建|管理組合', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|農業|漁業|医療|介護|飲食', re.I),
    },
    'L': {  # 学術研究、専門・技術サービス業
        'pos': re.compile(r'コンサルタント|コンサルティング|調査|研究|設計|デザイン|広告|マーケティング|会計|税理士|弁護士|特許|法律|診断|分析|測量|地質', re.I),
        'neg': re.compile(r'建設工事|土木工事|農業|漁業|介護施設|訪問看護|保育園|飲食店', re.I),
    },
    'M': {  # 宿泊業、飲食サービス業
        'pos': re.compile(r'ホテル|旅館|宿泊|飲食|レストラン|カフェ|居酒屋|料理|食堂|弁当|仕出し|ケータリング|飲食店経営', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|農業|漁業|医療|介護|不動産', re.I),
    },
    'N': {  # 生活関連サービス業、娯楽業
        'pos': re.compile(r'美容|理容|クリーニング|ブライダル|葬儀|娯楽|ゲーム|映画|スポーツ|フィットネス|旅行|観光|写真|ペット', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|農業|漁業|医療|介護', re.I),
    },
    'O': {  # 教育、学習支援業
        'pos': re.compile(r'学校|教育|学習|塾|予備校|語学|研修|スクール|教室|保育|幼稚園|大学|専門学校|習い事|家庭教師', re.I),
        'neg': re.compile(r'システム開発|建設工事|農業|漁業|製造|飲食', re.I),
    },
    'P': {  # 医療、福祉
        'pos': re.compile(r'医療|病院|クリニック|診療所|看護|介護|福祉|訪問|薬局|歯科|リハビリ|保育|障害|高齢|ケア|デイサービス|老人ホーム', re.I),
        'neg': re.compile(r'システム開発|ソフトウェア|建設工事|土木工事|農業|漁業|製造|飲食|不動産', re.I),
    },
    'Q': {  # 複合サービス事業
        'pos': re.compile(r'郵便局|農協|生協|漁協|森林組合|複合サービス', re.I),
        'neg': re.compile(r'システム開発|建設工事|不動産', re.I),
    },
    'R': {  # サービス業（他に分類されないもの）
        'pos': None,  # 広範すぎるためポジティブ判定なし
        'neg': re.compile(r'農業|漁業|採掘|製造工場|建設工事|土木工事', re.I),
    },
}


def _is_industry_mismatch(name: str, business_summary: str, industry: str) -> bool:
    """
    選択業種と会社名・事業概要が明らかに乖離している場合 True を返す。
    ネガティブシグナルが存在し かつ ポジティブシグナルが存在しない場合のみ除外。
    どちらも存在しない（情報不足）場合は除外しない（安全側）。
    """
    kw = _INDUSTRY_KW.get(industry)
    if not kw:
        return False
    text = f"{name} {business_summary}".strip()
    if not text:
        return False
    has_neg = bool(kw['neg'] and kw['neg'].search(text))
    if not has_neg:
        return False
    has_pos = bool(kw['pos'] and kw['pos'].search(text))
    return not has_pos

# お問い合わせ・コンタクトページによくあるパス（メール取得の最優先候補）
_CONTACT_PAGE_PATHS = [
    "/contact", "/contact/", "/contact.html", "/contact.php",
    "/contact-us", "/contactus",
    "/inquiry", "/inquiry/", "/inquiry.html", "/inquiry.php",
    "/toiawase", "/toiawase/", "/toiawase.html",
    "/form", "/form/",
    "/mailform", "/mail/",
]

# 会社概要ページによくあるパス
_CORP_PAGE_PATHS = [
    "/company", "/company/", "/company/profile", "/company/outline",
    "/corporate", "/corporate/profile", "/about", "/about/company",
    "/kaisha", "/gaiyou", "/company-info", "/aboutus",
]

# 採用ページによくあるパス
_RECRUIT_PAGE_PATHS = [
    "/recruit", "/recruit/", "/careers", "/careers/",
    "/jobs", "/join", "/company/recruit", "/saiyo", "/hr", "/recruitment",
]
_RECRUIT_KEYWORDS_RE = re.compile(r'採用|リクルート|recruit|careers?|求人|入社|join\s*us', re.I)

# SNSリンク抽出パターン（HTML全体を対象・href属性以外のJS/JSONも拾う）
_SNS_PATTERNS = {
    "twitter": re.compile(
        r'(https?://(?:www\.)?(?:twitter|x)\.com/'
        r'(?!intent/|search/|hashtag/|share$|home$|login|signup|i/|'
        r'account|badge|widget|oauth|media|explore|trending|settings|'
        r'notifications|messages|tos|privacy|rules|brand|compose/|'
        r'web/status|status/\d)'
        r'(@?[\w][\w._-]{1,40}))',
        re.I,
    ),
    "facebook": re.compile(
        r'(https?://(?:www\.)?facebook\.com/'
        r'(?!sharer/|dialog/|plugins/|share\.php|events/|groups/create|'
        r'pages/create|ads/|help/|login|signup|privacy|policies|legal/|'
        r'photo/|video/|story|permalink|watch/|marketplace/)'
        r'([\w][\w._/-]{0,60}))',
        re.I,
    ),
    "instagram": re.compile(
        r'(https?://(?:www\.)?instagram\.com/'
        r'(?!p/|reel/|reels/|explore/|accounts/|stories/|tv/|ar/|web/|'
        r'legal/|about/|press/|help/)'
        r'([\w][\w._-]{1,40})/?)',
        re.I,
    ),
    "youtube": re.compile(
        r'(https?://(?:www\.)?youtube\.com/(?:channel/|c/|user/|@)([\w._-]+))',
        re.I,
    ),
    "linkedin": re.compile(
        r'(https?://(?:www\.)?linkedin\.com/company/([\w._-]+))',
        re.I,
    ),
    "tiktok": re.compile(
        r'(https?://(?:www\.)?tiktok\.com/@([\w._-]{2,40}))',
        re.I,
    ),
    "line": re.compile(
        r'(https?://lin\.ee/([\w._-]{4,30}))',
        re.I,
    ),
}


def _extract_sns(html: str) -> dict:
    """
    HTML 全体（JS/JSON 含む）から各 SNS の公式アカウント URL を抽出する。
    findall で全候補を取得し、数字のみのIDや極端に短いユーザー名を除いた最良候補を返す。
    """
    sns: dict = {}
    for platform, pattern in _SNS_PATTERNS.items():
        matches = pattern.findall(html)
        best = None
        fallback = None
        for m in matches:
            # findall は複数グループがあればタプル、1グループなら文字列を返す
            if isinstance(m, tuple):
                full_url = m[0]
                username = m[1] if len(m) > 1 else ""
            else:
                full_url = m
                username = ""
            # 数字のみユーザー名（FacebookページIDなど）は後回し
            if username and re.fullmatch(r'\d+', username):
                fallback = fallback or full_url
                continue
            # 1文字以下は除外
            if username and len(username) < 2:
                continue
            best = full_url
            break
        result = best or fallback
        if result:
            sns[platform] = result
    return sns


def _extract_mailto_emails(html: str) -> list:
    """<a href="mailto:..."> タグからメールアドレスを抽出する（正規表現テキスト検索より信頼度が高い）"""
    found = re.findall(
        r'href=["\']mailto:([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})["\'\s>?]',
        html, re.I
    )
    return [e for e in found if _is_valid_email(e)]


def _normalize(text: str) -> str:
    return text.translate(_ZEN2HAN)


def _decode_html(resp) -> str:
    """HTTPレスポンスを正しいエンコーディングでデコードする。
    優先順位: HTML内のmeta charset → HTTPヘッダー → apparent_encoding → UTF-8フォールバック
    """
    raw = resp.content
    # 1. HTML先頭4KBからmeta charset を検索（日本語サイトはShift-JIS宣言が多い）
    head = raw[:4096]
    m = re.search(rb'charset=["\']?\s*([^"\';\s>]+)', head, re.I)
    if m:
        enc = m.group(1).decode("ascii", errors="ignore").strip()
        try:
            codecs.lookup(enc)
            return raw.decode(enc, errors="replace")
        except (LookupError, Exception):
            pass
    # 2. HTTPヘッダーのcharset（iso-8859-1はHTTP/1.1デフォルトのため無視）
    hdr_enc = resp.encoding or ""
    if hdr_enc and hdr_enc.lower() not in ("iso-8859-1", "windows-1252", "latin-1"):
        try:
            return raw.decode(hdr_enc, errors="replace")
        except (LookupError, Exception):
            pass
    # 3. apparent_encoding（chardet自動判別）
    apparent = resp.apparent_encoding or "utf-8"
    try:
        return raw.decode(apparent, errors="replace")
    except Exception:
        return raw.decode("utf-8", errors="replace")


def scrape_contact(url: str) -> dict:
    """URLから電話番号・メールアドレス・description・資本金・SNSを抽出する"""
    if not url:
        return {"phone": "", "email": "", "url": "", "description": "", "capital_raw": None, "sns": {}, "_html": ""}
    try:
        resp = requests.get(url, headers=SCRAPE_HEADERS, timeout=10, allow_redirects=True)
        html = _decode_html(resp)
        normalized_html = _normalize(html)

        soup_orig = BeautifulSoup(html, "lxml")
        soup = BeautifulSoup(normalized_html, "lxml")

        # ── description 抽出（優先度: og:description > description > h1 > title）──
        description = ""
        for meta in soup_orig.find_all("meta"):
            prop = (meta.get("property") or "").lower()
            name = (meta.get("name") or "").lower()
            if prop == "og:description" or name == "description":
                content = (meta.get("content") or "").strip()
                if content and len(content) > 10:
                    description = content[:200]
                    break
        if not description:
            h1 = soup_orig.find("h1")
            if h1:
                description = h1.get_text(strip=True)[:100]
        if not description:
            title = soup_orig.find("title")
            if title:
                description = title.get_text(strip=True)[:100]

        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator=" ")

        # ── 電話番号: <a href="tel:"> 優先（正規表現より高信頼度）──
        tel_links = re.findall(r'href=["\']tel:([0-9+\-().\s]+)["\']', html, re.I)
        tel_phones: list = []
        for t in tel_links:
            cleaned = re.sub(r'[^\d\-]', '', t.translate(_ZEN2HAN)).strip("-")
            digits = re.sub(r'\D', '', cleaned)
            if 8 <= len(digits) <= 12 and cleaned not in tel_phones:
                tel_phones.append(cleaned)
        # フォールバック: テキスト正規表現
        text_phones = [re.sub(r'\s+', '-', p.strip()) for p in PHONE_RE.findall(text)]
        # 重複排除して結合（tel: 優先）
        seen_p: set = set()
        phones: list = []
        for p in tel_phones + text_phones:
            key = re.sub(r'\D', '', p)
            if key not in seen_p:
                seen_p.add(key)
                phones.append(p)

        # ── メール: mailto: リンク優先 + テキスト正規表現フォールバック ──
        mailto_emails = _extract_mailto_emails(html)
        regex_emails = [e for e in EMAIL_RE.findall(html) if _is_valid_email(e)]
        seen_e: set = set()
        emails: list = []
        for e in mailto_emails + regex_emails:
            if e.lower() not in seen_e:
                seen_e.add(e.lower())
                emails.append(e)

        capital_raw = extract_capital(text)

        # ── SNS: findall で全候補取得 → 最良の1件を選ぶ ──
        sns = _extract_sns(html)

        return {
            "phone": phones[0] if phones else "",
            "email": emails[0] if emails else "",
            "url": url,
            "description": description,
            "capital_raw": capital_raw,
            "sns": sns,
            "_html": html,
        }
    except Exception:
        return {"phone": "", "email": "", "url": url, "description": "", "capital_raw": None, "sns": {}, "_html": ""}


def _try_subpage_contact(base_url: str, need_email: bool, missing_sns: set) -> dict:
    """
    コンタクト・概要ページを順に試してメールと SNS を補完する。
    need_email=False かつ missing_sns が空の場合は何もしない。
    返り値: {"email": str, "sns": dict}
    """
    result: dict = {"email": "", "sns": {}}
    if not need_email and not missing_sns:
        return result
    try:
        parsed = urlparse(base_url)
        base   = f"{parsed.scheme}://{parsed.netloc}"
        paths  = ["/contact", "/contact.html", "/inquiry", "/about", "/company", "/corporate"]
        for path in paths:
            if not need_email and not missing_sns:
                break
            sub_url = urljoin(base, path)
            if sub_url == base_url:
                continue
            try:
                r = requests.get(sub_url, headers=SCRAPE_HEADERS, timeout=4, allow_redirects=True)
                if r.status_code != 200:
                    continue
                html = _decode_html(r)
                # メール補完
                if need_email and not result["email"]:
                    found = _extract_mailto_emails(html)
                    if not found:
                        found = [e for e in EMAIL_RE.findall(html) if _is_valid_email(e)]
                    if found:
                        result["email"] = found[0]
                        need_email = False
                # SNS補完
                if missing_sns:
                    found_sns = _extract_sns(html)
                    for platform in list(missing_sns):
                        if platform in found_sns:
                            result["sns"][platform] = found_sns[platform]
                            missing_sns.discard(platform)
            except Exception:
                continue
    except Exception:
        pass
    return result


def scrape_capital_subpages(base_url: str) -> int | None:
    """会社概要ページを巡回して資本金を補完する（メール探索は email_finder が担当）。"""
    if not base_url:
        return None
    try:
        parsed = urlparse(base_url)
        base   = f"{parsed.scheme}://{parsed.netloc}"
        for path in _CORP_PAGE_PATHS[:5]:
            sub_url = urljoin(base, path)
            if sub_url == base_url:
                continue
            try:
                r = requests.get(sub_url, headers=SCRAPE_HEADERS, timeout=5, allow_redirects=True)
                if r.status_code != 200:
                    continue
                text = _normalize(_decode_html(r))
                soup = BeautifulSoup(text, "lxml")
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                capital_raw = extract_capital(soup.get_text(separator=" "))
                if capital_raw is not None:
                    return capital_raw
            except Exception:
                continue
    except Exception:
        pass
    return None


def scrape_recruitment(base_url: str, html: str = "") -> dict:
    """会社Webサイトから採用情報ページを検出する"""
    result = {"has_recruitment": False, "recruit_url": ""}
    if not base_url:
        return result
    try:
        if not html:
            resp = requests.get(base_url, headers=SCRAPE_HEADERS, timeout=8, allow_redirects=True)
            if resp.status_code != 200:
                return result
            html = _decode_html(resp)

        soup = BeautifulSoup(html, "lxml")
        base_netloc = urlparse(base_url).netloc

        # トップページのリンクから採用ページを探す
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            text = a.get_text(strip=True)
            if _RECRUIT_KEYWORDS_RE.search(href) or _RECRUIT_KEYWORDS_RE.search(text):
                full_url = urljoin(base_url, href)
                parsed_full = urlparse(full_url)
                # 同一ドメインのみ、かつ外部求人サイトは除外
                if parsed_full.netloc == base_netloc:
                    result["has_recruitment"] = True
                    result["recruit_url"] = full_url
                    return result

        # リンクから見つからない場合、共通パスに HEAD リクエストを試す
        base = f"{urlparse(base_url).scheme}://{base_netloc}"
        for path in _RECRUIT_PAGE_PATHS[:4]:
            sub_url = urljoin(base, path)
            try:
                r = requests.head(sub_url, headers=SCRAPE_HEADERS, timeout=3, allow_redirects=True)
                if r.status_code == 200:
                    result["has_recruitment"] = True
                    result["recruit_url"] = sub_url
                    return result
            except Exception:
                continue
    except Exception:
        pass
    return result


def _gmaps_find_place(query: str) -> str:
    """Places API で Place ID を検索して返す。見つからなければ空文字。"""
    resp = requests.get(GMAPS_FIND_URL, params={
        "input": query,
        "inputtype": "textquery",
        "fields": "place_id,name",
        "language": "ja",
        "key": GOOGLE_MAPS_API_KEY,
    }, timeout=8)
    candidates = resp.json().get("candidates", [])
    return candidates[0]["place_id"] if candidates else ""


def find_by_google_maps(company_name: str, address: str = "") -> dict:
    """Google Maps Places API で電話番号・WebサイトURL・座標を取得する。"""
    if not GOOGLE_MAPS_API_KEY:
        return {"phone": "", "url": "", "maps_url": "", "lat": "", "lng": "", "source": ""}
    try:
        # 検索クエリ: 住所+社名 → 見つからなければ社名のみで再試行
        place_id = ""
        if address:
            place_id = _gmaps_find_place(f"{address} {company_name}")
        if not place_id:
            place_id = _gmaps_find_place(company_name)
        if not place_id:
            return {"phone": "", "url": "", "maps_url": "", "lat": "", "lng": "", "source": ""}

        # 詳細情報取得（電話・URL・住所・座標）
        detail_resp = requests.get(GMAPS_DETAIL_URL, params={
            "place_id": place_id,
            "fields": "formatted_phone_number,international_phone_number,website,name,geometry",
            "language": "ja",
            "key": GOOGLE_MAPS_API_KEY,
        }, timeout=8)
        detail = detail_resp.json().get("result", {})
        geo    = detail.get("geometry", {}).get("location", {})

        # 電話番号: formatted_phone_number 優先、なければ international_phone_number
        phone = detail.get("formatted_phone_number") or detail.get("international_phone_number", "")

        return {
            "phone":    phone,
            "url":      detail.get("website", ""),
            "maps_url": f"https://www.google.com/maps/place/?q=place_id:{place_id}",
            "lat":      geo.get("lat", ""),
            "lng":      geo.get("lng", ""),
            "source":   "GoogleMaps",
        }
    except Exception:
        return {"phone": "", "url": "", "maps_url": "", "lat": "", "lng": "", "source": ""}


def find_url_by_search(company_name: str) -> str:
    """DuckDuckGoで公式URLを検索（排他制御あり・フォールバック用）"""
    with _ddgs_lock:
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(f"{company_name} 公式サイト", max_results=5))
            for r in results:
                href = r.get("href", "")
                if href and not any(s in href for s in SKIP_DOMAINS):
                    return href
        except Exception:
            pass
        finally:
            time.sleep(1.0)
    return ""


def _enrich_worker(job_id: str, data: list):
    """バックグラウンドで全社の連絡先を補完してジョブ状態を更新する"""
    job = _jobs[job_id]
    total = len(data)

    def process_one(idx: int):
        company = data[idx]
        name = company.get("会社名", "")
        address = company.get("住所", "")
        url = company.get("WebサイトURL", "").strip()
        phone = company.get("電話番号", "").strip()
        capital_raw = company.get("_capital_raw") or None
        source_tag = ""

        # Step1: Google Maps で電話番号・URL・座標を取得
        maps = find_by_google_maps(name, address)
        maps_url = maps.get("maps_url", "")
        maps_lat = maps.get("lat", "")
        maps_lng = maps.get("lng", "")
        if maps["phone"] and not phone:
            phone = maps["phone"]
            source_tag = "Maps"
        if maps["url"] and not url:
            url = maps["url"]

        # Step2: URLがなければDuckDuckGoで検索
        if not url:
            url = find_url_by_search(name)
            if url and not source_tag:
                source_tag = "検索"

        # Step3: Webサイトをスクレイピング（電話・事業概要・資本金・SNS）
        contact    = scrape_contact(url)
        description = contact.get("description", "")
        sns        = contact.get("sns", {})
        html_cache = contact.get("_html", "")
        if capital_raw is None:
            capital_raw = contact.get("capital_raw")

        # Step3b: 資本金が未取得なら会社概要サブページを試す
        if capital_raw is None and url:
            capital_raw = scrape_capital_subpages(url)

        # Step3c: メール・SNS補完（メインページ未取得分をコンタクト/概要ページで補完）
        email = contact.get("email", "")
        missing_sns = set(_SNS_PATTERNS.keys()) - set(sns.keys())
        if url and (not email or missing_sns):
            sub = _try_subpage_contact(url, need_email=not email, missing_sns=missing_sns)
            if not email and sub["email"]:
                email = sub["email"]
            for platform, url_ in sub["sns"].items():
                sns[platform] = url_
        emails_detail = (
            [{"address": email, "source": "contact_page" if email and not contact.get("email") else "main_page",
              "confidence": "high", "suspicious": False}]
            if email else []
        )

        # Step4: 採用情報ページを検出（取得済み HTML を再利用）
        recruit = scrape_recruitment(url, html_cache) if url else {"has_recruitment": False, "recruit_url": ""}

        result = dict(company)
        result["電話番号"]     = phone or contact.get("phone", "")
        result["メールアドレス"] = email
        result["_emails_detail"] = emails_detail
        if not result.get("WebサイトURL") and url:
            result["WebサイトURL"] = url
        if description and not result.get("事業概要"):
            result["事業概要"] = description
        if capital_raw is not None:
            result["_capital_raw"] = capital_raw
            result["資本金"] = format_capital(capital_raw)
        result["採用情報"] = "採用中" if recruit["has_recruitment"] else ""
        result["採用ページURL"] = recruit["recruit_url"]
        result["SNS_Twitter"]   = sns.get("twitter",   "")
        result["SNS_Facebook"]  = sns.get("facebook",  "")
        result["SNS_Instagram"] = sns.get("instagram", "")
        result["SNS_TikTok"]    = sns.get("tiktok",    "")
        result["SNS_Line"]      = sns.get("line",       "")
        result["_lat"] = maps_lat
        result["_lng"] = maps_lng

        got_phone = bool(result["電話番号"])
        got_email = bool(result["メールアドレス"])
        event = {
            "idx": idx,
            "name": name,
            "phone": result["電話番号"],
            "email": result["メールアドレス"],
            "emails_detail": emails_detail,
            "url": url,
            "maps_url": maps_url,
            "description": description,
            "capital_raw": capital_raw,
            "capital_str": format_capital(capital_raw) if capital_raw else "",
            "has_recruitment": recruit["has_recruitment"],
            "recruit_url": recruit["recruit_url"],
            "sns_twitter":   sns.get("twitter",   ""),
            "sns_facebook":  sns.get("facebook",  ""),
            "sns_instagram": sns.get("instagram", ""),
            "sns_tiktok":    sns.get("tiktok",    ""),
            "sns_line":      sns.get("line",       ""),
            "lat": maps_lat,
            "lng": maps_lng,
            "success": got_phone or got_email,
            "source": source_tag,
            "done": False,
        }
        job["results"][idx] = result
        job["events"].append(event)

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(process_one, i) for i in range(total)]
        for f in as_completed(futures):
            try:
                f.result()
            except Exception:
                pass

    job["events"].append({"done": True, "results": job["results"]})
    job["finished"] = True


@app.route("/api/enrich/start", methods=["POST"])
def enrich_start():
    data = (request.json or {}).get("data", [])
    if not data:
        return jsonify({"success": False, "error": "データがありません"})

    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "results": [None] * len(data),
        "events": [],
        "finished": False,
        "total": len(data),
    }

    t = threading.Thread(target=_enrich_worker, args=(job_id, data), daemon=True)
    t.start()

    return jsonify({"success": True, "job_id": job_id, "total": len(data)})


@app.route("/api/enrich/stream/<job_id>")
def enrich_stream(job_id: str):
    def generate():
        sent = 0
        while True:
            job = _jobs.get(job_id)
            if not job:
                yield f"data: {json.dumps({'error': 'job not found'})}\n\n"
                return

            events = job["events"]
            while sent < len(events):
                yield f"data: {json.dumps(events[sent], ensure_ascii=False)}\n\n"
                sent += 1

            if job["finished"] and sent >= len(events):
                _jobs.pop(job_id, None)
                return

            time.sleep(0.15)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/download", methods=["POST"])
def download():
    data = (request.json or {}).get("data", [])

    # 内部フィールド（_ プレフィックス）を除外してエクスポート
    export_data = [
        {k: v for k, v in row.items() if not k.startswith("_")}
        for row in data
    ]

    output = io.StringIO()
    if export_data:
        writer = csv.DictWriter(output, fieldnames=list(export_data[0].keys()))
        writer.writeheader()
        writer.writerows(export_data)
    else:
        output.write("データがありません\n")

    output.seek(0)
    byte_output = io.BytesIO(output.getvalue().encode("utf-8-sig"))

    return send_file(
        byte_output,
        mimetype="text/csv",
        as_attachment=True,
        download_name="営業リスト.csv",
    )


if __name__ == "__main__":
    import threading, webbrowser, time as _time

    def _open_browser():
        _time.sleep(1.5)
        url = "http://127.0.0.1:8080/" + ("" if os.getenv("GBIZ_API_TOKEN", "") else "setup")
        webbrowser.open(url)

    threading.Thread(target=_open_browser, daemon=True).start()
    app.run(host="127.0.0.1", port=8080, debug=False, use_reloader=False, threaded=True)
