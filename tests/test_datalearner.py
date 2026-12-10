"""2026-12-10 DataLearner 表格从 4 列改为 7 列，解析必须兼容两种布局。"""
import unittest

import fetch_model_data as F


class DataLearnerLayout(unittest.TestCase):
    def test_new_layout_name_creator_index(self):
        html = """
        <table>
          <tr><td></td><td>Claude Fable 5.2 max 更多成绩</td>
              <td>Anthropic</td><td>65</td><td>$26.5</td><td>2026-11-09</td><td>闭源</td></tr>
          <tr><td>4</td><td>Gemini 4 Carbon high 更多成绩</td>
              <td>Google DeepMind</td><td>60</td><td>$7.76</td><td>2026-10-28</td><td>闭源</td></tr>
        </table>
        """
        rows = F.parse_datalearner(html)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], {
            "rank": "", "name": "Claude Fable 5.2 max",
            "index": 65, "creator": "Anthropic",
        })
        self.assertEqual(rows[1]["name"], "Gemini 4 Carbon high")
        self.assertEqual(rows[1]["creator"], "Google DeepMind")

    def test_header_reordered_and_extra_columns(self):
        html = """
        <table>
          <thead><tr><th>模型</th><th>智能指数</th><th>开源状态</th>
              <th>厂商</th><th>排名</th></tr></thead>
          <tbody>
            <tr><td>Claude Fable 5.2 max 更多成绩</td><td>65</td>
                <td>闭源</td><td>Anthropic</td><td>1</td></tr>
          </tbody>
        </table>
        """
        rows = F.parse_datalearner(html)
        self.assertEqual(rows, [{
            "rank": "1", "name": "Claude Fable 5.2 max",
            "index": 65, "creator": "Anthropic",
        }])


    def test_old_layout_still_parses(self):
        html = """
        <table>
          <tr><td>1</td><td>GPT-6.2 Astra</td><td>62</td><td>OpenAI</td></tr>
        </table>
        """
        rows = F.parse_datalearner(html)
        self.assertEqual(rows, [{
            "rank": "1", "name": "GPT-6.2 Astra",
            "index": 62, "creator": "OpenAI",
        }])


if __name__ == "__main__":
    unittest.main()
