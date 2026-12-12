# AI 工具雷达（ai-tool-radar）

免费抓取 AI 工具与开发者动态，自动去重，输出 Markdown 素材。

抓的是公开 RSS 和公开 API：GitHub Trending、Hacker News、Product Hunt、谷歌 Gemini 博客、OpenAI 新闻、Cursor / Vercel 更新日志、量子位、InfoQ 中文。不需要密钥，不需要付费端点，不收集任何个人信息。

适合内容创作者、独立开发者用来找「今天有什么新工具」的选题。

## 输出长什么样

```markdown
# 工具条素材（2026-12-12）

共 12 条新增。

## 开源工具与开发者热榜

#### Hacker News 首页
- Show HN: I built a tool that ...
  142 points · 38 comments
  https://...
```

## 安装

只需要 Python 3.8+，零 pip 依赖。

```bash
git clone https://github.com/elon1122/ai-tool-radar.git
cd ai-tool-radar
python3 tool_radar.py
```

跑完会在当前目录生成 `工具素材-<日期>.md`，同时用 `.tools-seen.json` 记住已抓过的标题，14 天内不重复，90 天自动清理。

## 用法

```bash
# 四个池全跑
python3 tool_radar.py

# 只跑其中一个池
python3 tool_radar.py vendor    # 厂商官方动态
python3 tool_radar.py oss       # 开源工具与开发者热榜
python3 tool_radar.py product   # 产品发布
python3 tool_radar.py cn        # 国内厂商与媒体
```

## 加自己的源

只改脚本顶部的 `POOLS` 字典一处，按现有格式加一行即可：

```python
'oss': ('开源工具与开发者热榜', [
    ('我的源', 'https://example.com/feed.xml', 'rss'),
    ...
]),
```

RSS / Atom 用 `rss`，Hacker News Algolia API 用 `hn`。

## 说明

- 只抓取公开、无需登录即可访问的源；抓取失败会在文末「抓取告警」列出，不影响其余源。
- 每台机器独立维护自己的去重库，不上传、不联网回传。
- 抓取结果仅供选题参考，内容版权归原作者所有。
