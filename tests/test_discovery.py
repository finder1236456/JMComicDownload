"""Offline discovery contract checks with the pinned jmcomic client."""

import unittest
from base64 import b64decode
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from jmcomic import JmApiClient, JmSearchPage
from PIL import Image

from jmcomicdownload.discovery import query
from jmcomicdownload.engine import jm_client


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        with patch.object(JmApiClient, "after_init"):
            pair = jm_client()
        self.client = pair[1]
        self.factory = self.enterContext(
            patch("jmcomicdownload.discovery.jm_client", return_value=pair)
        )
        self.api = self.enterContext(patch.object(self.client, "req_api"))
        self.api.return_value.model_data = SimpleNamespace(
            total="90",
            content=[
                {
                    "id": "111",
                    "name": "山海",
                    "author": "作者",
                    "category": {"title": "短篇"},
                }
            ],
        )

    def test_periods_and_paging(self):
        for period, order in (
            ("day", "mv_t"),
            ("week", "mv_w"),
            ("month", "mv_m"),
            ("all", "mv"),
        ):
            result = query(
                "discover.list", {"mode": "rank", "period": period, "page": 2}, 25
            )
            params = parse_qs(urlsplit(self.api.call_args.args[0]).query)
            self.assertEqual(params, {"o": [order], "c": ["0"], "page": ["2"]})
            self.assertEqual(result["pages"], 2)
            self.assertEqual(result["items"][0]["position"], 81)
            self.assertEqual(result["items"][0]["category"], "短篇")

    def test_catalog_and_subcategory(self):
        self.api.return_value.res_data = {
            "categories": [
                {"slug": "", "name": "最新"},
                {
                    "slug": "doujin",
                    "type": "slug",
                    "name": "同人",
                    "sub_categories": [{"slug": "CG", "name": "图集", "CID": "3"}],
                },
                {"slug": "3D", "type": "search", "name": "3D"},
            ]
        }
        data = query("discover.categories", {}, 10)
        self.assertEqual(
            data,
            [
                {
                    "slug": "doujin",
                    "name": "同人",
                    "subs": [{"name": "图集", "slug": "CG"}],
                }
            ],
        )
        query(
            "discover.list",
            {"mode": "category", "category": "doujin", "sub": "CG", "period": "week"},
            10,
        )
        self.assertIn("c=doujin_CG", self.api.call_args.args[0])

    def test_tags_and_random(self):
        self.api.return_value.res_data = [" 山 ", "海", "山", ""]
        self.assertEqual(query("discover.tags", {}, 10), ["山", "海"])
        with patch.object(
            self.client, "search_tag", return_value=JmSearchPage([], 0)
        ) as find:
            result = query("discover.list", {"mode": "tag", "tag": " 山 "}, 10)
            self.assertEqual(result, {"items": [], "total": 0, "pages": 1})
            find.assert_called_once_with("山", page=1)
        self.api.return_value.res_data = [
            {"id": "123", "name": "山"},
            {"id": "123", "name": "山"},
        ]
        self.assertEqual(
            len(query("discover.list", {"mode": "random"}, 10)["items"]), 1
        )
        self.api.assert_called_with(self.client.API_RANDOM_RECOMMEND)

    def test_cover_is_a_thumbnail_from_the_client(self):
        raw = BytesIO()
        Image.new("RGB", (300, 400), "teal").save(raw, "PNG")
        with patch.object(self.client, "get_jm_image") as fetch:
            fetch.return_value.content = raw.getvalue()
            data = query("discover.cover", {"aid": "321"}, 10)
            self.assertTrue(
                fetch.call_args.args[0].endswith("/media/albums/321_3x4.jpg")
            )
        prefix, image = data.split(",")
        self.assertEqual(prefix, "data:image/jpeg;base64")
        with Image.open(BytesIO(b64decode(image))) as thumbnail:
            self.assertEqual(thumbnail.size, (144, 192))
            self.assertEqual(thumbnail.format, "JPEG")

    def test_invalid_filters_rejected_before_network(self):
        for params in [
            {"mode": "tag", "tag": "   "},
            {"mode": "rank", "period": "year"},
            {"mode": "rank", "page": 0},
            {"mode": "category", "category": "../", "period": "all"},
        ]:
            with self.assertRaises((ValueError, KeyError)):
                query("discover.list", params, 10)
        with self.assertRaises(ValueError):
            query("discover.cover", {"aid": "https://example.invalid"}, 10)
        self.factory.assert_not_called()
