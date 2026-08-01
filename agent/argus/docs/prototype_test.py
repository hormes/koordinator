import feedparser
import time
import re
from datetime import datetime, timedelta
import requests

# 1. 配置你想监控的 RSS 列表
RSS_FEEDS = {
    "Kubernetes": "https://kubernetes.io/feed.xml",
    "NVIDIA Tech": "https://developer.nvidia.com/blog/feed/",
    "PyTorch": "https://pytorch.org/feed.xml",
    "AWS": "https://aws.amazon.com/blogs/architecture/feed/",
    "Anyscale": "https://www.anyscale.com/blog/rss.xml",
    "Docker": "https://www.docker.com/blog/feed/",
    "OpenAI": "https://openai.com/news/rss.xml",
    "Anthropic": "https://www.anthropic.com/rss.xml"
}

def get_full_content_via_jina(url: str) -> str:
    """使用 Jina Reader 将任意博客链接转为干净的 Markdown 全文"""
    jina_url = f"https://r.jina.ai/{url}"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    # 💡 如果你在国内本地测试，且开了科学上网软件（如 Clash，默认端口 7890），可以取消下面这行的注释：
    # proxies = {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
    proxies = None

    try:
        # 将 timeout 提高到 30 秒，给 Jina 足够的抓取时间
        response = requests.get(jina_url, headers=headers, proxies=proxies, timeout=30)
        if response.status_code == 200:
            return response.text
    except Exception as e:
        print(f"⚠️ Jina 抓取全文失败 ({url[:40]}...): {e}")

    return "" # 失败返回空字符串

def clean_summary(raw_html: str) -> str:
    """去掉 RSS 摘要里的 HTML 标签和多余空白，得到纯文本摘要"""
    if not raw_html:
        return ""
    text = re.sub(r"<[^>]+>", "", raw_html)          # 去掉 HTML 标签
    text = re.sub(r"\s+", " ", text).strip()          # 压缩空白
    return text

def fetch_daily_rss_updates():
    # 获取 24 小时前的时间戳
    window = datetime.now() - timedelta(days=7)
    today_articles = []

    for source_name, feed_url in RSS_FEEDS.items():
        print(f"Checking {source_name}...")
        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            print(f"❌ RSS 源解析失败 {source_name}: {e}")
            continue

        for entry in feed.entries:
            # 解析时间
            published_parsed = entry.get('published_parsed') or entry.get('updated_parsed')
            if published_parsed:
                pub_date = datetime.fromtimestamp(time.mktime(published_parsed))
            else:
                pub_date = datetime.now()

            # 只保留过去 24 小时内的文章
            if pub_date >= window:
                title = entry.title
                link = entry.link
                # RSS 默认自带的摘要/描述（先清洗成纯文本）
                rss_summary = clean_summary(entry.get('summary', '') or entry.get('description', ''))

                print(f"🔥 发现新文章: {title}")

                # 尝试用 Jina 获取全文
                full_markdown = get_full_content_via_jina(link)

                # 💡【核心降级逻辑】：如果 Jina 抓取失败，降级使用 RSS 自带的摘要！
                final_content = full_markdown if full_markdown.strip() else rss_summary
                if not full_markdown.strip():
                    print("  ↳ 提示: Jina 提取失败，已降级使用 RSS 原生摘要。")

                today_articles.append({
                    "source": source_name,
                    "title": title,
                    "link": link,
                    "pub_date": pub_date.strftime("%Y-%m-%d %H:%M"),
                    "summary": rss_summary,             # RSS 原生摘要
                    "content": final_content[:4000] # 限制长度送给 LLM
                })

    return today_articles

if __name__ == "__main__":
    articles = fetch_daily_rss_updates()
    print(f"\n✅ 抓取完成！今日共获取到 {len(articles)} 篇新内容。")
    for a in articles:
        print("=" * 80)
        print(f"[{a['source']}] {a['title']}")
        print(f"链接: {a['link']}")
        print(f"发布时间: {a['pub_date']}")

        # 摘要（RSS 原生），太长则截断
        if a['summary']:
            summary_preview = a['summary'][:300]
            ellipsis = "..." if len(a['summary']) > 300 else ""
            print(f"\n📝 摘要:\n{summary_preview}{ellipsis}")
        else:
            print("\n📝 摘要: (无)")

        # 抓取到的正文全文
        print(f"\n📄 内容 (共 {len(a['content'])} 字符):\n{a['content']}")
        print()
