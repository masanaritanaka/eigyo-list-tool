# 営業リスト作成ツール

## 課題
法人営業でターゲット企業の連絡先（電話・メール・SNS）を一社ずつ手作業で調べるのは非効率で、数十社規模になると現実的でない。

## 解決
gBizINFO API で法人情報を検索し、Webスクレイピング・Google Maps Places API で連絡先や SNS を自動補完する営業リスト作成ツールを構築。業種・エリア・資本金で絞り込み、最大150社の詳細情報を並列取得してCSVエクスポートできる。

## 技術構成
- **Backend**: Python / Flask
- **法人検索**: gBizINFO API（業種・エリア・資本金フィルタ、最大3ページ並列取得）
- **連絡先補完**: Google Maps Places API（電話番号・座標）、DuckDuckGo 検索（公式URL特定）
- **Webスクレイピング**: BeautifulSoup / lxml
  - 電話番号: `tel:` リンク優先 → テキスト正規表現フォールバック
  - メール: `mailto:` リンク → 正規表現 → コンタクト/会社概要ページ巡回 → PDF内テキスト抽出
  - メール信頼度判定: ノイズ除外（Sentry ID・フリーメール等）、ドメイン不一致検出
  - SNS: Twitter / Facebook / Instagram / TikTok / LINE / YouTube / LinkedIn 自動抽出
  - 採用ページ検出: リンクテキスト・共通パスの HEAD リクエストで判定
  - robots.txt 遵守（ドメイン単位キャッシュ）
- **並列処理**: ThreadPoolExecutor（詳細取得20並列、連絡先補完8並列）
- **リアルタイム通知**: Server-Sent Events（処理進捗をストリーミング）
- **エクスポート**: CSV（UTF-8 BOM付き、Excel対応）
- **デスクトップ配布**: PyInstaller ランチャー対応（非エンジニア向け）
- **フロントエンド**: Bootstrap 5 / DataTables / Google Maps JavaScript API

## 使い方

```bash
git clone https://github.com/masanaritanaka/eigyo-list-tool.git
cd eigyo-list-tool
pip install -r requirements.txt
cp .env.example .env
# .env に gBizINFO APIトークン（必須）と Google Maps APIキー（任意）を設定
python app.py
```

ブラウザで `http://127.0.0.1:8080` が自動で開きます。APIキー未設定時はセットアップ画面に遷移します。

---
開発: Nekko Lab（Ryu / masanaritanaka）

