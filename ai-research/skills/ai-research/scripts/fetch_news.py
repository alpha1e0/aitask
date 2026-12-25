#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "aiohttp>=3.9.0",
#   "feedparser>=6.0.10",
#   "pyyaml>=6.0.1",
#   "beautifulsoup4>=4.12.0",
# ]
# ///


import asyncio
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import mktime
from typing import Callable

import aiohttp
import feedparser
import yaml
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "sources.yaml"
HISTORY_PATH = BASE_DIR / "history.json"
OUTPUT_DIR = BASE_DIR / "raw_data"


def load_yaml_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_history() -> set:
    if not HISTORY_PATH.exists():
        return set()
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            return set(json.load(f).get("seen_hashes", []))
    except Exception:
        return set()


def save_history(seen_hashes: set):
    recent_hashes = list(seen_hashes)[-2500:]
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "seen_hashes": recent_hashes,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )


def clean_html(raw_html: str, max_len: int = 450) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(separator=" ", strip=True))
    return text[:max_len] + ("..." if len(text) > max_len else "")


def get_item_hash(title: str, link: str) -> str:
    raw = f"{title.strip()}|{link.strip()}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()


def parse_entry_time(entry) -> datetime | None:
    time_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if not time_struct:
        return None
    return datetime.fromtimestamp(mktime(time_struct), tz=timezone.utc)


# ==========================================
# 自定义解析器注册中心 (按需扩展)
# ==========================================
CUSTOM_PARSERS: dict[str, Callable] = {}


def register_parser(name: str):
    def decorator(func: Callable):
        CUSTOM_PARSERS[name] = func
        return func
    return decorator


@register_parser("hf_daily_papers")
def parse_hf_daily_papers(raw_text: str, source: dict, cutoff_time: datetime, max_items: int) -> list[dict]:
    """解析 Hugging Face Daily Papers 官方 JSON 接口"""
    data = json.loads(raw_text)
    # 按社区点赞数降序排列，过滤掉低热度论文
    data.sort(key=lambda x: x.get("paper", {}).get("upvotes", 0), reverse=True)
    results = []

    for item in data[:max_items]:
        paper = item.get("paper", {})
        paper_id = paper.get("id", "")
        title = paper.get("title", "").strip().replace("\n", " ")
        upvotes = paper.get("upvotes", 0)
        summary = paper.get("summary", "").strip().replace("\n", " ")

        if not paper_id or not title:
            continue

        results.append({
            "source": source["name"],
            "category": source["category"],
            "weight": source["weight"],
            "title": f"[👍{upvotes}] {title}",
            # API 返回的 paper.id 是裸 arXiv ID（如 "2612.40532"），需补全 /papers/ 路径
            "link": f"https://huggingface.co/papers/{paper_id}",
            "published_utc": paper.get("publishedAt", "")[:16].replace("T", " "),
            "summary": summary[:450] + ("..." if len(summary) > 450 else ""),
        })
    return results


@register_parser("github_trending")
def parse_github_trending(raw_text: str, source: dict, cutoff_time: datetime, max_items: int) -> list[dict]:
    """解析 GitHub Trending 每日热门仓库"""
    soup = BeautifulSoup(raw_text, "html.parser")
    articles = soup.select("article.Box-row")
    results = []

    for art in articles[:max_items]:
        h2_a = art.select_one("h2 a")
        if not h2_a:
            continue
        repo_path = h2_a.get("href", "").strip()
        repo_name = repo_path.lstrip("/")
        link = f"https://github.com{repo_path}"

        desc_p = art.select_one("p")
        desc = desc_p.get_text(strip=True) if desc_p else "暂无简介"

        # 提取今日新增 Star 数
        stars_span = art.select_one("span.d-inline-block.float-sm-right")
        today_stars = stars_span.get_text(strip=True) if stars_span else ""

        results.append({
            "source": source["name"],
            "category": source["category"],
            "weight": source["weight"],
            "title": f"{repo_name} ({today_stars})" if today_stars else repo_name,
            "link": link,
            "published_utc": "Daily Trending",
            "summary": desc[:400],
        })
    return results


