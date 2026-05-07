# -*- coding: utf-8 -*-
"""
大盘云图数据抓取模块

从 dapanyuntu.com (A股) 和 finviz.com (美股) 抓取市场云图数据。

用法：
    fetcher = MarketCloudFetcher(config)
    a_data = fetcher.fetch_a_stock()
    us_data = fetcher.fetch_us_stock()
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any

import requests

logger = logging.getLogger(__name__)

# ── 美股 GICS 板块映射（S&P 500 成分股 → 板块）──

_US_SECTOR_CN: dict[str, str] = {
    "Communication Services": "通信服务",
    "Consumer Discretionary": "可选消费",
    "Consumer Staples": "日常消费",
    "Energy": "能源",
    "Financials": "金融",
    "Health Care": "医疗保健",
    "Industrials": "工业",
    "Information Technology": "信息技术",
    "Materials": "原材料",
    "Real Estate": "房地产",
    "Utilities": "公用事业",
    "Other": "其他",
}

_US_SECTOR_MAP: dict[str, str] = {
    # Communication Services
    "GOOG": "Communication Services", "GOOGL": "Communication Services",
    "META": "Communication Services", "NFLX": "Communication Services",
    "DIS": "Communication Services", "CMCSA": "Communication Services",
    "CHTR": "Communication Services", "T": "Communication Services",
    "VZ": "Communication Services", "TMUS": "Communication Services",
    "FOX": "Communication Services", "FOXA": "Communication Services",
    "LYV": "Communication Services", "NWS": "Communication Services",
    "NWSA": "Communication Services", "PSKY": "Communication Services",
    "TKO": "Communication Services", "WBD": "Communication Services",
    "OMC": "Communication Services", "TTD": "Communication Services",
    "EA": "Communication Services", "TTWO": "Communication Services",
    "SATS": "Communication Services",
    # Consumer Discretionary
    "AMZN": "Consumer Discretionary", "TSLA": "Consumer Discretionary",
    "HD": "Consumer Discretionary", "MCD": "Consumer Discretionary",
    "NKE": "Consumer Discretionary", "LOW": "Consumer Discretionary",
    "SBUX": "Consumer Discretionary", "TJX": "Consumer Discretionary",
    "BKNG": "Consumer Discretionary", "CMG": "Consumer Discretionary",
    "DHI": "Consumer Discretionary", "LEN": "Consumer Discretionary",
    "NVR": "Consumer Discretionary", "PHM": "Consumer Discretionary",
    "ORLY": "Consumer Discretionary", "AZO": "Consumer Discretionary",
    "GPC": "Consumer Discretionary", "DECK": "Consumer Discretionary",
    "RL": "Consumer Discretionary", "LULU": "Consumer Discretionary",
    "ROST": "Consumer Discretionary", "YUM": "Consumer Discretionary",
    "DPZ": "Consumer Discretionary", "DRI": "Consumer Discretionary",
    "EBAY": "Consumer Discretionary", "DASH": "Consumer Discretionary",
    "ABNB": "Consumer Discretionary", "HLT": "Consumer Discretionary",
    "MAR": "Consumer Discretionary", "CCL": "Consumer Discretionary",
    "RCL": "Consumer Discretionary", "NCLH": "Consumer Discretionary",
    "EXPE": "Consumer Discretionary", "TPR": "Consumer Discretionary",
    "HAS": "Consumer Discretionary", "BBY": "Consumer Discretionary",
    "CASY": "Consumer Discretionary", "TSCO": "Consumer Discretionary",
    "ULTA": "Consumer Discretionary", "WSM": "Consumer Discretionary",
    "LVS": "Consumer Discretionary", "MGM": "Consumer Discretionary",
    "WYNN": "Consumer Discretionary", "CVNA": "Consumer Discretionary",
    "F": "Consumer Discretionary", "GM": "Consumer Discretionary",
    "APTV": "Consumer Discretionary",
    # Consumer Staples
    "KO": "Consumer Staples", "PEP": "Consumer Staples",
    "COST": "Consumer Staples", "WMT": "Consumer Staples",
    "PG": "Consumer Staples", "PM": "Consumer Staples",
    "MO": "Consumer Staples", "MDLZ": "Consumer Staples",
    "CL": "Consumer Staples", "KMB": "Consumer Staples",
    "GIS": "Consumer Staples", "SYY": "Consumer Staples",
    "KR": "Consumer Staples", "ADM": "Consumer Staples",
    "BG": "Consumer Staples", "TSN": "Consumer Staples",
    "STZ": "Consumer Staples", "TAP": "Consumer Staples",
    "KDP": "Consumer Staples", "MNST": "Consumer Staples",
    "BF-B": "Consumer Staples", "HSY": "Consumer Staples",
    "CAG": "Consumer Staples", "CPB": "Consumer Staples",
    "HRL": "Consumer Staples", "KHC": "Consumer Staples",
    "MKC": "Consumer Staples", "SJM": "Consumer Staples",
    "DG": "Consumer Staples", "DLTR": "Consumer Staples",
    "TGT": "Consumer Staples", "EL": "Consumer Staples",
    "CHD": "Consumer Staples", "CLX": "Consumer Staples",
    "KVUE": "Consumer Staples",
    # Energy
    "XOM": "Energy", "CVX": "Energy", "COP": "Energy",
    "EOG": "Energy", "SLB": "Energy", "MPC": "Energy",
    "PSX": "Energy", "VLO": "Energy", "OXY": "Energy",
    "PXD": "Energy", "DVN": "Energy", "HAL": "Energy",
    "BKR": "Energy", "FANG": "Energy", "HES": "Energy",
    "KMI": "Energy", "OKE": "Energy", "TRGP": "Energy",
    "WMB": "Energy", "APA": "Energy", "CTRA": "Energy",
    "EQT": "Energy", "EXE": "Energy", "TPL": "Energy",
    # Financials
    "BRK-B": "Financials", "JPM": "Financials", "V": "Financials",
    "MA": "Financials", "BAC": "Financials", "WFC": "Financials",
    "GS": "Financials", "MS": "Financials", "C": "Financials",
    "AXP": "Financials", "BLK": "Financials", "SCHW": "Financials",
    "CB": "Financials", "PGR": "Financials", "TRV": "Financials",
    "AIG": "Financials", "MET": "Financials", "PRU": "Financials",
    "AFL": "Financials", "ALL": "Financials", "HIG": "Financials",
    "AIZ": "Financials", "CINF": "Financials", "L": "Financials",
    "WRB": "Financials", "EG": "Financials", "AJG": "Financials",
    "AON": "Financials", "BRO": "Financials", "ERIE": "Financials",
    "MRSH": "Financials", "WTW": "Financials", "ACGL": "Financials",
    "AMP": "Financials", "APO": "Financials", "ARES": "Financials",
    "BEN": "Financials", "BX": "Financials", "IVZ": "Financials",
    "KKR": "Financials", "NTRS": "Financials", "PFG": "Financials",
    "RJF": "Financials", "STT": "Financials", "TROW": "Financials",
    "BK": "Financials", "CFG": "Financials", "FITB": "Financials",
    "HBAN": "Financials", "KEY": "Financials", "MTB": "Financials",
    "PNC": "Financials", "RF": "Financials", "TFC": "Financials",
    "USB": "Financials", "COF": "Financials", "PYPL": "Financials",
    "SYF": "Financials", "HOOD": "Financials", "IBKR": "Financials",
    "CBOE": "Financials", "CME": "Financials", "COIN": "Financials",
    "FDS": "Financials", "ICE": "Financials", "MCO": "Financials",
    "MSCI": "Financials", "NDAQ": "Financials", "SPGI": "Financials",
    # Health Care
    "UNH": "Health Care", "JNJ": "Health Care", "LLY": "Health Care",
    "ABBV": "Health Care", "MRK": "Health Care", "PFE": "Health Care",
    "TMO": "Health Care", "ABT": "Health Care", "DHR": "Health Care",
    "BMY": "Health Care", "AMGN": "Health Care", "GILD": "Health Care",
    "MDT": "Health Care", "ISRG": "Health Care", "SYK": "Health Care",
    "BSX": "Health Care", "ZTS": "Health Care", "VRTX": "Health Care",
    "REGN": "Health Care", "CI": "Health Care", "ELV": "Health Care",
    "HUM": "Health Care", "CNC": "Health Care", "CVS": "Health Care",
    "HCA": "Health Care", "BIIB": "Health Care", "MRNA": "Health Care",
    "INCY": "Health Care", "TECH": "Health Care", "A": "Health Care",
    "CRL": "Health Care", "DGX": "Health Care", "IDXX": "Health Care",
    "IQV": "Health Care", "LH": "Health Care", "MTD": "Health Care",
    "RVTY": "Health Care", "WAT": "Health Care", "DXCM": "Health Care",
    "EW": "Health Care", "GEHC": "Health Care", "PODD": "Health Care",
    "STE": "Health Care", "ZBH": "Health Care", "CAH": "Health Care",
    "COR": "Health Care", "HSIC": "Health Care", "MCK": "Health Care",
    "ALGN": "Health Care", "BAX": "Health Care", "BDX": "Health Care",
    "COO": "Health Care", "RMD": "Health Care", "SOLV": "Health Care",
    "WST": "Health Care", "VTRS": "Health Care", "DVA": "Health Care",
    "UHS": "Health Care",
    # Industrials
    "CAT": "Industrials", "DE": "Industrials", "UNP": "Industrials",
    "UPS": "Industrials", "RTX": "Industrials", "HON": "Industrials",
    "BA": "Industrials", "GE": "Industrials", "LMT": "Industrials",
    "NOC": "Industrials", "GD": "Industrials", "MMM": "Industrials",
    "ETN": "Industrials", "EMR": "Industrials", "ITW": "Industrials",
    "PH": "Industrials", "ROK": "Industrials", "DOV": "Industrials",
    "XYL": "Industrials", "OTIS": "Industrials", "CARR": "Industrials",
    "PCAR": "Industrials", "FAST": "Industrials", "GWW": "Industrials",
    "FDX": "Industrials", "CSX": "Industrials", "NSC": "Industrials",
    "DAL": "Industrials", "LUV": "Industrials", "UAL": "Industrials",
    "LHX": "Industrials", "TDG": "Industrials", "TXT": "Industrials",
    "HII": "Industrials", "HWM": "Industrials", "AXON": "Industrials",
    "BLDR": "Industrials", "JCI": "Industrials", "LII": "Industrials",
    "MAS": "Industrials", "TT": "Industrials", "EFX": "Industrials",
    "VRSK": "Industrials", "HUBB": "Industrials", "VRT": "Industrials",
    "EME": "Industrials", "FIX": "Industrials", "J": "Industrials",
    "PWR": "Industrials", "POOL": "Industrials", "CHRW": "Industrials",
    "EXPD": "Industrials", "JBHT": "Industrials", "ODFL": "Industrials",
    "VLTO": "Industrials", "WAB": "Industrials", "URI": "Industrials",
    "ALLE": "Industrials", "CPRT": "Industrials", "CTAS": "Industrials",
    "AME": "Industrials", "AOS": "Industrials", "CMI": "Industrials",
    "GEV": "Industrials", "GNRC": "Industrials", "IEX": "Industrials",
    "IR": "Industrials", "NDSN": "Industrials", "PNR": "Industrials",
    "SNA": "Industrials", "SWK": "Industrials", "RSG": "Industrials",
    "WM": "Industrials",
    # Information Technology
    "AAPL": "Information Technology", "MSFT": "Information Technology",
    "NVDA": "Information Technology", "AVGO": "Information Technology",
    "ADBE": "Information Technology", "CRM": "Information Technology",
    "AMD": "Information Technology", "INTC": "Information Technology",
    "QCOM": "Information Technology", "TXN": "Information Technology",
    "ORCL": "Information Technology", "NOW": "Information Technology",
    "IBM": "Information Technology", "INTU": "Information Technology",
    "AMAT": "Information Technology", "ADI": "Information Technology",
    "LRCX": "Information Technology", "KLAC": "Information Technology",
    "MU": "Information Technology", "SNPS": "Information Technology",
    "CDNS": "Information Technology", "MCHP": "Information Technology",
    "NXPI": "Information Technology", "ON": "Information Technology",
    "MPWR": "Information Technology", "SWKS": "Information Technology",
    "FTNT": "Information Technology", "PANW": "Information Technology",
    "CRWD": "Information Technology", "DDOG": "Information Technology",
    "ZS": "Information Technology", "NET": "Information Technology",
    "PLTR": "Information Technology", "SNOW": "Information Technology",
    "APH": "Information Technology", "GLW": "Information Technology",
    "JBL": "Information Technology", "TEL": "Information Technology",
    "ACN": "Information Technology", "BR": "Information Technology",
    "CDW": "Information Technology", "CTSH": "Information Technology",
    "EPAM": "Information Technology", "FIS": "Information Technology",
    "FISV": "Information Technology", "IT": "Information Technology",
    "JKHY": "Information Technology", "LDOS": "Information Technology",
    "ADP": "Information Technology", "ADSK": "Information Technology",
    "FICO": "Information Technology", "PAYX": "Information Technology",
    "PTC": "Information Technology", "ROP": "Information Technology",
    "TYL": "Information Technology", "UBER": "Information Technology",
    "WDAY": "Information Technology", "AKAM": "Information Technology",
    "CPAY": "Information Technology", "FFIV": "Information Technology",
    "GDDY": "Information Technology", "GEN": "Information Technology",
    "GPN": "Information Technology", "NTAP": "Information Technology",
    "VRSN": "Information Technology", "XYZ": "Information Technology",
    "SMCI": "Information Technology", "DELL": "Information Technology",
    "HPQ": "Information Technology", "HPE": "Information Technology",
    "ANET": "Information Technology", "CSCO": "Information Technology",
    "MSI": "Information Technology", "ZBRA": "Information Technology",
    "COHR": "Information Technology", "FTV": "Information Technology",
    "GRMN": "Information Technology", "KEYS": "Information Technology",
    "TDY": "Information Technology", "TRMB": "Information Technology",
    "TER": "Information Technology", "Q": "Information Technology",
    "APP": "Information Technology",
    # Materials
    "LIN": "Materials", "APD": "Materials", "SHW": "Materials",
    "ECL": "Materials", "DD": "Materials", "NEM": "Materials",
    "FCX": "Materials", "NUE": "Materials", "STLD": "Materials",
    "DOW": "Materials", "LYB": "Materials", "PPG": "Materials",
    "IFF": "Materials", "ALB": "Materials", "MLM": "Materials",
    "VMC": "Materials", "CRH": "Materials", "CF": "Materials",
    "CTVA": "Materials", "MOS": "Materials", "AVY": "Materials",
    "BALL": "Materials", "IP": "Materials", "PKG": "Materials",
    "AMCR": "Materials", "SW": "Materials",
    # Real Estate
    "PLD": "Real Estate", "AMT": "Real Estate", "CCI": "Real Estate",
    "EQIX": "Real Estate", "PSA": "Real Estate", "SPG": "Real Estate",
    "O": "Real Estate", "WELL": "Real Estate", "DLR": "Real Estate",
    "VICI": "Real Estate", "AVB": "Real Estate", "EQR": "Real Estate",
    "ARE": "Real Estate", "BXP": "Real Estate", "VTR": "Real Estate",
    "MAA": "Real Estate", "UDR": "Real Estate", "ESS": "Real Estate",
    "CPT": "Real Estate", "PEAK": "Real Estate", "HST": "Real Estate",
    "KIM": "Real Estate", "REG": "Real Estate", "FRT": "Real Estate",
    "EXR": "Real Estate", "SBAC": "Real Estate", "IRM": "Real Estate",
    "WY": "Real Estate", "CBRE": "Real Estate", "CSGP": "Real Estate",
    "INVH": "Real Estate", "DOC": "Real Estate",
    # Utilities
    "NEE": "Utilities", "SO": "Utilities", "DUK": "Utilities",
    "D": "Utilities", "SRE": "Utilities", "AEP": "Utilities",
    "EXC": "Utilities", "XEL": "Utilities", "ED": "Utilities",
    "WEC": "Utilities", "ES": "Utilities", "ETR": "Utilities",
    "FE": "Utilities", "AWK": "Utilities", "DTE": "Utilities",
    "CMS": "Utilities", "CNP": "Utilities", "PNW": "Utilities",
    "PPL": "Utilities", "AEE": "Utilities", "LNT": "Utilities",
    "NI": "Utilities", "ATO": "Utilities", "OGE": "Utilities",
    "EIX": "Utilities", "PCG": "Utilities", "PEG": "Utilities",
    "CEG": "Utilities", "NRG": "Utilities", "VST": "Utilities",
    "AES": "Utilities", "FSLR": "Utilities",
}


class MarketCloudFetcher:
    """大盘云图数据抓取器。"""

    def __init__(self, config: dict):
        self.config = config
        fetch_cfg = config.get("fetch", {})
        self.timeout = fetch_cfg.get("timeout", 30)
        self.max_retries = fetch_cfg.get("max_retries", 3)
        self.retry_delay = fetch_cfg.get("retry_delay", 10)
        self.user_agent = fetch_cfg.get("user_agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36")

    def _fetch_with_retry(self, url: str) -> requests.Response | None:
        """带重试的 HTTP GET 请求。"""
        headers = {"User-Agent": self.user_agent}
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.get(url, headers=headers, timeout=self.timeout)
                resp.raise_for_status()
                return resp
            except Exception as e:
                logger.warning(f"请求失败 (第{attempt}次): {url} - {e}")
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay)
        return None

    # ── A 股云图 ──────────────────────────────────────────

    def fetch_a_stock(self, trade_date: str = "") -> dict:
        """抓取 A 股云图数据。

        Args:
            trade_date: 指定日期 (YYYY-MM-DD)，空字符串表示实时数据

        Returns:
            标准化的云图数据 dict
        """
        sources = self.config.get("sources", {}).get("a_stock", {})
        structure_url = sources.get("structure_url",
            "https://citic.s3.cn-north-1.jdcloud-oss.com/recall/1304215665819131955/mapData.js?v=7")

        if trade_date:
            history_url = sources.get("history_url",
                "https://data.dapanyuntu.com/dpyt/getHistoryRateByDate?tradeDate=")
            data_url = history_url + trade_date
        else:
            data_url = sources.get("data_url",
                "https://data.dapanyuntu.com/dpyt/getMapParamDataV2?param=mkt_idx.cur_chng_pct")

        now = datetime.now()
        snapshot_time = now.strftime("%Y-%m-%d %H:%M:%S")
        snapshot_date = trade_date or now.strftime("%Y-%m-%d")

        result: dict[str, Any] = {
            "market": "A",
            "snapshot_time": snapshot_time,
            "snapshot_date": snapshot_date,
            "source": sources.get("url", "https://dapanyuntu.com/"),
            "sectors": [],
            "stocks": [],
        }

        # 1. 获取静态结构数据
        resp_struct = self._fetch_with_retry(structure_url)
        if resp_struct is None:
            logger.error("A股结构数据获取失败")
            return result

        structure = self._parse_a_stock_structure(resp_struct.text)

        # 2. 获取涨跌幅数据
        resp_data = self._fetch_with_retry(data_url)
        if resp_data is None:
            logger.error("A股涨跌数据获取失败")
            return result

        price_data = self._parse_a_stock_price_data(resp_data.text)

        # 3. 合并数据
        result["sectors"], result["stocks"] = self._merge_a_stock_data(
            structure, price_data
        )

        return result

    def _parse_a_stock_structure(self, js_text: str) -> dict:
        """解析 mapData.js 中的静态结构数据。

        Returns:
            {sector_name: {sub_sector: [{name, code, market_cap}, ...], ...}, ...}
        """
        sectors: dict[str, dict] = {}
        try:
            # 提取 map_global 变量
            match = re.match(r'map_global\s*=\s*(\{.*\})', js_text.strip().split('\n')[0])
            if not match:
                logger.error("无法解析 mapData.js 格式")
                return sectors

            data = json.loads(match.group(1))

            for sector in data.get("children", []):
                sector_name = sector["name"]
                sectors[sector_name] = {"stocks": [], "market_cap": sector.get("scale", 0)}
                for sub_sector in sector.get("children", []):
                    for stock in sub_sector.get("children", []):
                        stock_code = stock.get("id", "")
                        # 去掉 .SH / .SZ 后缀
                        if "." in stock_code:
                            stock_code = stock_code.split(".")[0]
                        sectors[sector_name]["stocks"].append({
                            "name": stock["name"],
                            "code": stock_code,
                            "market_cap": stock.get("scale", 0),
                        })
        except Exception as e:
            logger.error(f"解析A股结构数据失败: {e}")

        return sectors

    def _parse_a_stock_price_data(self, text: str) -> dict[str, tuple[float, float]]:
        """解析涨跌幅 API 返回数据。

        Returns:
            {stock_name: (change_pct, price), ...}
        """
        result: dict[str, tuple[float, float]] = {}
        try:
            data = json.loads(text)
            if data.get("errcode") != 0:
                logger.error(f"API返回错误: {data.get('errmsg')}")
                return result

            for name, value in data.get("data", {}).items():
                if value == "-|-":
                    continue
                parts = value.split("|")
                if len(parts) >= 2:
                    try:
                        pct = float(parts[0])
                        price = float(parts[1])
                        result[name.strip()] = (pct, price)
                    except (ValueError, IndexError):
                        continue
        except Exception as e:
            logger.error(f"解析涨跌数据失败: {e}")

        return result

    def _merge_a_stock_data(self, structure: dict,
                             price_data: dict[str, tuple[float, float]]) -> tuple[list[dict], list[dict]]:
        """合并结构数据和涨跌数据，生成板块和个股列表。"""
        sectors_out: list[dict] = []
        stocks_out: list[dict] = []

        for sector_name, sector_info in structure.items():
            sector_stocks = sector_info["stocks"]
            sector_up = 0
            sector_down = 0
            sector_total_pct = 0.0
            sector_matched = 0

            for stock in sector_stocks:
                name = stock["name"]
                code = stock["code"]
                market_cap = stock["market_cap"]

                # 尝试匹配涨跌数据（按名称匹配）
                matched_name = None
                for data_name in price_data:
                    # 精确匹配或包含匹配
                    clean_name = name.replace(" ", "")
                    clean_data_name = data_name.replace(" ", "")
                    if clean_name == clean_data_name or clean_name in clean_data_name:
                        matched_name = data_name
                        break

                if matched_name:
                    pct, price = price_data[matched_name]
                    sector_total_pct += pct
                    sector_matched += 1
                    if pct > 0:
                        sector_up += 1
                    elif pct < 0:
                        sector_down += 1

                    stocks_out.append({
                        "code": code,
                        "name": name,
                        "change_pct": round(pct, 2),
                        "price": price,
                        "market_cap": market_cap,
                        "sector": sector_name,
                    })
                else:
                    stocks_out.append({
                        "code": code,
                        "name": name,
                        "change_pct": 0.0,
                        "price": 0.0,
                        "market_cap": market_cap,
                        "sector": sector_name,
                    })

            avg_pct = round(sector_total_pct / sector_matched, 2) if sector_matched > 0 else 0.0
            leading = ""
            sector_stock_list = [s for s in stocks_out if s["sector"] == sector_name]
            if sector_stock_list:
                top = max(sector_stock_list, key=lambda x: x["change_pct"])
                leading = f"{top['name']}({top['change_pct']:+.2f}%)"

            sectors_out.append({
                "name": sector_name,
                "change_pct": avg_pct,
                "market_cap": sector_info["market_cap"],
                "stock_count": len(sector_stocks),
                "up_count": sector_up,
                "down_count": sector_down,
                "leading_stock": leading,
            })

        return sectors_out, stocks_out

    # ── 美股云图 ──────────────────────────────────────────

    def fetch_us_stock(self) -> dict:
        """抓取美股云图数据。

        Returns:
            标准化的云图数据 dict
        """
        sources = self.config.get("sources", {}).get("us_stock", {})
        url = sources.get("url", "https://finviz.com/map.ashx")

        now = datetime.now()
        snapshot_time = now.strftime("%Y-%m-%d %H:%M:%S")
        snapshot_date = now.strftime("%Y-%m-%d")

        result: dict[str, Any] = {
            "market": "US",
            "snapshot_time": snapshot_time,
            "snapshot_date": snapshot_date,
            "source": url,
            "sectors": [],
            "stocks": [],
        }

        resp = self._fetch_with_retry(url)
        if resp is None:
            logger.error("美股云图数据获取失败")
            return result

        try:
            stocks, sectors = self._parse_finviz_data(resp.text)
            result["stocks"] = stocks
            result["sectors"] = sectors
        except Exception as e:
            logger.error(f"解析美股数据失败: {e}")

        return result

    def _parse_finviz_data(self, html: str) -> tuple[list[dict], list[dict]]:
        """解析 finviz.com/map.ashx 页面中的嵌入数据。

        Returns:
            (stocks_list, sectors_list)
        """
        # 提取 initialPerf 中的 nodes 数据
        match = re.search(r'\"nodes\":\{([^}]+)\}', html)
        if not match:
            logger.error("无法从 finviz 页面提取 nodes 数据")
            return [], []

        nodes_str = match.group(1)
        stock_data: dict[str, float] = {}
        for item in re.finditer(r'"([A-Z][A-Z0-9.-]*)"\s*:\s*(-?[\d.]+)', nodes_str):
            ticker = item.group(1)
            pct = float(item.group(2))
            stock_data[ticker] = pct

        # 按板块分组
        sector_groups: dict[str, list[dict]] = {}
        for ticker, pct in stock_data.items():
            sector_en = _US_SECTOR_MAP.get(ticker, "Other")
            sector_cn = _US_SECTOR_CN.get(sector_en, "")
            sector = f"{sector_en}({sector_cn})" if sector_cn else sector_en
            stock_info = {
                "code": ticker,
                "name": ticker,
                "change_pct": round(pct, 2),
                "price": 0.0,
                "market_cap": 0.0,
                "sector": sector,
            }
            if sector not in sector_groups:
                sector_groups[sector] = []
            sector_groups[sector].append(stock_info)

        # 生成板块汇总
        stocks_out: list[dict] = []
        sectors_out: list[dict] = []

        for sector_name, sector_stocks in sector_groups.items():
            up = sum(1 for s in sector_stocks if s["change_pct"] > 0)
            down = sum(1 for s in sector_stocks if s["change_pct"] < 0)
            avg_pct = sum(s["change_pct"] for s in sector_stocks) / len(sector_stocks)
            top = max(sector_stocks, key=lambda x: x["change_pct"])
            leading = f"{top['code']}({top['change_pct']:+.2f}%)"

            sectors_out.append({
                "name": sector_name,
                "change_pct": round(avg_pct, 2),
                "market_cap": 0.0,
                "stock_count": len(sector_stocks),
                "up_count": up,
                "down_count": down,
                "leading_stock": leading,
            })
            stocks_out.extend(sector_stocks)

        return stocks_out, sectors_out
