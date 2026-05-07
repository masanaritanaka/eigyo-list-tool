# 営業リスト作成ツール

gBizINFO APIを使って法人情報を検索し、Webサイトのスクレイピング・Google Mapsによる連絡先補完を行う営業リスト作成ツールです。

## 機能

- 業種・エリア・資本金・キーワードで法人を絞り込み検索
- 電話番号・メールアドレス・SNSアカウントを自動収集
- 採用情報の有無を検出
- CSV形式でエクスポート

## 必要なAPIキー

このツールを使うには以下のAPIキーを自分で取得してください。

### 1. gBizINFO APIトークン（必須）

1. [gBizINFO](https://info.gbiz.go.jp/) にアクセス
2. 「APIアクセストークン発行」からトークンを取得（無料・要登録）

### 2. Google Maps Places API キー（任意）

電話番号・座標の自動取得に使用します。なくても動作しますが精度が下がります。

1. [Google Cloud Console](https://console.cloud.google.com/) にアクセス
2. プロジェクトを作成し **Places API** を有効化
3. 「APIとサービス」→「認証情報」からAPIキーを作成

## セットアップ

### 1. リポジトリをクローン

```bash
git clone https://github.com/YOUR_USERNAME/eigyo-list-tool.git
cd eigyo-list-tool
```

### 2. 依存パッケージをインストール

```bash
pip install -r requirements.txt
```

### 3. 環境変数を設定

`.env.example` をコピーして `.env` を作成し、取得したAPIキーを貼り付けます。

```bash
cp .env.example .env
```

`.env` を編集：

```
GBIZ_API_TOKEN=取得したトークンをここに貼り付け
GOOGLE_MAPS_API_KEY=取得したAPIキーをここに貼り付け（任意）
```

### 4. 起動

```bash
python app.py
```

ブラウザで http://127.0.0.1:8080 が自動的に開きます。

APIキー未設定の場合はセットアップ画面（`/setup`）に遷移します。

## ファイル構成

```
├── app.py              # Flaskアプリ本体
├── email_finder.py     # メールアドレス探索モジュール
├── launcher.py         # PyInstallerビルド用ランチャー
├── templates/
│   ├── index.html      # メイン画面
│   └── setup.html      # APIキー設定画面
├── requirements.txt    # 依存パッケージ
├── .env.example        # 環境変数テンプレート
└── .gitignore
```

## 注意事項

- `.env` ファイルはGitで管理されません。APIキーを他人と共有しないでください。
- gBizINFO APIの利用規約に従って使用してください。
- スクレイピングは各Webサイトの利用規約を確認した上でご利用ください。
