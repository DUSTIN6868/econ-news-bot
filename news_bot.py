"""
Bot tin tức kinh tế → Telegram
Chạy thử:  python news_bot.py --dry-run
"""

import sys
import os
import time
import datetime
import textwrap
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

# ─────────────────── TÙY CHỈNH ───────────────────
FEEDS = [
    # (tên hiển thị, url RSS)
    ("VnExpress Kinh tế",   "https://vnexpress.net/rss/kinh-doanh.rss"),
    ("Tuổi Trẻ Kinh tế",    "https://tuoitre.vn/rss/kinh-te.rss"),
    ("Dân Trí Kinh tế",     "https://dantri.com.vn/kinh-doanh.rss"),
    ("CafeF",               "https://cafef.vn/rss/home.rss"),
    ("VietnamFinance",      "https://vietnamfinance.vn/rss.html"),
    ("Tài Chính VN",        "https://tapchitaichinh.vn/rss/tap-chi-tai-chinh-rss.aspx"),
]

MAX_PER_SOURCE = 5      # số tin tối đa mỗi nguồn
HOURS = 24              # chỉ lấy tin trong N giờ qua
# ──────────────────────────────────────────────────

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.environ.get("TELEGRAM_CHAT_ID",   "")

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; EconNewsBot/1.0)"}


def fetch_feed(name: str, url: str, since: datetime.datetime) -> tuple[list[dict], str | None]:
    """Lấy RSS, trả về (danh sách tin, lỗi hoặc None)."""
    try:
        req  = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        root = ET.fromstring(data)
    except Exception as exc:
        return [], str(exc)

    items = []
    ns = {"atom": "http://www.w3.org/2005/Atom"}

    # hỗ trợ cả RSS 2.0 và Atom
    entries = root.findall(".//item") or root.findall(".//atom:entry", ns)

    for entry in entries:
        # tiêu đề
        title_el = entry.find("title") or entry.find("atom:title", ns)
        title = (title_el.text or "").strip() if title_el is not None else ""

        # link
        link_el = entry.find("link") or entry.find("atom:link", ns)
        if link_el is None:
            continue
        link = (link_el.text or link_el.get("href") or "").strip()

        # ngày
        pub_el = (entry.find("pubDate") or entry.find("dc:date", {"dc": "http://purl.org/dc/elements/1.1/"})
                  or entry.find("atom:updated", ns) or entry.find("atom:published", ns))
        pub_text = pub_el.text.strip() if pub_el is not None and pub_el.text else ""
        pub_dt = parse_date(pub_text)

        if pub_dt and pub_dt < since:
            continue  # tin cũ

        if title and link:
            items.append({"title": title, "link": link, "date": pub_dt})
        if len(items) >= MAX_PER_SOURCE:
            break

    return items, None


DATE_FORMATS = [
    "%a, %d %b %Y %H:%M:%S %z",
    "%a, %d %b %Y %H:%M:%S GMT",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d %H:%M:%S",
]

def parse_date(text: str) -> datetime.datetime | None:
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def build_message(all_items: dict[str, list[dict]], errors: dict[str, str]) -> str:
    vn_tz  = datetime.timezone(datetime.timedelta(hours=7))
    now_vn = datetime.datetime.now(vn_tz)

    lines = [
        f"📰 *BẢN TIN KINH TẾ SÁNG {now_vn.strftime('%d/%m/%Y')}*",
        f"_(tin {HOURS}h qua, cập nhật {now_vn.strftime('%H:%M')} ICT)_",
        "",
    ]

    for name, items in all_items.items():
        if not items:
            continue
        lines.append(f"🔹 *{name}*")
        for it in items:
            # Escape Markdown v2 characters in title
            safe_title = escape_md(it["title"])
            safe_link  = it["link"]
            lines.append(f"• [{safe_title}]({safe_link})")
        lines.append("")

    if errors:
        lines.append("⚠️ *Nguồn lỗi \\(bỏ qua\\):*")
        for src, err in errors.items():
            lines.append(f"• {escape_md(src)}: `{escape_md(err[:80])}`")

    return "\n".join(lines)


MD2_SPECIAL = r"\_*[]()~`>#+-=|{}.!"

def escape_md(text: str) -> str:
    for ch in MD2_SPECIAL:
        text = text.replace(ch, f"\\{ch}")
    return text


def send_telegram(token: str, chat_id: str, text: str) -> None:
    url  = f"https://api.telegram.org/bot{token}/sendMessage"
    # Telegram giới hạn 4096 ký tự; cắt nếu cần
    if len(text) > 4000:
        text = text[:4000] + "\n\\.\\.\\."
    data = urllib.parse.urlencode({
        "chat_id":    chat_id,
        "text":       text,
        "parse_mode": "MarkdownV2",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=15) as resp:
        result = resp.read()
    print(f"Telegram response: {result[:200]}")


def main():
    dry_run = "--dry-run" in sys.argv

    vn_tz  = datetime.timezone(datetime.timedelta(hours=7))
    since  = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=HOURS)

    all_items: dict[str, list[dict]] = {}
    errors:    dict[str, str]        = {}

    print(f"Đang lấy tin từ {len(FEEDS)} nguồn...")
    for name, url in FEEDS:
        print(f"  → {name} ...", end=" ", flush=True)
        items, err = fetch_feed(name, url, since)
        if err:
            errors[name] = err
            print(f"LỖI: {err[:60]}")
        else:
            all_items[name] = items
            print(f"OK ({len(items)} tin)")
        time.sleep(0.5)   # nhẹ nhàng với server

    total = sum(len(v) for v in all_items.values())
    print(f"\nTổng: {total} tin, {len(errors)} nguồn lỗi.")

    message = build_message(all_items, errors)

    if dry_run:
        print("\n─── NỘI DUNG TIN NHẮN (dry-run, không gửi) ───")
        print(message)
        return

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID.")
        sys.exit(1)

    print("\nĐang gửi lên Telegram...")
    send_telegram(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, message)
    print("✅ Đã gửi!")


if __name__ == "__main__":
    main()
