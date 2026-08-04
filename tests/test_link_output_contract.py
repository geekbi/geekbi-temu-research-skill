import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class LinkOutputContractTest(unittest.TestCase):
    def test_root_skill_makes_links_a_delivery_requirement(self):
        content = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("名称链接完整性是交付前置条件", content)
        self.assertIn("非空 `linkUrl` 的对象数必须等于可点击名称数", content)
        self.assertIn("其他链接状态保持静默", content)
        self.assertIn("直接返回对应的可点击名称", content)

    def test_each_search_capability_requires_a_linked_primary_name(self):
        cases = {
            "Temu商品搜索.md": ("[商品标题](<linkUrl>)", "用户只索要商品链接时"),
            "Temu店铺搜索.md": ("[店铺名称](<linkUrl>)", "用户只索要店铺链接时"),
            "Temu关键词搜索.md": ("[关键词](<linkUrl>)", "用户只索要关键词链接时"),
            "Temu类目搜索.md": (
                "[类目名称或完整类目路径](<linkUrl>)",
                "用户只索要类目链接时",
            ),
        }
        for filename, (markdown_link, link_only_rule) in cases.items():
            with self.subTest(filename=filename):
                content = (ROOT / "references" / filename).read_text(encoding="utf-8")
                self.assertIn(markdown_link, content)
                self.assertIn("缺少任何一个都先修复再交付", content)
                self.assertIn(link_only_rule, content)
                self.assertIn("不附加接口、字段、链接类型或缺失状态说明", content)


if __name__ == "__main__":
    unittest.main()
