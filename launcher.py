"""
営業リスト作成ツール ランチャー
PyInstaller でバンドルされた場合でも正しいパスでFlaskを起動し、
ブラウザを自動で開く。
"""
import os
import sys
import threading
import time
import webbrowser

# PyInstaller バンドル時のリソースパス解決
def resource_path(relative_path):
    if getattr(sys, "frozen", False):
        base_dir = sys._MEIPASS
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, relative_path)

# .env はユーザーの手元（実行ファイルの隣）に置く
def get_env_path():
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), ".env")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")

# templates / static をバンドルパスに向ける
os.environ["FLASK_TEMPLATE_FOLDER"] = resource_path("templates")
os.environ["FLASK_STATIC_FOLDER"] = resource_path("static") if os.path.exists(resource_path("static")) else ""
os.environ["DOTENV_PATH"] = get_env_path()

# app.py をインポート（ここで Flask アプリ生成）
import app as flask_app

PORT = 8080

def open_browser():
    time.sleep(1.5)
    # APIトークン未設定ならセットアップページを開く
    token = os.getenv("GBIZ_API_TOKEN", "")
    if not token:
        webbrowser.open(f"http://127.0.0.1:{PORT}/setup")
    else:
        webbrowser.open(f"http://127.0.0.1:{PORT}/")

if __name__ == "__main__":
    t = threading.Thread(target=open_browser, daemon=True)
    t.start()
    flask_app.app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False, threaded=True)
