"""Независимая проверка Python по общим примерам M1.1."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from grpc_tools import protoc


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SCHEMA_FILE = ROOT / "qbit/ops/pipeline/v1/pipeline.proto"


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        generated = Path(directory.name)
        status = protoc.main(
            ["protoc", f"-I{ROOT}", f"--python_out={generated}", str(SCHEMA_FILE)]
        )
        if status:
            raise RuntimeError(f"protoc exited with status {status}")
        sys.path.insert(0, str(generated))
        cls.addClassCleanup(sys.path.remove, str(generated))

        import pipeline_ir

        cls.ir = pipeline_ir
        cls.manifest = json.loads((FIXTURES / "cases.json").read_bytes())
        cls.limits = cls.ir.Limits(**cls.manifest["limits"])

    def test_valid(self):
        for case in self.manifest["valid"]:
            with self.subTest(case=case["name"]):
                source = (FIXTURES / case["input"]).read_bytes()
                expected = (FIXTURES / case["canonical"]).read_bytes()
                result = self.ir.canonicalize(source, self.limits)
                self.assertEqual(result.schema, "qbit.ops.pipeline.v1")
                self.assertEqual(result.bytes, expected)
                self.assertEqual(result.sha256, case["sha256"])
                self.assertEqual(self.ir.canonicalize(result.bytes, self.limits), result)

    def test_invalid(self):
        for case in self.manifest["invalid"]:
            with self.subTest(case=case["name"]):
                source = (FIXTURES / case["input"]).read_bytes()
                with self.assertRaises(self.ir.ValidationError) as caught:
                    self.ir.canonicalize(source, self.limits)
                error = caught.exception
                self.assertEqual(error.code, case["code"])
                self.assertEqual(error.path, case["path"])
                self.assertEqual(error.step_id, case.get("step_id"))
                self.assertEqual(error.port, case.get("port"))
                self.assertFalse(hasattr(error, "sha256"))
                for marker in ("SECRET_COMMAND", "SECRET_PARAMETER"):
                    self.assertNotIn(marker, f"{error} {error!r}")


if __name__ == "__main__":
    unittest.main()
