"""
【役割】米国パイプラインの共通設定 (SEC の User-Agent・データ置き場)
【呼び出し元】us_analyzer / edgar_10k_downloader / companyfacts_to_xbrl_store / us_yuho_audit
【状態】稼働 (手動実行の米国ツールが使う)。連絡先メールは backend/.env の SEC_CONTACT_EMAIL、データ置き場は EDGAR_DATA_DIR。一覧: us_financial_analysis/README.md

US Financial Analysis System - Configuration
"""
import os
from pathlib import Path

# === Paths ===
PROJECT_ROOT = Path(__file__).resolve().parent
US_XBRL_STORE = PROJECT_ROOT / "us_xbrl_store"
OUTPUT_DIR = PROJECT_ROOT / "output"

# SEC EDGAR の生データ (companyfacts・company_tickers.json・10-K 原本)。旧 E:/PDF/US Company。
# Mac では us_financial_analysis/edgar_data/ (git 管理外) が既定。環境変数 EDGAR_DATA_DIR で変更可
EDGAR_DATA_DIR = Path(os.environ.get("EDGAR_DATA_DIR") or (PROJECT_ROOT / "edgar_data"))
COMPANYFACTS_DIR = EDGAR_DATA_DIR / "companyfacts"
COMPANY_TICKERS_FILE = EDGAR_DATA_DIR / "company_tickers.json"
FILING_DIR = EDGAR_DATA_DIR / "10-K"  # 10-K filings stored here

# === SEC EDGAR API ===
# 連絡先メールはコードに書かない (公開リポ)。環境変数か backend/.env の SEC_CONTACT_EMAIL から読む
def _read_env_file(path: Path) -> dict:
    vals = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return vals


SEC_EMAIL = os.environ.get("SEC_CONTACT_EMAIL") or _read_env_file(PROJECT_ROOT.parent / "backend" / ".env").get("SEC_CONTACT_EMAIL", "")
# SEC は連絡先の無い User-Agent を 403 で拒否することがある → 未設定なら取得系スクリプトで警告が出る
SEC_USER_AGENT = f"StockFlow Research {SEC_EMAIL}" if SEC_EMAIL else "StockFlow Research (contact via kinmyakucode.com)"
SEC_BASE_URL = "https://data.sec.gov"
SEC_EFTS_URL = "https://efts.sec.gov/LATEST"
SEC_ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"

# Rate limit: SEC requires max 10 requests/sec
SEC_RATE_LIMIT = 0.12  # seconds between requests (≈8 req/sec, safe margin)

# === Analysis ===
# LLM settings (same as Japanese system)
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen3:14b"
OLLAMA_NUM_CTX = 32000

# Target years for analysis
TARGET_YEARS = [2020, 2021, 2022, 2023, 2024, 2025]

# === US-GAAP → Internal field mapping ===
# Mirrors the Japanese xbrl_store field names for compatibility
# See us_tag_mapping.py for the full mapping
