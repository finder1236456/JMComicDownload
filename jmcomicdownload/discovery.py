"""Read-only views of the jmcomic mobile client. No history or task writes."""

import base64
import re
from io import BytesIO

from .engine import jm_client


def categories(data):
    def entry(item):
        return {"name": item["name"], "slug": item["slug"]}

    # Empty slugs point to the latest feed. Search shortcuts aren't rank filters.
    return [
        dict(
            **entry(item),
            subs=[
                entry(sub)
                for sub in item.get("sub_categories") or []
                if sub.get("slug")
            ],
        )
        for item in data["categories"]
        if item.get("type") == "slug" and item.get("slug")
    ]


def albums(result, page):
    items = []
    seen = set()
    for index, (aid, info) in enumerate(result.content):
        if not re.fullmatch(r"[1-9][0-9]{0,14}", aid) or aid in seen:
            continue
        seen.add(aid)
        author = info.get("author") or ""
        if isinstance(author, list):
            author = "、".join(author)
        items.append(
            {
                "aid": aid,
                "title": (info.get("name") or f"JM{aid}")[:500],
                "author": author[:150],
                "category": (info.get("category") or {}).get("title", ""),
                "position": (page - 1) * result.page_size + index + 1,
            }
        )
    return {"items": items, "total": result.total, "pages": max(1, result.page_count)}


def cover(client, aid):
    from jmcomic import JmcomicText
    from PIL import Image

    url = JmcomicText.get_album_cover_url(aid, size="_3x4")
    raw = client.get_jm_image(url).content
    if len(raw) > 5_000_000:
        return None
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > 12_000_000:
            return None
        image.thumbnail((144, 192))
        output = BytesIO()
        image.convert("RGB").save(output, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()


def query(method, params, timeout):
    from jmcomic import JmMagicConstants as JM

    def client():
        # Leave room for client initialization within the desktop's 30s RPC limit.
        return jm_client(retries=0, timeout=min(timeout, 12))[1]

    if method == "discover.tags":
        return list(dict.fromkeys(t.strip() for t in client().hot_tags() if t.strip()))
    if method == "discover.categories":
        return categories(client().get_categories())
    if method == "discover.cover":
        aid = params["aid"]
        if not re.fullmatch(r"[1-9][0-9]{0,14}", aid):
            raise ValueError("作品编号无效")
        return cover(client(), aid)
    if method != "discover.list":
        raise ValueError("不支持的操作")

    page = params.get("page", 1)
    if type(page) is not int or not 1 <= page <= 100000:
        raise ValueError("页码无效")
    mode = params["mode"]
    if mode == "random":
        return albums(client().random_recommend(), 1)
    if mode == "tag":
        tag = params["tag"].strip()
        if not 1 <= len(tag) <= 100:
            raise ValueError("请输入标签")
        return albums(client().search_tag(tag, page=page), page)
    if mode not in ("rank", "category"):
        raise ValueError("发现类型无效")

    period = {
        "day": JM.TIME_TODAY,
        "week": JM.TIME_WEEK,
        "month": JM.TIME_MONTH,
        "all": JM.TIME_ALL,
    }[params["period"]]
    category, sub = JM.CATEGORY_ALL, None
    if mode == "category":
        category = params["category"]
        sub = params.get("sub") or None
        for slug in (category, sub):
            if slug is not None and not re.fullmatch(r"[\w-]{1,64}", slug):
                raise ValueError("无效分类")
        if not category or category == JM.CATEGORY_ALL:
            raise ValueError("请选择分类")
    result = client().categories_filter(
        page=page,
        time=period,
        category=category,
        order_by=JM.ORDER_BY_VIEW,
        sub_category=sub,
    )
    return albums(result, page)
