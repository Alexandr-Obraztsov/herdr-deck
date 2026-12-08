import unittest

from herdr_deck.schema import extract_json_from_text, validate_schema


class TestSchema(unittest.TestCase):
    def test_valid_object(self):
        schema = {
            "type": "object",
            "required": ["approved", "count", "tags"],
            "additionalProperties": False,
            "properties": {
                "approved": {"type": "boolean"},
                "count": {"type": "integer", "minimum": 0},
                "tags": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            },
        }
        self.assertEqual(validate_schema({"approved": True, "count": 2, "tags": ["ok"]}, schema), [])

    def test_bool_is_not_integer(self):
        self.assertTrue(validate_schema(True, {"type": "integer"}))
        self.assertTrue(validate_schema(False, {"type": "number"}))
        self.assertEqual(validate_schema(1, {"type": "integer"}), [])

    def test_errors_reported_with_paths(self):
        schema = {
            "type": "object",
            "required": ["approved", "issues"],
            "properties": {
                "approved": {"type": "boolean"},
                "issues": {"type": "array", "items": {"type": "string"}},
            },
        }
        errs = validate_schema({"approved": "yes", "issues": [123]}, schema)
        self.assertEqual(len(errs), 2)
        self.assertIn("$.approved", errs[0])
        self.assertIn("$.issues[0]", errs[1])

    def test_extract_json_from_fenced_and_prose(self):
        text = (
            "Here is my analysis.\n"
            "```json\n{\"step\": 1}\n```\n"
            "Final answer:\n"
            "```json\n{\"approved\": true, \"issues\": []}\n```\n"
        )
        val, found = extract_json_from_text(text)
        self.assertTrue(found)
        self.assertEqual(val, {"approved": True, "issues": []})

    def test_extract_raw_json_from_end(self):
        text = "Done checking files.\n[\"a.py\", \"b.py\"]"
        val, found = extract_json_from_text(text)
        self.assertTrue(found)
        self.assertEqual(val, ["a.py", "b.py"])

    def test_extract_missing_json(self):
        val, found = extract_json_from_text("Just plain prose with no JSON.")
        self.assertFalse(found)
        self.assertIsNone(val)


if __name__ == "__main__":
    unittest.main()
