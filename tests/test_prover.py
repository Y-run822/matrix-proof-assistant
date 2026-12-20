import json
import sys
from contextlib import nullcontext
from http.server import ThreadingHTTPServer
from pathlib import Path
from subprocess import CompletedProcess, run
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import prove
import web_ui
from theorems import DEFAULT_THEOREM_ID, THEOREMS, get_theorem


class CandidateTests(unittest.TestCase):
    def test_accepts_allowed_combinations(self):
        for lemma in ("Matrix.transpose_mul", "Matrix.mul_apply"):
            for order in ("A B", "B A"):
                with self.subTest(lemma=lemma, order=order):
                    candidate = prove.Candidate.from_json({"lemma": lemma, "order": order})
                    self.assertEqual(candidate.tactic, f"exact {lemma} {order}")

    def test_rejects_invalid_candidates(self):
        for data in (
            {"lemma": "Matrix.transpose_mul", "order": "A B", "extra": True},
            {"lemma": "Matrix.transpose_mul"},
            {"lemma": "Matrix.unknown", "order": "A B"},
            {"lemma": "Matrix.transpose_mul", "order": "A A"},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                prove.Candidate.from_json(data)


class LocalOllamaTests(unittest.TestCase):
    def test_rejects_invalid_or_cloud_model(self):
        for model in ("", "two words", "model;command", "qwen2.5-coder:3b-cloud"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                prove.LocalOllama(model)


class LeanVerificationTests(unittest.TestCase):
    def test_proof_source_embeds_candidate_and_axiom_query(self):
        candidate = prove.Candidate("Matrix.transpose_mul", "B A")
        source = prove.proof_source(candidate)
        self.assertIn("set_option warningAsError true", source)
        self.assertIn("#print axioms transposeProduct", source)
        self.assertIn("  exact Matrix.transpose_mul B A", source)

    def test_checks_exit_code_and_axioms(self):
        path = prove.ROOT / "成果" / "TransposeProduct.lean"
        allowed = ["propext", "Classical.choice", "Quot.sound"]
        forbidden = [*allowed, "sorryAx"]
        for name, exit_code, diagnostic, passed, axioms in (
            ("allowed", 0, f"depends on axioms: [{', '.join(allowed)}]", True, allowed),
            ("axiom-free", 0, "does not depend on any axioms", True, []),
            ("sorry", 0, f"depends on axioms: [{', '.join(forbidden)}]", False, forbidden),
            ("compiler failure", 1, f"depends on axioms: [{', '.join(allowed)}]", False, None),
            ("missing report", 0, "", False, None),
        ):
            result = CompletedProcess(["lean", str(path)], exit_code, stdout=diagnostic)
            with self.subTest(name=name), patch.object(prove, "lean", return_value=result) as lean:
                self.assertEqual(
                    prove.verify(path),
                    {"passed": passed, "exit_code": exit_code, "axioms": axioms, "diagnostic": diagnostic},
                )
                lean.assert_called_once_with(str(path))


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        self.candidate = prove.Candidate("Matrix.transpose_mul", "A B")
        self.accepted = {"passed": True, "tactic": self.candidate.tactic, "exit_code": 0}
        self.record = {
            "checks": [self.accepted],
            "fault_injected": False,
            "retrieval": {"lemma": self.candidate.lemma},
            "generated": {"tactic": self.candidate.tactic},
            "recheck": {"exit_code": 0},
            "model": prove.MODEL,
            "ollama_version": "test",
        }

    def test_first_pass_success(self):
        explanation = prove.explain(self.record, self.candidate)
        self.assertIn("首轮候选通过Lean校验", explanation)
        self.assertNotIn("经1轮修正", explanation)
        self.assertIn("最终证明采用 `exact Matrix.transpose_mul A B`", explanation)
        self.assertIn("Lean退出码为0", explanation)

    def test_fault_injected_repair(self):
        self.record["fault_injected"] = True
        self.record["checks"].insert(
            0, {"passed": False, "tactic": "exact Matrix.transpose_mul B A", "exit_code": 1}
        )
        explanation = prove.explain(self.record, self.candidate)
        self.assertIn("演示模式调换了乘积引理的两个实参", explanation)
        self.assertIn("送检命令为 `exact Matrix.transpose_mul B A`", explanation)
        self.assertIn("类型不匹配", explanation)
        self.assertIn("Lean返回退出码1", explanation)
        self.assertIn("经1轮修正", explanation)
        self.assertIn("最终证明采用 `exact Matrix.transpose_mul A B`", explanation)


class TheoremLibraryTests(unittest.TestCase):
    def test_registry_entries(self):
        self.assertEqual(
            list(THEOREMS), ["transpose_mul", "transpose_add", "transpose_transpose", "mul_assoc", "mul_add", "add_mul"],
        )
        self.assertEqual(len({spec.output_filename for spec in THEOREMS.values()}), 6)
        self.assertEqual(get_theorem().id, DEFAULT_THEOREM_ID)
        for theorem_id, spec in THEOREMS.items():
            with self.subTest(theorem=theorem_id):
                self.assertEqual(spec.id, theorem_id)
                self.assertIs(get_theorem(theorem_id), spec)
                self.assertEqual(spec.import_stmt, "import Mathlib.Data.Matrix.Mul")
                self.assertTrue(spec.output_filename.endswith(".lean"))
                for field in ("name", "short_label", "formula_html", "formula_aria", "dimensions_html", "repair_hint"):
                    self.assertTrue(getattr(spec, field), field)
                expected = prove.Candidate.from_json({"lemma": spec.expected_lemma, "order": spec.expected_order}, spec)
                faulty = prove.Candidate.from_json({"lemma": spec.fault_lemma, "order": spec.fault_order}, spec)
                self.assertNotEqual(expected, faulty)
                for candidate in (expected, faulty):
                    source = prove.proof_source(candidate, spec)
                    self.assertEqual([line for line in source.splitlines() if line.startswith("import ")], [spec.import_stmt])
                    self.assertIn(f"{spec.statement} := by", source)
                    self.assertIn(candidate.tactic, source)
                    self.assertIn(f"#print axioms {spec.lean_name}", source)
                with self.assertRaises(ValueError):
                    prove.Candidate.from_json({"lemma": spec.expected_lemma, "order": "A A"}, spec)
                record = {
                    "checks": [
                        {"passed": False, "tactic": faulty.tactic, "exit_code": 1},
                        {"passed": True, "tactic": expected.tactic, "exit_code": 0},
                    ],
                    "fault_injected": True,
                    "retrieval": {"lemma": expected.lemma},
                    "generated": {"tactic": expected.tactic},
                    "recheck": {"exit_code": 0},
                    "model": prove.MODEL,
                    "ollama_version": "test",
                }
                explanation = prove.explain(record, expected, spec)
                self.assertTrue(explanation.startswith(f"# {spec.name}"))
                self.assertIn(spec.math_markdown, explanation)
                self.assertIn(spec.fault_explanation, explanation)
                self.assertIn(expected.tactic, explanation)
                self.assertIn(faulty.tactic, explanation)

    def test_list_theorems(self):
        result = run([sys.executable, "prove.py", "--list-theorems"], cwd=prove.ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [line.split("\t") for line in result.stdout.splitlines()],
            [[spec.id, spec.name, spec.output_filename] for spec in THEOREMS.values()],
        )

    def test_cli_check_export_precedence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "成果"
            output.mkdir()
            default = output / get_theorem().output_filename
            alternate = output / get_theorem("mul_assoc").output_filename
            default.touch()
            alternate.touch()
            log = output / "运行记录.json"
            log.write_text(json.dumps({"output_filename": alternate.name}), encoding="utf-8")
            with patch.object(prove, "ROOT", root), patch.object(prove, "project_lock", nullcontext), patch.object(
                prove, "prepare_lean"
            ), patch.object(prove, "verify", return_value={"passed": True, "diagnostic": ""}) as verify, patch("builtins.print"):
                for argv, selected in (
                    (["--check-export"], alternate),
                    (["--check-export", "--theorem", DEFAULT_THEOREM_ID], default),
                ):
                    with patch.object(sys, "argv", ["prove.py", *argv]):
                        self.assertEqual(prove.main(), 0)
                    verify.assert_called_with(selected)
                log.unlink()
                with patch.object(sys, "argv", ["prove.py", "--check-export"]):
                    self.assertEqual(prove.main(), 0)
                verify.assert_called_with(default)


class WebUITests(unittest.TestCase):
    def setUp(self):
        self.opener = build_opener(ProxyHandler({}))
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        output = Path(temp.name)
        artifact = "TransposeProduct.lean"
        (output / artifact).write_bytes((web_ui.OUTPUT / artifact).read_bytes())
        output_patch = patch.object(web_ui, "OUTPUT", output)
        output_patch.start()
        self.addCleanup(output_patch.stop)
        with patch.object(prove, "lake", side_effect=RuntimeError("Lean unavailable")):
            session = web_ui.WorkSession(prove.MODEL)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), web_ui.Handler)
        self.addCleanup(self.server.server_close)
        self.server.session = session
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        host, port = self.server.server_address
        self.base_url = f"http://{host}:{port}"

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())

    def request(self, path, data=None):
        headers = {"Content-Type": "application/json"} if data is not None else {}
        return self.opener.open(Request(self.base_url + path, data=data, headers=headers), timeout=2)

    def assert_http_error(self, path, statuses, data=None):
        with self.assertRaises(HTTPError) as caught:
            with self.request(path, data):
                pass
        with caught.exception as response:
            self.assertIn(response.code, statuses)

    def test_home(self):
        with self.request("/") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get_content_type(), "text/html")
            self.assertIn("矩阵论证明助手", response.read().decode("utf-8"))

    def test_static_assets(self):
        for asset, content_type in (("styles.css", "text/css"), ("app.js", "text/javascript")):
            with self.subTest(asset=asset), self.request(f"/assets/{asset}") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), content_type)
                self.assertTrue(response.read())

    def test_asset_path_traversal_is_rejected(self):
        self.assert_http_error("/assets/../prove.py", (403, 404))

    def test_state(self):
        with self.request("/api/state") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get_content_type(), "application/json")
            state = json.load(response)
        self.assertEqual(state["model"], prove.MODEL)
        self.assertIs(state["running"], False)
        self.assertIn("theorem transposeProduct", state["artifacts"]["lean_code"])
        self.assertIsInstance(state["runs"], list)
        self.assertEqual(state["runs"], state["history"])
        self.assertEqual(state["default_theorem_id"], DEFAULT_THEOREM_ID)
        self.assertEqual([item["id"] for item in state["theorems"]], list(THEOREMS))
        for item in state["theorems"]:
            spec = THEOREMS[item["id"]]
            self.assertEqual(item, {field: getattr(spec, field) for field in web_ui.THEOREM_FIELDS})

    def test_download_lean_artifact(self):
        with self.request("/api/artifact/TransposeProduct.lean") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("theorem transposeProduct", response.read().decode("utf-8"))

    def test_unknown_artifact(self):
        self.assert_http_error("/api/artifact/unknown.txt", (404,))

    def test_invalid_run_json(self):
        self.assert_http_error("/api/run", (400,), data=b"{")
        self.assertIsNone(self.server.session.operation)

    def test_unknown_theorem(self):
        for theorem_id in ("unknown", [], None):
            with self.subTest(theorem=theorem_id):
                self.assert_http_error("/api/run", (400,), data=json.dumps({"theorem_id": theorem_id}).encode())
        self.assertIsNone(self.server.session.operation)

    def test_run_uses_theorem_spec(self):
        spec = get_theorem("mul_assoc")
        with patch.object(self.server.session, "start", return_value="test-run") as start:
            with self.request("/api/run", b'{"theorem_id":"mul_assoc","inject_fault":false}') as response:
                self.assertEqual(response.status, 202)
            start.assert_called_once_with(prove.MODEL, False, spec)

    def test_nondefault_artifact_and_check_export(self):
        spec = get_theorem("mul_assoc")
        path = web_ui.OUTPUT / spec.output_filename
        source = prove.proof_source(prove.Candidate(spec.expected_lemma, spec.expected_order), spec)
        path.write_text(source, encoding="utf-8")
        prove.save_json(web_ui.OUTPUT / "运行记录.json", {
            "theorem_id": spec.id, "output_filename": spec.output_filename,
        })
        with self.request("/api/state") as response:
            state = json.load(response)
        self.assertEqual(state["artifacts"]["lean_code"], source)
        self.assertEqual(state["history"][0]["theorem_id"], spec.id)
        with self.request(f"/api/artifact/{spec.output_filename}") as response:
            self.assertEqual(response.read().decode("utf-8"), source)
        result = {"passed": True, "diagnostic": "", "exit_code": 0, "axioms": []}
        with patch.object(prove, "project_lock", nullcontext), patch.object(
            prove, "prepare_lean"
        ), patch.object(prove, "verify", return_value=result) as verify:
            with self.request("/api/check-export", b"{}") as response:
                self.assertEqual(json.load(response), result)
            verify.assert_called_once_with(path)


if __name__ == "__main__":
    unittest.main()
