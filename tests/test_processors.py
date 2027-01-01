import unittest
from src.processors import (
    cluster_duplicates, duplicate_similarity, editorial_record, importance_score,
    interleave_sources, make_tags, media_kinds, normalize_fa, is_non_news_item,
)


class ProcessorTests(unittest.TestCase):
    def test_persian_normalization(self):
        self.assertEqual(normalize_fa("كيهان ي"), "کیهان ی")

    def test_media_detection(self):
        self.assertEqual(media_kinds('[{"url":"https://x/a.mp4","type":"video/mp4"}]'), ["video"])

    def test_duplicate_cluster_keeps_both_sources(self):
        a = {"id":"1","source_id":"a","source_name":"A","title":"زلزله در تهران","canonical_url":"https://a/1"}
        b = {"id":"2","source_id":"b","source_name":"B","title":"زلزله در تهران","canonical_url":"https://b/2"}
        groups = cluster_duplicates([a,b])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)
        self.assertEqual(duplicate_similarity(a,b), 1.0)

    def test_urgent_news_scores_higher(self):
        self.assertGreater(importance_score("هشدار فوری زلزله"), importance_score("گزارش معمولی فرهنگی"))

    def test_tags_are_bounded(self):
        self.assertLessEqual(len(make_tags("اقتصاد ایران و سیاست")), 5)

    def test_non_news_category_pages_not_topic_biased(self):
        self.assertTrue(is_non_news_item("خودرو", "https://example.com/car"))
        self.assertTrue(is_non_news_item("فال روزانه", "https://example.com/horoscope/today"))
        self.assertFalse(is_non_news_item("افزایش تولید خودرو", "https://example.com/car/news/story-123"))
        self.assertFalse(is_non_news_item("معرفی گوشی جدید", "https://example.com/mobile/news/phone-123"))

    def test_interleave_publishers(self):
        items = [
          {"source_id":"A","published_at":"2026-12-28T10:00:00+00:00","id":"a1"},
          {"source_id":"A","published_at":"2026-12-28T09:00:00+00:00","id":"a2"},
          {"source_id":"B","published_at":"2026-12-28T08:00:00+00:00","id":"b1"},
        ]
        out = interleave_sources(items)
        self.assertEqual([x["source_id"] for x in out], ["A","B","A"])

    def test_editorial_record_preserves_source_names(self):
        record = editorial_record([{"id":"x","title":"هشدار فوری در تهران","source_name":"منبع الف","source_id":"a","content":"متن خبر","published_at":"2026-12-28T10:00:00+00:00"}])
        self.assertIn("منبع الف", record["source_names"])
        self.assertEqual(record["status"], "pending-editorial-review")


    def test_arabic_persian_variants_and_zwnj_normalize(self):
        self.assertEqual(normalize_fa("مي‌گويد كاهش"), "می گوید کاهش")

    def test_reordered_market_headlines_match(self):
        a = {"title": "افزایش قیمت دلار در بازار امروز"}
        b = {"title": "قیمت دلار امروز در بازار افزایش یافت"}
        self.assertGreaterEqual(duplicate_similarity(a, b), 0.56)

    def test_persian_paraphrase_with_morphology_matches(self):
        a = {"title": "زلزله در تهران؛ مدارس تعطیل شدند"}
        b = {"title": "تعطیلی مدارس تهران پس از وقوع زلزله"}
        self.assertGreaterEqual(duplicate_similarity(a, b), 0.56)

    def test_unrelated_headlines_do_not_match(self):
        a = {"title": "زلزله در تهران؛ مدارس تعطیل شدند"}
        b = {"title": "قیمت دلار امروز در بازار افزایش یافت"}
        self.assertLess(duplicate_similarity(a, b), 0.56)

    def test_cluster_duplicates_keeps_distinct_stories_separate(self):
        items = [
            {"id": "1", "title": "زلزله در تهران؛ مدارس تعطیل شدند"},
            {"id": "2", "title": "تعطیلی مدارس تهران پس از وقوع زلزله"},
            {"id": "3", "title": "قیمت دلار امروز در بازار افزایش یافت"},
        ]
        groups = cluster_duplicates(items)
        self.assertEqual(sorted(len(group) for group in groups), [1, 2])


if __name__ == "__main__":
    unittest.main()
