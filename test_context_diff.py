from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy

from benchmark import BASE_HEADER, QUESTION, encode, evaluate, pack_state
from context_diff import DELIMITER, MAX_BYTES, PackError, compare, load, parse, render


class DiffTests(unittest.TestCase):
    def setup(self, left=None, right=None):
        start=pack_state()
        return parse(encode(start) if left is None else left),parse(encode(start) if right is None else right)

    def test_identical(self):
        self.assertEqual(render(compare(*self.setup())).splitlines()[0],"Identical packs.")

    def test_reformat_and_unicode(self):
        a,b=self.setup(right=encode(pack_state(),ensure_ascii=False,sort_keys=True,indent=2))
        self.assertTrue(compare(a,b)["bytes_changed"])
        self.assertFalse(compare(a,b)["material_change"])

    def test_all_approved_fields(self):
        end=pack_state()
        end["facts"]["role"].update(value="private value",source="fake-2",effective="2026-12-30T00:00:00Z")
        a,b=self.setup(right=encode(end))
        change=compare(a,b)["approved_facts"]["changed"][0]["fields"]
        self.assertEqual(change["source"]["after"],"fake-2")
        self.assertEqual(change["effective"]["after"],"2026-12-30T00:00:00Z")
        self.assertIsNone(change["value"])
        self.assertEqual(compare(a,b,show_values=True)["approved_facts"]["changed"][0]["fields"]["value"]["after"],"private value")

    def test_added_and_removed(self):
        end=pack_state()
        end["facts"]["other"]=end["facts"].pop("role")
        delta=compare(*self.setup(right=encode(end)))["approved_facts"]
        self.assertEqual(delta["added"][0]["key"],"other")
        self.assertEqual(delta["removed"][0]["key"],"role")
        self.assertNotIn("value",delta["removed"][0]["record"])

    def test_excerpt_change_is_redacted_and_separate(self):
        end=pack_state()
        end["unverified_evidence"][0]["excerpt"]="private excerpt"
        a,b=self.setup(right=encode(end))
        result=compare(a,b)
        self.assertTrue(result["material_change"])
        self.assertEqual(result["approved_facts"]["changed"],[])
        first=result["unverified_excerpts"]["changed"][0]
        self.assertEqual(first["fields"],{"excerpt":None})
        self.assertNotIn("private excerpt",render(result))
        self.assertIn("private excerpt",render(compare(a,b,show_values=True)))

    def test_order_and_strict_order(self):
        end=pack_state()
        end["unverified_evidence"].reverse()
        a,b=self.setup(right=encode(end))
        self.assertFalse(compare(a,b)["material_change"])
        self.assertTrue(compare(a,b)["excerpt_order_changed"])
        self.assertTrue(compare(a,b,strict_order=True)["material_change"])

    def test_all_metadata(self):
        end=pack_state()
        end.update(project="another",omitted_by_budget=2,missing=["metrics","owner-in-second"],conflicting_slots=["schedule"])
        res=compare(*self.setup(right=encode(end)))
        self.assertEqual(res["project_change"]["after"],"another")
        self.assertEqual(res["missing"],{"added":["owner-in-second"],"removed":["funding"]})
        self.assertEqual(res["conflicting_slots"],{"added":["schedule"],"removed":["duration"]})
        self.assertEqual(res["omitted_by_budget_change"],{"before":0,"after":2})

    def test_question_is_byte_sensitive_and_never_displayed(self):
        a,b=self.setup(right=encode(pack_state(),question=QUESTION+"\nUNIQUE PRIVATE DRAFT✨"+DELIMITER+"inner"))
        self.assertTrue(compare(a,b)["question_changed"])
        self.assertNotIn("UNIQUE PRIVATE DRAFT",render(compare(a,b,show_values=True)))

    def test_preamble_changes_not_displayed(self):
        a,b=self.setup(right=encode(pack_state(),header=BASE_HEADER+" secret-preamble"))
        self.assertTrue(compare(a,b)["header_changed"])
        self.assertNotIn("secret-preamble",render(compare(a,b,show_values=True)))

    def test_duplicate_json_key_rejected(self):
        blob=encode(pack_state()).replace(b'"project":',b'"project":"conflicting", "project":',1)
        with self.assertRaisesRegex(PackError,"duplicate"):
            parse(blob)

    def test_unknown_schema_fails_closed(self):
        with self.assertRaisesRegex(PackError,"unsupported"):
            parse(encode({**pack_state(),"important_new_field":False}))

    def test_malformed_nonfinite_and_surrogates(self):
        for spec in ({"omitted_by_budget": True},{"omitted_by_budget": float("nan")},{"project":"\ud800"}):
            with self.subTest(spec=spec):
                with self.assertRaises(PackError):
                    parse(encode({**pack_state(),**spec}))

    def test_overlimit_int_is_not_an_unhandled_runtime_error(self):
        b=encode(pack_state()).replace(b'"omitted_by_budget": 0',b'"omitted_by_budget": -'+b'9'*5000)
        with self.assertRaises(PackError):
            parse(b)

    def test_markers_utf8_size(self):
        for blob in (b"\xff",b"junk",encode(pack_state()).split(b"\n\nMy request")[0],b"x"*(MAX_BYTES+1)):
            with self.subTest(size=len(blob)):
                with self.assertRaises(PackError):
                    parse(blob)

    def test_fact_conflicting_overlap_fails(self):
        end=pack_state()
        end["conflicting_slots"].append("role")
        with self.assertRaisesRegex(PackError,"overlap"):
            parse(encode(end))

    def test_duplicate_excerpt_source_fails(self):
        end=pack_state(); end["unverified_evidence"].append(deepcopy(end["unverified_evidence"][0]))
        with self.assertRaisesRegex(PackError,"duplicate"):
            parse(encode(end))

    def test_terminal_controls_escape_even_for_untrusted_project_names(self):
        end=pack_state(); end["project"]="read\x1b[2Jhere"
        out=render(compare(*self.setup(right=encode(end))))
        self.assertNotIn("\x1b",out)
        self.assertIn(r"\u001b",out)

    def test_nonregular_input_fails(self):
        with self.assertRaises(PackError):
            load(".")

    def test_cli_codes_and_safe_json_output(self):
        with tempfile.TemporaryDirectory() as folder:
            a=Path(folder)/"a.txt"; b=Path(folder)/"b.txt"
            a.write_bytes(encode(pack_state()))
            b.write_bytes(encode(pack_state(),question="PRIVATE-DRAFT-STRING"))
            cmd=[sys.executable,str(Path(__file__).with_name("context_diff.py"))]
            opts={"capture_output":True,"text":True}
            self.assertEqual(subprocess.run(cmd+[str(a),str(a)],**opts).returncode,0)
            change=subprocess.run(cmd+[str(a),str(b),"--json"],**opts)
            self.assertEqual(change.returncode,1)
            self.assertIn('"question_changed": true',change.stdout)
            self.assertNotIn("PRIVATE-DRAFT-STRING",change.stdout)
            b.write_bytes(b"invalid")
            self.assertEqual(subprocess.run(cmd+[str(a),str(b)],**opts).returncode,2)

    def test_benchmark_controls(self):
        r=evaluate(2)
        self.assertEqual(r["total"],42)
        self.assertEqual(r["results"]["context_diff_default"]["missed_changes"],0)
        self.assertEqual(r["results"]["context_diff_default"]["false_alerts"],0)
        self.assertEqual(r["results"]["naive_exact_text"]["false_alerts"],10)


if __name__=="__main__":
    unittest.main()
