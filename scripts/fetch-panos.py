#!/usr/bin/env python3

import os
import time
import random
import urllib.parse
import urllib.robotparser
from collections import deque
from pathlib import Path

import requests
from bs4 import BeautifulSoup


# ==========================================
# 設定項目
# ==========================================
BASE_DOMAIN = "https://paloaltonetworks.com"

# 対象バージョン（保存先フォルダ名になります）
PANOS_VERSION = "11.2"  # または "latest"

# 取得対象の起点URLと許可プレフィックス
START_URL = "https://paloaltonetworks.com"
ALLOWED_PREFIX = "https://paloaltonetworks.com"

# プロジェクトルート基準で data/raw/PAN-OS-{{バージョン}}/ を指定
PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = str(PROJECT_ROOT / "data" / "raw" / f"PAN-OS-{PANOS_VERSION}")
# ==========================================

# アクセス間隔（秒）：サーバー負荷軽減・WAFブロック回避のため2〜4秒推奨
MIN_DELAY = 2.0
MAX_DELAY = 4.0

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
# ==========================================


def init_robot_parser(base_url: str) -> urllib.robotparser.RobotFileParser:
    rp = urllib.robotparser.RobotFileParser()
    robots_url = urllib.parse.urljoin(base_url, "/robots.txt")
    rp.set_url(robots_url)
    try:
        rp.read()
        print(f"[INFO] Loaded robots.txt from {robots_url}")
    except Exception as e:
        print(f"[WARN] Could not read robots.txt ({e}). Proceeding carefully.")
    return rp


def normalize_url(url: str) -> str:
    # フラグメント(#)とクエリパラメータ(?)を削除して正規化
    clean_url = urllib.parse.urldefrag(url)[0].split("?")[0]
    return clean_url.rstrip("/")


def url_to_filepath(url: str, output_dir: str) -> str:
    parsed = urllib.parse.urlparse(url)
    rel_path = parsed.path.lstrip("/")
    if not rel_path:
        rel_path = "index.html"
    elif not rel_path.endswith(".html"):
        rel_path = f"{rel_path}.html"
    return os.path.join(output_dir, rel_path)


def fetch_with_retry(session: requests.Session, url: str, max_retries: int = 3):
    for attempt in range(1, max_retries + 1):
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200:
                return resp
            elif resp.status_code == 429:
                wait_sec = 30 * attempt
                print(f"[RATE LIMIT] 429 Too Many Requests. Waiting {wait_sec}s...")
                time.sleep(wait_sec)
            elif resp.status_code in (403, 404):
                print(f"[SKIP] HTTP {resp.status_code}: {url}")
                return None
            else:
                print(f"[WARN] HTTP {resp.status_code} on {url} (Attempt {attempt}/{max_retries})")
                time.sleep(5)
        except requests.RequestException as e:
            print(f"[ERROR] Request failed for {url}: {e} (Attempt {attempt}/{max_retries})")
            time.sleep(5)
    return None


def main():
    rp = init_robot_parser(BASE_DOMAIN)

    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })

    visited = set()
    queue = deque([normalize_url(START_URL)])
    saved_count = 0

    print(f"[START] Crawling under: {ALLOWED_PREFIX}")

    while queue:
        current_url = queue.popleft()

        if current_url in visited:
            continue
        visited.add(current_url)

        if not current_url.startswith(ALLOWED_PREFIX):
            continue

        # robots.txt のルールを確認
        if not rp.can_fetch(USER_AGENT, current_url):
            print(f"[ROBOTS DISALLOW] Skipping: {current_url}")
            continue

        save_path = url_to_filepath(current_url, OUTPUT_DIR)

        # すでにローカルに保存済みの場合はスキップ（中断後の再開用）
        if os.path.exists(save_path):
            print(f"[EXISTS] Reading links from local file: {save_path}")
            with open(save_path, "r", encoding="utf-8") as f:
                html_content = f.read()
        else:
            resp = fetch_with_retry(session, current_url)
            if resp is None:
                continue

            content_type = resp.headers.get("Content-Type", "")
            if "text/html" not in content_type:
                continue

            html_content = resp.text
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(html_content)

            saved_count += 1
            print(f"[{saved_count}] Saved: {current_url} -> {save_path}")

            # サーバー負荷対策のランダムウェイト
            time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))

        # ページ内のリンクを抽出してキューへ追加
        soup = BeautifulSoup(html_content, "html.parser")
        for a_tag in soup.find_all("a", href=True):
            raw_href = a_tag["href"]
            # PDFや画像等のバイナリリンクを除外
            if any(raw_href.lower().endswith(ext) for ext in [".pdf", ".png", ".jpg", ".jpeg", ".gif", ".zip"]):
                continue

            next_url = normalize_url(urllib.parse.urljoin(current_url + "/", raw_href))
            if next_url.startswith(ALLOWED_PREFIX) and next_url not in visited:
                queue.append(next_url)

    print(f"[DONE] Finished! Total newly saved HTML files: {saved_count}")


if __name__ == "__main__":
    main()
