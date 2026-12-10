# -*- coding: utf-8 -*-
"""构建期抓一份「ETF 分钟成交额」快照 → data/ef_seed.json（build_site 再拷进 docs/）。

为什么要在构建期抓：

这块原本完全靠浏览器直连 web.ifzq.gtimg.cn。在部分网络（代理、VPN、企业网关）
里这条跨域请求会超时或被打断，页面就只剩一行说明 —— 用户看到的现象是「这块没有图」，
而他根本不知道是网络问题（2026-12-10 连问两次）。

构建期抓一次、落成**同源** JSON，首屏先按快照画，再让浏览器补最新：
即使补不上，图和数据也在，只是顶部标注「构建时 X 的快照」。同源请求走的是
Pages 的 CDN，跟页面本身同一条通路，不会比 HTML 更不可靠。

只存接口原始字符串（"HHMM 价 累计量 累计额(元)"），解析仍由前端同一段 efParse 做。
理由：Python 再实现一遍「取第 4 列」看着简单，但一旦哪天列序或口径变了，
两边会悄悄算出不同的数字 —— 那种错最难发现，不如让两边共用一份原始数据。

纯标准库（workflow 里没有 pip install）。
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# 与 src/site_template.py 的 ETF_FLOW 保持同一份代码表（selfcheck 会比对，改漏了会报错）
ETF = (
    "sh510050",
    "sh510300",
    "sh510500",
    "sh588000",
    "sz159915",
    "sh512100",
    "sh563800",
)

API = "https://web.ifzq.gtimg.cn/appstock/app/day/query?code={code}&_={ts}"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

MAX_POINTS = 267          # 121 个上午分钟 + 146 个下午分钟
MIN_OK = 3                # 少于 3 只就别出快照了（图会很空，反而误导）


def _one(code: str, timeout: float) -> dict | None:
    url = API.format(code=code, ts=int(time.time() * 1000))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://finance.qq.com/",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001
        return None
    node = ((j or {}).get("data") or {}).get(code) or {}
    days = node.get("data") or []
    if len(days) < 2:
        return None
    cur, prev = days[0], days[1]
    if not cur.get("data") or not prev.get("data"):
        return None
    return {
        "curDate": cur.get("date"),
        "prevDate": prev.get("date"),
        "cur": (cur.get("data") or [])[:MAX_POINTS],
        "prev": (prev.get("data") or [])[:MAX_POINTS],
    }


def fetch(timeout: float = 10.0) -> dict | None:
    """并发抓 7 只；成功不足 MIN_OK 只就返回 None。"""
    with ThreadPoolExecutor(max_workers=len(ETF)) as pool:
        got = dict(zip(ETF, pool.map(lambda c: _one(c, timeout), ETF)))
    ok = {k: v for k, v in got.items() if v}
    if len(ok) < MIN_OK:
        return None
    return {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "trade_date": next(iter(ok.values()))["curDate"],
        "ok": len(ok),
        "rows": ok,
    }


def refresh(root: str) -> dict | None:
    """刷新种子并写两份：data/ef_seed.json（进仓库）+ docs/ef_seed.json（给前端同源取）。

    抓失败时**沿用**上一份（存在就用），不删、不报错：宁可显示一份有明确时间戳的
    旧快照，也不要让这块回到空白。
    """
    data_path = os.path.join(root, "data", "ef_seed.json")
    docs_path = os.path.join(root, "docs", "ef_seed.json")

    seed = fetch()
    if seed:
        os.makedirs(os.path.dirname(data_path), exist_ok=True)
        with open(data_path, "w", encoding="utf-8") as f:
            json.dump(seed, f, ensure_ascii=False, separators=(",", ":"))
        print(f"ETF 快照已抓取：{seed['ok']}/7 只，数据日 {seed['trade_date']}，"
              f"{os.path.getsize(data_path)/1024:.0f} KB")
    else:
        print("ETF 快照抓取失败，沿用上一份（若有）")
        if not os.path.exists(data_path):
            return None
        with open(data_path, encoding="utf-8") as f:
            seed = json.load(f)

    os.makedirs(os.path.dirname(docs_path), exist_ok=True)
    with open(docs_path, "w", encoding="utf-8") as f:
        json.dump(seed, f, ensure_ascii=False, separators=(",", ":"))
    return seed