@register_parser("anthropic_news")
def parse_anthropic_news(raw_text: str, source: dict, cutoff_time: datetime, max_items: int) -> list[dict]:
    """解析 Anthropic 官方新闻列表页 (配合历史去重实现增量更新)"""
    soup = BeautifulSoup(raw_text, "html.parser")
    results = []
    seen_urls = set()

    for a_tag in soup.select("a[href^='/news/']"):
        href = a_tag.get("href", "").strip()
        if href in ("/news", "/news/") or href in seen_urls:
            continue

        title_el = a_tag.find(["h2", "h3", "h4"]) or a_tag
        title = re.sub(r"\s+", " ", title_el.get_text(strip=True))
        if len(title) < 8:
            continue

        seen_urls.add(href)
        full_url = f"https://anthropic.com{href}"
        summary_text = re.sub(r"\s+", " ", a_tag.get_text(separator=" ", strip=True))

        results.append({
            "source": source["name"],
            "category": source["category"],
            "weight": source["weight"],
            "title": title,
            "link": full_url,
            "published_utc": "Recent",
            "summary": summary_text[:400],
        })
        if len(results) >= max_items:
            break
    return results


def parse_rss_content(raw_text: str, source: dict, cutoff_time: datetime, max_items: int) -> list[dict]:
    """标准 RSS / Atom 解析器"""
    feed = feedparser.parse(raw_text)
    results = []

    for entry in feed.entries:
        if len(results) >= max_items:
            break

        pub_time = parse_entry_time(entry)
        if pub_time and pub_time < cutoff_time:
            continue

        title = entry.get("title", "").strip()
        link = entry.get("link", "").strip()
        if not title or not link:
            continue

        summary_raw = entry.get("summary", "") or entry.get("description", "")
        results.append({
            "source": source["name"],
            "category": source["category"],
            "weight": source["weight"],
            "title": title,
            "link": link,
            "published_utc": pub_time.strftime("%Y-%m-%d %H:%M") if pub_time else "Recent",
            "summary": clean_html(summary_raw),
        })
    return results


# ==========================================
# 并发调度与主流程
# ==========================================
async def fetch_single_source(
    session: aiohttp.ClientSession,
    source: dict,
    cutoff_time: datetime,
    max_items: int,
    proxy: str | None,
) -> list[dict]:
    name = source["name"]
    url = source["url"]
    src_type = source.get("type", "rss")
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    }

    try:
        async with session.get(url, headers=headers, proxy=proxy or None) as resp:
            if resp.status != 200:
                print(f"[WARN] {name} HTTP 状态异常: {resp.status}")
                return []
            raw_text = await resp.text()
    except Exception as e:
        print(f"[ERR] 抓取 {name} 失败: {e}")
        return []

    try:
        if src_type == "rss":
            results = parse_rss_content(raw_text, source, cutoff_time, max_items)
        else:
            parser_name = source.get("parser", "")
            parser_func = CUSTOM_PARSERS.get(parser_name)
            if not parser_func:
                print(f"[ERR] {name} 未找到对应的自定义解析器: {parser_name}")
                return []
            results = parser_func(raw_text, source, cutoff_time, max_items)
    except Exception as e:
        print(f"[ERR] 解析 {name} 失败: {e}")
        return []

    print(f"[OK] [{src_type.upper()}] {name}: 获取 {len(results)} 条")
    return results


async def main():
    config = load_yaml_config()
    settings = config.get("settings", {})
    sources = config.get("sources", [])

    hours_lookback = settings.get("hours_lookback", 24)
    max_items = settings.get("max_items_per_source", 8)
    timeout_sec = settings.get("timeout_seconds", 15)
    proxy = settings.get("proxy") or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")

    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours_lookback)
    seen_hashes = load_history()

    timeout = aiohttp.ClientTimeout(total=timeout_sec)
    connector = aiohttp.TCPConnector(limit=12, ssl=False)

    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        tasks = [
            fetch_single_source(session, src, cutoff_time, max_items, proxy)
            for src in sources
        ]
        nested_results = await asyncio.gather(*tasks)

    fresh_items = []
    for items in nested_results:
        for item in items:
            item_hash = get_item_hash(item["title"], item["link"])
            if item_hash not in seen_hashes:
                seen_hashes.add(item_hash)
                fresh_items.append(item)

    fresh_items.sort(key=lambda x: x["weight"], reverse=True)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    today_str = datetime.now().strftime("%Y-%m-%d")
    output_file = OUTPUT_DIR / f"{today_str}_raw.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(
            {
                "date": today_str,
                "total_count": len(fresh_items),
                "items": fresh_items,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    # 保存去重历史，供下次运行做增量过滤
    save_history(seen_hashes)
    print(f"\n抓取完成！去重后共 {len(fresh_items)} 条有效数据，已保存至: {output_file}")


if __name__ == "__main__":
    asyncio.run(main())