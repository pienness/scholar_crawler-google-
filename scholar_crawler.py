#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Google Scholar Crawler
Author: pienness
GitHub: https://github.com/pienness

A tool for scraping academic paper information from Google Scholar.
"""

import argparse
import csv
import difflib
import random
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import requests
from bs4 import BeautifulSoup


DOI_RE = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.IGNORECASE)
GOOGLE_SCHOLAR_URL = "https://scholar.google.com/scholar"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"


@dataclass
class ScholarResult:
    title: str
    url: Optional[str]
    authors_raw: Optional[str]
    journal_raw: Optional[str]
    year_raw: Optional[str]
    doi_guess: Optional[str]
    citations: int


@dataclass
class PaperRecord:
    title: str
    doi: str
    published_date: str
    journal: str
    authors: str


def _sleep_jitter(base_seconds: float) -> None:
    time.sleep(base_seconds + random.uniform(0.1, 0.7))


def _build_user_agent(mailto: Optional[str]) -> str:
    if mailto:
        return f"ScholarCrawler/1.0 (mailto:{mailto})"
    return "ScholarCrawler/1.0"


def _proxies_from_string(proxy: Optional[str]) -> Optional[Dict[str, str]]:
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def _is_scholar_blocked(html_text: str) -> bool:
    t = html_text.lower()
    return (
        "our systems have detected unusual traffic" in t
        or "unusual traffic" in t
        or "/sorry/" in t
        or "detected unusual" in t
    )


def _http_get(
    session: requests.Session,
    url: str,
    *,
    params: Optional[Dict[str, str]] = None,
    timeout: int = 30,
    proxies: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
    max_retries: int = 5,
) -> requests.Response:
    last_exc: Optional[BaseException] = None
    for attempt in range(max_retries):
        try:
            resp = session.get(
                url,
                params=params,
                timeout=timeout,
                proxies=proxies,
                headers=headers,
            )
            if resp.status_code in (429, 503):
                _sleep_jitter(2.0 * (attempt + 1))
                continue
            if 500 <= resp.status_code < 600:
                _sleep_jitter(1.5 * (attempt + 1))
                continue
            return resp
        except Exception as exc:
            last_exc = exc
            _sleep_jitter(1.5 * (attempt + 1))

    if last_exc:
        raise last_exc
    raise RuntimeError("HTTP request failed")


def _clean_title(title: str) -> str:
    t = title.strip()
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    return t.strip()


def _extract_doi(*texts: Optional[str]) -> Optional[str]:
    for text in texts:
        if not text:
            continue
        m = DOI_RE.search(text)
        if m:
            return m.group(1)
    return None


def _extract_citations_from_item(item: BeautifulSoup) -> int:
    txt = item.get_text(" ", strip=True)
    
    patterns = [
        r"Cited\s+by\s*(\d+)",
        r"被引用次数\s*[:：]?\s*(\d+)",
        r"引用次数\s*[:：]?\s*(\d+)",
        r"被引\s*[:：]?\s*(\d+)",
    ]
    
    for pattern in patterns:
        m = re.search(pattern, txt, re.IGNORECASE)
        if m:
            return int(m.group(1))
    
    return 0


def _parse_gs_a(meta: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    parts = [p.strip() for p in meta.split(" - ") if p.strip()]
    if not parts:
        return None, None, None

    authors = parts[0] if len(parts) >= 1 else None

    journal = None
    year = None
    if len(parts) >= 2:
        j = parts[1]
        m = re.search(r"(19\d{2}|20\d{2})", j)
        if m:
            year = m.group(1)
            journal = j[: m.start()].strip().rstrip(",")
        else:
            journal = j

    return authors, journal, year


def search_google_scholar(
    query: str,
    *,
    year_from: Optional[int],
    year_to: Optional[int],
    min_citations: int,
    start_page: int,
    max_pages: int,
    delay_seconds: float,
    proxy: Optional[str],
    mailto: Optional[str],
    lang: str,
    output_path: Optional[str] = None,
) -> List[ScholarResult]:
    session = requests.Session()
    proxies = _proxies_from_string(proxy)

    headers = {
        "User-Agent": _build_user_agent(mailto),
        "Accept-Language": lang,
    }

    results: List[ScholarResult] = []
    is_first_page = True

    end_page = start_page - 1 + max_pages
    for page in range(start_page - 1, end_page):
        start = page * 10
        params = {
            "hl": "zh-CN" if lang.lower().startswith("zh") else "en",
            "as_sdt": "0,5",
            "q": query,
            "start": str(start),
        }
        if year_from is not None:
            params["as_ylo"] = str(year_from)
        if year_to is not None:
            params["as_yhi"] = str(year_to)

        try:
            resp = _http_get(
                session,
                GOOGLE_SCHOLAR_URL,
                params=params,
                proxies=proxies,
                headers=headers,
            )
        except Exception as exc:
            print(f"[ERROR] 第 {page + 1} 页请求失败: {exc}，保存已抓取的 {len(results)} 条数据", file=sys.stderr)
            break

        if _is_scholar_blocked(resp.text):
            print(
                f"[ERROR] 第 {page + 1} 页触发反爬验证，保存已抓取的 {len(results)} 条数据",
                file=sys.stderr,
            )
            break

        soup = BeautifulSoup(resp.text, "html.parser")
        items = soup.select("div.gs_r.gs_or.gs_scl")
        if not items:
            print(f"[WARN] 第 {page + 1} 页没有找到任何结果条目，停止抓取", file=sys.stderr)
            break

        page_added = 0
        for item in items:
            h3 = item.select_one("h3.gs_rt")
            if not h3:
                continue

            citations = _extract_citations_from_item(item)
            if citations < min_citations:
                continue

            a = h3.find("a")
            title = _clean_title(h3.get_text(" ", strip=True))
            url = a.get("href") if a else None

            meta_el = item.select_one("div.gs_a")
            meta_text = meta_el.get_text(" ", strip=True) if meta_el else ""
            authors_raw, journal_raw, year_raw = _parse_gs_a(meta_text)

            snippet_el = item.select_one("div.gs_rs")
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""

            doi_guess = _extract_doi(url, meta_text, snippet)

            results.append(
                ScholarResult(
                    title=title,
                    url=url,
                    authors_raw=authors_raw,
                    journal_raw=journal_raw,
                    year_raw=year_raw,
                    doi_guess=doi_guess,
                    citations=citations,
                )
            )
            page_added += 1

            if len(results) % 30 == 0:
                print(
                    f"[进度] 已抓取 {len(results)} 条符合条件的记录（当前第 {page + 1} 页）",
                    file=sys.stderr,
                )

        if output_path and page_added > 0:
            page_results = results[-page_added:]
            page_records = [
                PaperRecord(
                    title=r.title,
                    doi="",
                    published_date=r.year_raw or "",
                    journal=r.journal_raw or "",
                    authors=r.authors_raw or "",
                )
                for r in page_results
            ]
            append_csv(page_records, output_path, write_header=is_first_page)
            is_first_page = False

        print(
            f"[INFO] 第 {page + 1}/{end_page} 页完成，本页符合条件 {page_added} 条，累计 {len(results)} 条",
            file=sys.stderr,
        )
        _sleep_jitter(delay_seconds)

    return results


def _date_parts_to_str(date_parts: Sequence[int]) -> str:
    if not date_parts:
        return ""
    if len(date_parts) == 1:
        return f"{date_parts[0]:04d}"
    if len(date_parts) == 2:
        return f"{date_parts[0]:04d}-{date_parts[1]:02d}"
    return f"{date_parts[0]:04d}-{date_parts[1]:02d}-{date_parts[2]:02d}"


def _pick_best_crossref_item(title: str, items: List[dict]) -> Optional[dict]:
    if not items:
        return None

    def norm(s: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s.lower())).strip()

    target = norm(title)
    best = None
    best_score = -1.0
    for it in items:
        titles = it.get("title") or []
        if not titles:
            continue
        t = norm(str(titles[0]))
        score = difflib.SequenceMatcher(None, target, t).ratio()
        if score > best_score:
            best_score = score
            best = it

    if best_score < 0.6:
        return None
    return best


def crossref_lookup(
    title: str,
    *,
    author_hint: Optional[str],
    session: requests.Session,
    proxies: Optional[Dict[str, str]],
    mailto: Optional[str],
) -> Optional[dict]:
    headers = {"User-Agent": _build_user_agent(mailto)}
    params: Dict[str, str] = {
        "query.bibliographic": title,
        "rows": "5",
    }
    if author_hint:
        params["query.author"] = author_hint

    resp = _http_get(
        session,
        CROSSREF_WORKS_URL,
        params=params,
        proxies=proxies,
        headers=headers,
        timeout=30,
        max_retries=4,
    )
    if resp.status_code != 200:
        return None

    data = resp.json()
    items = ((data.get("message") or {}).get("items")) or []
    return _pick_best_crossref_item(title, items)


def crossref_get_by_doi(
    doi: str,
    *,
    session: requests.Session,
    proxies: Optional[Dict[str, str]],
    mailto: Optional[str],
) -> Optional[dict]:
    headers = {"User-Agent": _build_user_agent(mailto)}
    url = f"{CROSSREF_WORKS_URL}/{urllib.parse.quote(doi)}"
    resp = _http_get(
        session,
        url,
        proxies=proxies,
        headers=headers,
        timeout=30,
        max_retries=4,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    return data.get("message")


def _crossref_message_to_record(msg: dict) -> PaperRecord:
    titles = msg.get("title") or []
    title = str(titles[0]) if titles else ""

    doi = str(msg.get("DOI") or "")

    container = msg.get("container-title") or []
    journal = str(container[0]) if container else ""

    date = ""
    for k in ("published-online", "published-print", "issued", "created"):
        v = msg.get(k) or {}
        dp = v.get("date-parts") or []
        if dp and isinstance(dp, list) and dp[0]:
            date = _date_parts_to_str([int(x) for x in dp[0]])
            break

    authors_list = msg.get("author") or []
    authors = []
    for a in authors_list:
        given = (a.get("given") or "").strip()
        family = (a.get("family") or "").strip()
        full = (given + " " + family).strip()
        if full:
            authors.append(full)
    authors_str = ", ".join(authors)

    return PaperRecord(
        title=title,
        doi=doi,
        published_date=date,
        journal=journal,
        authors=authors_str,
    )


def enrich_with_crossref(
    scholar_results: List[ScholarResult],
    *,
    delay_seconds: float,
    proxy: Optional[str],
    mailto: Optional[str],
) -> List[PaperRecord]:
    session = requests.Session()
    proxies = _proxies_from_string(proxy)

    records: List[PaperRecord] = []
    seen_keys = set()

    for idx, r in enumerate(scholar_results, start=1):
        author_hint = None
        if r.authors_raw:
            author_hint = r.authors_raw.split(",")[0].strip()

        msg = None
        if r.doi_guess:
            msg = crossref_get_by_doi(
                r.doi_guess,
                session=session,
                proxies=proxies,
                mailto=mailto,
            )

        if not msg:
            best = crossref_lookup(
                r.title,
                author_hint=author_hint,
                session=session,
                proxies=proxies,
                mailto=mailto,
            )
            if best and best.get("DOI"):
                msg = crossref_get_by_doi(
                    str(best.get("DOI")),
                    session=session,
                    proxies=proxies,
                    mailto=mailto,
                )
            else:
                msg = best

        if msg:
            rec = _crossref_message_to_record(msg)
            title = rec.title or r.title
            doi = rec.doi or (r.doi_guess or "")
            published = rec.published_date or (r.year_raw or "")
            journal = rec.journal or (r.journal_raw or "")
            authors = rec.authors or (r.authors_raw or "")
            final = PaperRecord(
                title=title,
                doi=doi,
                published_date=published,
                journal=journal,
                authors=authors,
            )
        else:
            final = PaperRecord(
                title=r.title,
                doi=r.doi_guess or "",
                published_date=r.year_raw or "",
                journal=r.journal_raw or "",
                authors=r.authors_raw or "",
            )

        key = final.doi.strip().lower() if final.doi else final.title.strip().lower()
        if key and key in seen_keys:
            continue
        if key:
            seen_keys.add(key)

        records.append(final)

        if idx < len(scholar_results):
            _sleep_jitter(delay_seconds)

    return records


def write_csv(records: List[PaperRecord], output_path: str) -> None:
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["文章名称", "DOI号", "发表时间", "发表刊物", "作者"])
        for r in records:
            w.writerow([r.title, r.doi, r.published_date, r.journal, r.authors])


def append_csv(records: List[PaperRecord], output_path: str, write_header: bool = False) -> None:
    """追加写入 CSV 文件"""
    mode = "w" if write_header else "a"
    with open(output_path, mode, newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(["文章名称", "DOI号", "发表时间", "发表刊物", "作者"])
        for r in records:
            w.writerow([r.title, r.doi, r.published_date, r.journal, r.authors])


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Google Scholar (2025+ ) 论文信息抓取并导出 CSV")
    parser.add_argument(
        "--query",
        type=str,
        required=True,
        help='Search query for Google Scholar. Example: \'"machine learning" AND "deep learning"\' or \'("cancer" OR "tumor") AND "treatment"\'',
    )
    parser.add_argument("--year-from", type=int, default=None, help="可选：起始年份（不指定则不限制）")
    parser.add_argument("--year-to", type=int, default=None, help="可选：结束年份（例如 2025）")
    parser.add_argument(
        "--min-citations",
        type=int,
        default=1,
        help="仅保留被引用次数 >= N 的结果（默认 1；设为 0 表示不按被引过滤）",
    )
    parser.add_argument("--start-page", type=int, default=1, help="从第几页开始（默认 1）")
    parser.add_argument("--max-pages", type=int, default=20, help="最多抓取几页（从 start-page 算起）")
    parser.add_argument("--output", type=str, default="scholar_2025plus.csv")
    parser.add_argument("--proxy", type=str, default=None, help="例如 http://127.0.0.1:7890")
    parser.add_argument(
        "--with-doi",
        action="store_true",
        default=False,
        help="可选：启用 DOI 补全（会调用 Crossref，可能变慢且有少量误匹配风险）",
    )
    parser.add_argument(
        "--mailto",
        type=str,
        default=None,
        help="用于 Crossref 的 User-Agent (推荐填写邮箱)",
    )
    parser.add_argument("--lang", type=str, default="zh-CN")
    parser.add_argument("--delay", type=float, default=6.0, help="每次请求之间的基础延迟秒数")
    parser.add_argument(
        "--crossref-delay",
        type=float,
        default=0.6,
        help="Crossref 查询之间的基础延迟秒数",
    )

    args = parser.parse_args(argv)

    if not args.with_doi:
        scholar_results = search_google_scholar(
            args.query,
            year_from=args.year_from,
            year_to=args.year_to,
            min_citations=args.min_citations,
            start_page=args.start_page,
            max_pages=args.max_pages,
            delay_seconds=args.delay,
            proxy=args.proxy,
            mailto=args.mailto,
            lang=args.lang,
            output_path=args.output,
        )
        print(f"[OK] 已导出 {len(scholar_results)} 条记录到: {args.output}", file=sys.stderr)
        return 0
    else:
        scholar_results = search_google_scholar(
            args.query,
            year_from=args.year_from,
            year_to=args.year_to,
            min_citations=args.min_citations,
            start_page=args.start_page,
            max_pages=args.max_pages,
            delay_seconds=args.delay,
            proxy=args.proxy,
            mailto=args.mailto,
            lang=args.lang,
        )
        print(
            f"[INFO] Scholar 抓取到 {len(scholar_results)} 条结果，开始用 Crossref 补全...",
            file=sys.stderr,
        )

        try:
            records = enrich_with_crossref(
                scholar_results,
                delay_seconds=args.crossref_delay,
                proxy=args.proxy,
                mailto=args.mailto,
            )
        except Exception as exc:
            print(f"[ERROR] Crossref 补全失败: {exc}", file=sys.stderr)
            records = [
                PaperRecord(
                    title=r.title,
                    doi=r.doi_guess or "",
                    published_date=r.year_raw or "",
                    journal=r.journal_raw or "",
                    authors=r.authors_raw or "",
                )
                for r in scholar_results
            ]

    write_csv(records, args.output)
    print(f"[OK] 已导出 {len(records)} 条记录到: {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
