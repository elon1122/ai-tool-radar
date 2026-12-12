#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 工具雷达：免费抓取 AI 工具与开发者动态，自动去重，输出 Markdown 素材。

数据源全部是公开 RSS / 公开 API，无需任何密钥或付费端点。
只依赖 Python 3 标准库，零 pip 安装。
整个目录可以随手删除，不留系统级改动。

用法：python3 tool_radar.py [pool]
  pool 可选：vendor（厂商动态）/ oss（开源工具）/ product（产品发布）/ cn（国内）
  不传则四个池全跑。

输出：脚本所在目录下的 工具素材-<日期>.md
去重：.tools-seen.json，标题近似即跳过，14 天窗口，90 天自动清理。
"""
import json
import os
import re
import sys
import datetime
import urllib.request
import gzip
import zlib
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, '.tools-seen.json')

UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36')

WINDOW_DAYS = 14     # 只跟这么多天内的记录比对
PRUNE_DAYS = 90      # 超过这么多天的记录清掉
FRESH_DAYS = 10      # 素材只收最近这么多天发布的（工具讲究新）
MAX_PER_SOURCE = 8   # 单个源最多取几条

# 每个池：名称 → [(源名, URL, 类型)]，类型 rss=标准 RSS/Atom，hn=Hacker News API
POOLS = {
    'vendor': ('厂商官方动态', [
        ('谷歌 Gemini 博客', 'https://blog.google/products/gemini/rss/', 'rss'),
        ('OpenAI 新闻', 'https://openai.com/news/rss.xml', 'rss'),
        ('Cursor 更新日志', 'https://cursor.com/changelog/rss.xml', 'rss'),
        ('Vercel 更新日志', 'https://vercel.com/changelog/rss', 'rss'),
    ]),
    'oss': ('开源工具与开发者热榜', [
        ('GitHub Trending', 'https://mshibanami.github.io/GitHubTrendingRSS/daily/all.xml', 'rss'),
        ('Hacker News 首页', 'https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30', 'hn'),
        ('Show HN 新作品', 'https://hn.algolia.com/api/v1/search?tags=show_hn&hitsPerPage=25', 'hn'),
    ]),
    'product': ('产品发布', [
        ('Product Hunt', 'https://www.producthunt.com/feed', 'rss'),
    ]),
    'cn': ('国内厂商与媒体', [
        ('量子位', 'https://www.qbitai.com/feed', 'rss'),
        ('InfoQ 中文', 'https://www.infoq.cn/feed', 'rss'),
    ]),
}

TAG_RE = re.compile(r'<[^>]+>')
WS_RE = re.compile(r'\s+')


def fetch(url, timeout=15):
    """取原文。三重兜底：gzip → identity → 纯 http。

    有的站 SSL 握手不稳（谷歌系最常见，时通时不通），单次失败不代表源坏了，
    所以重试两轮再判失败。
    """
    last = None
    for enc in ('gzip, deflate', 'identity'):
        for _ in range(2):
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': UA,
                    'Accept-Encoding': enc,
                    'Accept': 'application/rss+xml, application/xml, application/json, */*',
                })
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read()
                    ce = (r.headers.get('Content-Encoding') or '').lower()
                if 'gzip' in ce or raw[:2] == b'\x1f\x8b':
                    raw = gzip.decompress(raw)
                elif 'deflate' in ce:
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                return raw.decode('utf-8', 'ignore')
            except Exception as e:
                last = e
                continue
    # 最后一招：降成 http 再试一次（部分站 http 反而不折腾 SSL）
    if url.startswith('https://'):
        try:
            req = urllib.request.Request(url.replace('https://', 'http://', 1), headers={
                'User-Agent': UA, 'Accept-Encoding': 'identity',
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'ignore')
        except Exception as e:
            last = e
    raise last if last else RuntimeError('fetch failed')


def clean(html, limit=110):
    """去掉标签和空白，截到一句话长度。"""
    t = WS_RE.sub(' ', TAG_RE.sub(' ', html or '')).strip()
    return t[:limit] + ('…' if len(t) > limit else '')


def parse_date(s):
    """RSS 的 pubDate 格式很杂，能认出来的转成 date，认不出返回 None。"""
    if not s:
        return None
    s = s.strip()
    fmts = [
        '%a, %d %b %Y %H:%M:%S %z',
        '%a, %d %b %Y %H:%M:%S %Z',
        '%Y-%m-%dT%H:%M:%S%z',
        '%Y-%m-%dT%H:%M:%SZ',
        '%Y-%m-%d',
    ]
    for f in fmts:
        try:
            return datetime.datetime.strptime(s, f).date()
        except Exception:
            continue
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception:
            return None
    return None


def parse_rss(text):
    """标准 RSS 2.0 和 Atom 都收，返回 [{title,url,summary,date}]。"""
    out = []
    root = ET.fromstring(text.encode('utf-8'))
    # Atom
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    entries = root.findall('.//item')
    if not entries:
        entries = root.findall('.//a:entry', ns)
        for e in entries:
            title = e.findtext('a:title', '', ns)
            link = ''
            for l in e.findall('a:link', ns):
                if l.get('rel') in (None, 'alternate'):
                    link = l.get('href', '')
                    break
            summ = e.findtext('a:summary', '', ns) or e.findtext('a:content', '', ns)
            date = parse_date(e.findtext('a:updated', '', ns)
                              or e.findtext('a:published', '', ns))
            if title:
                out.append({'title': title.strip(), 'url': link,
                            'summary': clean(summ), 'date': date})
        return out
    for e in entries:
        title = e.findtext('title', '')
        link = e.findtext('link', '') or ''
        if not link:
            g = e.find('{http://www.w3.org/2005/Atom}link')
            if g is not None:
                link = g.get('href', '')
        summ = e.findtext('description', '') or e.findtext('{http://purl.org/rss/1.0/modules/content/}encoded', '')
        date = parse_date(e.findtext('pubDate', ''))
        if title:
            out.append({'title': clean(title, 140), 'url': link,
                        'summary': clean(summ), 'date': date})
    return out


def parse_hn(text):
    """HN 首页：只留有点数、有外链的，标题就是工具名。"""
    d = json.loads(text)
    out = []
    for h in d.get('hits', []):
        title = h.get('title') or ''
        url = h.get('url') or ''
        if not title or not url:
            continue
        out.append({
            'title': title,
            'url': url,
            'summary': f"{h.get('points', 0)} points · {h.get('num_comments', 0)} comments",
            'date': parse_date((h.get('created_at') or '')[:10]),
        })
    return out


def bigrams(text):
    t = ''.join(ch for ch in text if not ch.isspace()
                and ch not in '，。！？、：；""''（）()【】[]—-…·,.!?:;')
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similar(a, b):
    if a == b:
        return True
    ga, gb = bigrams(a), bigrams(b)
    if not ga or not gb:
        return False
    return len(ga & gb) / len(ga | gb) >= 0.5


def load_seen():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding='utf-8'))
        except Exception:
            return {}
    return {}


def main():
    want = sys.argv[1] if len(sys.argv) > 1 else ''
    pools = {want: POOLS[want]} if want in POOLS else POOLS

    today = datetime.date.today()
    seen = load_seen()
    cutoff_prune = (today - datetime.timedelta(days=PRUNE_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if str(v) >= cutoff_prune}
    recent = [k for k, v in seen.items()
              if str(v) >= (today - datetime.timedelta(days=WINDOW_DAYS)).isoformat()]

    blocks = []
    warns = []
    total = 0

    for key, (label, sources) in pools.items():
        rows = []
        for name, url, kind in sources:
            try:
                raw = fetch(url)
                items = parse_hn(raw) if kind == 'hn' else parse_rss(raw)
            except Exception as e:
                warns.append(f'- {name}：抓取失败（{type(e).__name__}: {str(e)[:80]}）')
                continue
            fresh = []
            for x in items[:MAX_PER_SOURCE * 2]:
                d = x.get('date')
                if d and (today - d).days > FRESH_DAYS:
                    continue
                if any(similar(x['title'], old) for old in recent):
                    continue
                seen[x['title']] = today.isoformat()
                recent.append(x['title'])
                fresh.append(x)
                if len(fresh) >= MAX_PER_SOURCE:
                    break
            if not fresh:
                continue
            total += len(fresh)
            rows.append(f'#### {name}')
            for x in fresh:
                rows.append(f'- {x["title"]}')
                if x['summary']:
                    rows.append(f'  {x["summary"]}')
                if x['url']:
                    rows.append(f'  {x["url"]}')
        if rows:
            blocks.append(f'## {label}\n\n' + '\n'.join(rows))

    json.dump(seen, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)

    out_path = os.path.join(BASE, f'工具素材-{today.isoformat()}.md')
    head = [f'# 工具条素材（{today.isoformat()}）', '',
            f'共 {total} 条新增。这里是「新功能/新工具/小工具」的料，'
            f'与热榜素材分开，专供工具条选题。', '']
    body = '\n\n'.join(blocks) if blocks else '（本次各工具源无新增）'
    tail = ['', '## 抓取告警', *warns] if warns else []
    open(out_path, 'w', encoding='utf-8').write(
        '\n'.join(head) + body + '\n' + '\n'.join(tail) + '\n')

    print(json.dumps({
        'date': today.isoformat(),
        'new_items': total,
        'sources_failed': len(warns),
        'material': out_path,
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
