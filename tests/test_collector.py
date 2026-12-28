import importlib.util
import json
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "src" / "collector.py"
SPEC = importlib.util.spec_from_file_location("collector", MODULE)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)


class CollectorTests(unittest.TestCase):
    def test_canonicalize_removes_tracking(self):
        self.assertEqual(
            collector.canonicalize("https://Example.com/story/?utm_source=x&ref=y&id=4#part"),
            "https://example.com/story?id=4",
        )

    def test_parse_rss_and_media(self):
        source = {"id": "test", "name": "Test", "url": "https://example.com/feed", "adapter": "rss"}
        xml = b"""<rss version="2.0"><channel><item><title>Test headline</title>
        <link>https://example.com/a?utm_source=x</link><description>Summary</description>
        <pubDate>Sat, 27 Dec 2026 10:00:00 GMT</pubDate>
        <enclosure url="/video.mp4" type="video/mp4"/></item></channel></rss>"""
        items = collector.parse_feed(xml, source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["canonical_url"], "https://example.com/a")
        self.assertIn("video.mp4", items[0]["media_json"])
        self.assertIsNotNone(items[0]["published_at"])

    def test_eitaa_public_channel_post_links(self):
        source = {"id":"eitaa-test","name":"Test Eitaa","url":"https://eitaa.com/demo_channel","adapter":"eitaa-public"}
        page = b"""<html><body><a href="/demo_channel/12345">\xd8\xae\xd8\xa8\xd8\xb1 \xd8\xa7\xd8\xb2 \xda\xa9\xd8\xa7\xd9\x86\xd8\xa7\xd9\x84</a></body></html>"""
        items = collector.parse_public_html(page, source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["canonical_url"], "https://eitaa.com/demo_channel/12345")

    def test_eitaa_channel_bio_is_not_collected_as_post(self):
        source = {"id":"eitaa-test","name":"Test Eitaa","url":"https://eitaa.com/demo_channel","adapter":"eitaa-public"}
        page = """<html><head><meta property="og:description" content="بیوی ثابت کانال و توضیحات آن"></head><body>
        <p>بیوی ثابت کانال و توضیحات آن</p>
        <a href="/demo_channel/12345">خبر مهم امروز از کانال</a>
        </body></html>""".encode()
        items = collector.parse_public_html(page, source)
        self.assertEqual(len(items), 1)
        self.assertNotIn("بیوی ثابت کانال", items[0]["content"])

    def test_non_news_category_pages_are_rejected_but_real_auto_news_is_kept(self):
        source = {"id":"test","name":"Test","url":"https://example.com/feed","adapter":"rss"}
        self.assertIsNone(collector.item_from_parts(source, "خودرو", "https://example.com/category/car"))
        self.assertIsNone(collector.item_from_parts(source, "فال امروز", "https://example.com/fortune/today"))
        self.assertIsNotNone(collector.item_from_parts(source, "افزایش تولید خودرو در کشور", "https://example.com/news/123"))
        self.assertIsNotNone(collector.item_from_parts(source, "افزایش تولید خودرو در کشور", "https://example.com/car/news/story-123"))
        self.assertIsNotNone(collector.item_from_parts(source, "معرفی گوشی جدید", "https://example.com/mobile/news/phone-123"))
        self.assertIsNone(collector.item_from_parts(source, "خودرو", "https://example.com/car"))

    def test_source_activation_requires_verified_iran_country(self):
        base = {"enabled": True, "url": "https://example.ir/feed", "kind": "publisher",
                "country_code": "IR", "country_verified": True}
        self.assertTrue(collector.source_is_collectable(base))
        self.assertFalse(collector.source_is_collectable({**base, "country_verified": False}))
        self.assertFalse(collector.source_is_collectable({**base, "country_code": "DE"}))

    def test_messenger_platform_is_not_automatically_collected(self):
        base = {"enabled": True, "url": "https://example.ir/channel", "country_code": "IR",
                "country_verified": True, "kind": "messenger-platform"}
        self.assertFalse(collector.source_is_collectable(base))
        self.assertFalse(collector.source_is_collectable({**base, "kind": "messenger-channel",
                                                          "user_selected": False}))
        self.assertTrue(collector.source_is_collectable({**base, "kind": "messenger-channel",
                                                         "user_selected": True}))

    def test_bbc_domain_filter(self):
        source = {"id": "x", "name": "x", "url": "https://example.com"}
        self.assertIsNone(collector.item_from_parts(source, "title", "https://www.bbc.com/news/a"))

    def test_registry_is_open_and_has_user_eitaa_channels(self):
        config = json.loads((Path(__file__).parents[1] / "config" / "sources.json").read_text())
        self.assertGreater(len(config["sources"]), 18)
        self.assertTrue(config["policies"]["source_registry_is_open_ended"])
        self.assertTrue(config["policies"]["messenger_channels_require_user_selection"])
        urls = {x["url"] for x in config["sources"]}
        self.assertIn("https://eitaa.com/irane_bidar", urls)
        self.assertIn("https://eitaa.com/bidariymelat", urls)


if __name__ == "__main__":
    unittest.main()
