import importlib.util
import json
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "scripts/quality/windows-host-linker.py"
SPEC = importlib.util.spec_from_file_location("windows_host_linker", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def line(linker, output):
    return (
        ' INFO rustc_codegen_ssa::back::link PATH="private" '
        + json.dumps(linker)
        + ' "-OUT:'
        + output
        + '"'
    )


class LinkerTraceTests(unittest.TestCase):
    def test_selects_only_actual_host_command(self):
        linker = r"C:\Program Files\Microsoft Visual Studio\VC\bin\link.exe"
        trace = "\n".join(
            [
                line(r"C:\other\link.exe", "build-script.exe"),
                line(linker, "bun_native_host-a1b2.exe"),
            ]
        )
        self.assertEqual(MODULE.host_linker(trace), linker)

    def test_rejects_missing_relative_or_ambiguous_linker(self):
        for trace in [
            "",
            line("link.exe", "bun_native_host-a1.exe"),
            line(r"C:\tools\wrapper.exe", "bun_native_host-a1.exe")
            + " "
            + json.dumps(r"C:\tools\link.exe"),
            "\n".join(
                [
                    line(r"C:\one\link.exe", "bun_native_host-a1.exe"),
                    line(r"C:\two\link.exe", "bun_native_host-a1.exe"),
                ]
            ),
        ]:
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                MODULE.host_linker(trace)

    def test_lld_is_accepted_only_when_explicitly_selected(self):
        linker = r"C:\Rust\lib\rustlib\x86_64-pc-windows-msvc\bin\rust-lld.exe"
        trace = line(linker, "bun_native_host-a1.exe")
        self.assertEqual(MODULE.host_linker(trace, "rust-lld.exe"), linker)
        with self.assertRaises(ValueError):
            MODULE.host_linker(trace)
        with self.assertRaises(ValueError):
            MODULE.host_linker(trace, "wrapper.exe")


if __name__ == "__main__":
    unittest.main()
