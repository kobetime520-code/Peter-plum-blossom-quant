"""factory/warehouse/paths.py — 乾跑模式路徑切換（2027Q1 L2，right_tech_spec.md §7）

環境變數：
  RADAR_DRY_RUN=1   啟用乾跑
  RADAR_OUT_DIR     乾跑所有輸出位置；預設 <repo>/_dryrun/<YYYYMMDD_HHMMSS>/（_dryrun/ 已 gitignore）
  RADAR_INPUT_DIR   唯讀輸入（記憶海、快取）來源；預設程式所在目錄。
                    在 worktree 乾跑時指向主工作樹，取得真實記憶海與快取（只讀不寫）。

正式模式（未設 RADAR_DRY_RUN）：out_path／in_path 原樣回傳檔名（相對 cwd），
與 V9.8 的 open(檔名) 行為逐字相同 —— 正式排程零行為改變。
"""
import hashlib
import os
from datetime import datetime

_REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_out_dir_cache = None


def is_dry_run() -> bool:
    return os.environ.get("RADAR_DRY_RUN") == "1"


def out_dir() -> str:
    """乾跑輸出目錄（同一行程內固定為第一次呼叫時決定的時間戳目錄，必要時建立）。"""
    global _out_dir_cache
    if _out_dir_cache is None:
        d = os.environ.get("RADAR_OUT_DIR") or os.path.join(
            _REPO_DIR, "_dryrun", datetime.now().strftime("%Y%m%d_%H%M%S"))
        os.makedirs(d, exist_ok=True)
        _out_dir_cache = os.path.abspath(d)
    return _out_dir_cache


def input_dir() -> str:
    return os.path.abspath(os.environ.get("RADAR_INPUT_DIR") or _REPO_DIR)


def reset() -> None:
    """測試用：清除已決定的輸出目錄（環境變數改變後重新解析）。"""
    global _out_dir_cache
    _out_dir_cache = None


def out_path(name: str) -> str:
    """乾跑 → RADAR_OUT_DIR/name；正式 → name（原樣）。"""
    if not is_dry_run():
        return name
    return os.path.join(out_dir(), name)


def in_path(name: str) -> str:
    """乾跑 → OUT_DIR 已有該檔則用之，否則 RADAR_INPUT_DIR/name；正式 → name（原樣）。"""
    if not is_dry_run():
        return name
    p = os.path.join(out_dir(), name)
    if os.path.exists(p):
        return p
    return os.path.join(input_dir(), name)


def sha256_of(path: str) -> str:
    """檔案 SHA-256；不存在回 ""（G9：乾跑前後根目錄記憶海不變）。"""
    if not path or not os.path.exists(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
