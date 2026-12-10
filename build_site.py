# -*- coding: utf-8 -*-
"""把 data/out/*.json 汇总成站点：site/index.html（数据内联，无需 fetch）+ site/data.json。

设计取舍：
- 数据**内联进 HTML**，不在前端 fetch。GitHub Pages 是纯静态托管，
  fetch 同源 JSON 在本地 file:// 打开时会被 CORS 拦掉，内联则在本地双击和线上都能跑。
- 历史曲线来自 data/out/ 下每天一个的快照文件，累积越多越有意义。
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "data", "out")
# GitHub Pages 只支持「根目录」或「/docs」，所以站点输到 docs/
SITE_DIR = os.path.join(HERE, "docs")

sys.path.insert(0, HERE)


def load_history():
    """读所有日快照，按日期升序。"""
    rows = []
    for p in sorted(glob.glob(os.path.join(OUT_DIR, "*.json"))):
        name = os.path.basename(p)
        if name in ("latest.json", "history.json"):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("assets"):
                rows.append(d)
        except Exception:  # noqa: BLE001
            continue
    rows.sort(key=lambda x: x.get("trade_date") or "")
    return rows


def build_series(history):
    """抽出每个标的的 (date, score, multiplier) 序列。

    只保留画曲线需要的字段——完整快照含全部指标明细，120 天内联进 HTML 会到 1.8MB，
    手机上打开会明显卡。latest 保留完整数据用于卡片渲染。
    """
    ids, names, series = [], {}, {}
    for snap in history:
        d = snap.get("trade_date")
        for a in snap["assets"]:
            aid = a["id"]
            if aid not in series:
                ids.append(aid)
                names[aid] = a["name"]
                series[aid] = []
            series[aid].append({"d": d, "s": a["score"], "m": a["multiplier"]})
    return ids, names, series


def slim_history(history):
    return [{"trade_date": s.get("trade_date"),
             "assets": [{"id": a.get("id"), "score": a.get("score"),
                         "multiplier": a.get("multiplier"),
                         "band_pos": a.get("band_pos")} for a in s.get("assets", [])]}
            for s in history]


def main():
    latest_path = os.path.join(OUT_DIR, "latest.json")
    if not os.path.exists(latest_path):
        raise SystemExit("没有 latest.json，先跑 run_daily.py")
    with open(latest_path, encoding="utf-8") as f:
        latest = json.load(f)

    from src import history as H
    rows = H.load()
    names = {a["id"]: a["name"] for a in latest["assets"]}
    ids, names, series = H.to_series_payload(rows, names)

    # 阈值提示：纯派生（读分数/倍数/长期锚 + 历史累积），不改分数、不参与算分
    from src import signals as SG
    from src import sched as SCH
    payload = {"latest": latest,
               "history": [{"trade_date": r["d"]} for r in rows],
               "series": {"ids": ids, "names": names, "data": series},
               "signals": {"items": SG.compute(latest, rows), "rules": SG.RULE_TEXT},
               # 跑批时刻表直接从 workflow 的 cron 解析出来，
               # 前端用它算「下次自动更新」，避免手写一份 JS 时刻表和 yml 脱节
               "schedule": SCH.from_workflow(HERE)}

    os.makedirs(SITE_DIR, exist_ok=True)
    with open(os.path.join(SITE_DIR, "data.json"), "w", encoding="utf-8") as f:
        # 紧凑写：labs 里现在带几千个日频点，indent=2 会把每个数字拆成一行，体积翻三倍
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    # 版本探针：前端每隔几分钟要问一句「后台更新了吗」，只为拿一个时间戳。
    # 原来直接拉 data.json，那是 270KB+ —— 手机上每 3 分钟下一次，流量和 JSON 解析都白烧，
    # 用户直接反馈「一直刷新、很卡」。这个文件只有几十字节。
    with open(os.path.join(SITE_DIR, "ver.json"), "w", encoding="utf-8") as f:
        json.dump({"ts": latest.get("generated_at_ts"),
                   "at": latest.get("generated_at"),
                   "td": latest.get("trade_date")},
                  f, ensure_ascii=False, separators=(",", ":"))

    # ETF 分钟成交额快照：构建期抓一次落成同源 JSON，让首屏不必等浏览器
    # 跨域连腾讯接口（那条路在代理/VPN 下经常不通，表现就是「这块没有图」）
    from src import efseed as EFS
    EFS.refresh(HERE)

    from src import site_template as T
    html = T.render(payload)
    with open(os.path.join(SITE_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"已生成 docs/index.html（{len(html)/1024:.1f} KB），历史 {len(rows)} 期")


if __name__ == "__main__":
    main()
