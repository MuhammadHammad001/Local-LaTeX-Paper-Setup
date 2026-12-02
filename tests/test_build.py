"""Regression checks and optional real TeX integration tests."""

import gzip
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("latex_build", REPO / "scripts/latex.py")
latex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(latex)
SIMPLE = "\\documentclass{article}\n\\begin{document}\nRelease test.\n\\end{document}\n"
MOCK = r'''
import json, os, pathlib, sys
args = sys.argv[1:]
tool = pathlib.Path(sys.argv[0]).name
with open(os.environ['TEST_TRACE_PATH'], 'a') as stream:
    stream.write(json.dumps({'tool': tool, 'args': args, 'cwd': os.getcwd()}) + '\n')
if tool == 'docker' and args[0] == 'info':
    print(os.environ.get('TEST_DOCKER_SECURITY', '[]'))
    sys.exit(int(os.environ.get('TEST_DOCKER_STATUS', '0')))
if tool == 'docker':
    os.chdir(args[args.index('-w') + 1])
if tool in ('docker', 'nix'):
    args = args[args.index('latexmk') + 1:]
output = pathlib.Path(next(arg.split('=', 1)[1] for arg in args if arg.startswith('-outdir=')))
source = pathlib.Path(args[-1])
if os.environ.get('TEST_BUILD_OUTPUT', '1') == '1':
    (output / (source.stem + '.pdf')).write_bytes(b'%PDF-1.7\nfixture\n')
sys.exit(int(os.environ.get('TEST_BUILD_STATUS', '0')))
'''


class Workspace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="latex test & '")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        shutil.copytree(REPO / "scripts", self.root / "scripts")
        shutil.copy(REPO / "Makefile", self.root)
        (self.root / "work").mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in latex.DEFAULTS}
        self.env.pop("MAKEFLAGS", None)
        self.env.pop("MAKELEVEL", None)
        self.env.pop("MFLAGS", None)
        self.env["ENGINE"] = "local"
        self.env["TEXMFVAR"] = str(self.root / "tex-cache")
        self.env["TEXMFCONFIG"] = str(self.root / "tex-config")

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def make(self, *args, success=True):
        result = subprocess.run(["make", *args], cwd=self.root, env=self.env,
                                text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result


class RegressionTests(Workspace):
    def setUp(self):
        super().setUp()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("latexmk", "nix", "docker"):
            executable = self.write("bin/" + name, "#!" + sys.executable + "\n" + MOCK)
            executable.chmod(0o755)
        self.env["PATH"] = str(self.bin) + os.pathsep + self.env["PATH"]
        self.env["TEST_TRACE_PATH"] = str(self.root / "trace.jsonl")
        self.source = self.write("work/paper/main.tex", SIMPLE)

    def trace(self):
        return [json.loads(line) for line in (self.root / "trace.jsonl").read_text().splitlines()]

    def test_paths_with_spaces_and_shell_characters(self):
        self.source.unlink()
        self.write("my papers/a & b's.tex", SIMPLE)
        self.make("WORK_DIR=my papers", "BUILD_DIR=build output")
        self.assertTrue((self.root / "build output/a & b's.pdf").exists())
        self.assertEqual(self.trace()[-1]["cwd"], str(self.root / "my papers"))

    def test_error_with_pdf_is_failure(self):
        self.env["TEST_BUILD_STATUS"] = "12"
        result = self.make(success=False)
        self.assertNotIn("PDF ready", result.stdout)
        self.assertIn("exit 12", result.stderr)

    def test_missing_pdf_is_failure(self):
        self.env["TEST_BUILD_OUTPUT"] = "0"
        self.make(success=False)

    def test_stale_pdf_cannot_hide_failure(self):
        self.make()
        self.env["TEST_BUILD_OUTPUT"] = "0"
        self.env["TEST_BUILD_STATUS"] = "12"
        self.make(success=False)
        self.assertFalse((self.root / "build/main.pdf").exists())

    def test_clean_and_build(self):
        self.make("clean", "pdf")
        self.assertTrue((self.root / "build/main.pdf").exists())

    def test_distclean_only_removes_requested_directory(self):
        self.write("build/keep.txt", "Keep this directory.")
        self.write("output/keep.txt", "Keep this directory too.")
        self.make("BUILD_DIR=build output")
        self.make("distclean", "BUILD_DIR=build output")
        self.assertFalse((self.root / "build output").exists())
        self.assertTrue((self.root / "build/keep.txt").exists())
        self.assertTrue((self.root / "output/keep.txt").exists())

    def test_clean_removes_nested_auxiliary_files_but_keeps_pdf(self):
        self.make("BUILD_DIR=build output")
        self.write("build output/chapters/intro.aux", "auxiliary data")
        self.write("build output/notes.txt", "Keep")
        self.make("clean", "BUILD_DIR=build output")
        self.assertFalse((self.root / "build output/chapters/intro.aux").exists())
        self.assertTrue((self.root / "build output/main.pdf").exists())
        self.assertTrue((self.root / "build output/notes.txt").exists())

    def test_cleanup_rejects_sources_workspace_and_outside_paths(self):
        for directory in (".", "work", "scripts", "examples", "../outside"):
            with self.subTest(directory=directory):
                self.make("distclean", "BUILD_DIR=" + directory, success=False)
        self.assertTrue(self.source.exists())

    def test_cleanup_rejects_unmarked_directory(self):
        self.write("unrelated/keep.txt", "Keep")
        self.make("distclean", "BUILD_DIR=unrelated", success=False)
        self.assertTrue((self.root / "unrelated/keep.txt").exists())

    def test_output_symlink_is_rejected(self):
        (self.root / "build").symlink_to(self.root / "work", target_is_directory=True)
        self.make(success=False)
        self.assertTrue(self.source.exists())

    def test_source_in_output_is_rejected(self):
        self.write("build/keep.tex", SIMPLE)
        self.make(success=False)

    def test_comments_do_not_create_false_main_files(self):
        self.write("work/paper/chapter.tex", "% \\documentclass{article}\nBody.\n")
        self.make()

    def test_multiple_main_files_need_explicit_selection(self):
        self.write("work/other/main.tex", SIMPLE)
        self.make(success=False)
        self.make("MAIN_TEX=work/other/main.tex")

    def test_missing_project_info_fails(self):
        self.source.unlink()
        result = self.make("info", success=False)
        self.assertIn("make example", result.stderr)

    def test_info_handles_spaces_in_filename(self):
        self.source.rename(self.source.with_name("my paper.tex"))
        result = self.make("info")
        self.assertIn("build/my paper.pdf", result.stdout)

    def test_shell_escape_is_opt_in(self):
        self.make()
        self.assertIn("-no-shell-escape", self.trace()[-1]["args"])
        self.make("SHELL_ESCAPE=1")
        self.assertIn("-shell-escape", self.trace()[-1]["args"])
        self.make("SHELL_ESCAPE=yes", success=False)

    def test_compiler_directive_and_explicit_override(self):
        self.source.write_text("% !TeX program = xelatex\n" + SIMPLE)
        self.make()
        self.assertIn("-xelatex", self.trace()[-1]["args"])
        self.make("COMPILER=lualatex")
        self.assertIn("-lualatex", self.trace()[-1]["args"])

    def test_project_config_is_not_overridden_by_pdflatex(self):
        self.write("work/paper/.latexmkrc", "$pdf_mode = 5;\n")
        self.make()
        self.assertNotIn("-pdf", self.trace()[-1]["args"])

    def test_persistent_settings_and_environment_override(self):
        self.write(".latex-build.json", json.dumps({"COMPILER": "xelatex"}))
        self.make()
        self.assertIn("-xelatex", self.trace()[-1]["args"])
        self.make("COMPILER=pdflatex")
        self.assertIn("-pdf", self.trace()[-1]["args"])

    def test_invalid_options_fail_clearly(self):
        for option in ("COMPILER=invalid", "ENGINE=invalid"):
            with self.subTest(option=option):
                self.make(option, success=False)

    def test_nix_features_are_enabled_in_command(self):
        self.make("ENGINE=nix")
        self.assertIn("nix-command flakes", self.trace()[-1]["args"])

    def test_docker_paths_and_user_mapping(self):
        self.make("ENGINE=docker")
        call = self.trace()[-1]["args"]
        self.assertIn(f"{self.root}:{self.root}", call)
        self.assertIn("--user", call)
        self.env["TEST_DOCKER_SECURITY"] = '["name=rootless"]'
        self.make("ENGINE=docker")
        self.assertNotIn("--user", self.trace()[-1]["args"])

    def test_unavailable_docker_does_not_remove_existing_pdf(self):
        self.make()
        self.env["TEST_DOCKER_STATUS"] = "1"
        self.make("ENGINE=docker", success=False)
        self.assertTrue((self.root / "build/main.pdf").exists())

    def test_editor_chapter_root_directive(self):
        self.write("work/other/main.tex", SIMPLE)
        child = self.write("work/paper/chapters/intro.tex", "% !TeX root = ../main.tex\nChapter.\n")
        result = subprocess.run(["bash", str(self.root / "scripts/latex-build.sh"), str(self.root), str(child)],
                                env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.trace()[-1]["cwd"], str(self.source.parent))

    def test_synctex_paths_are_absolute_and_preserve_special_characters(self):
        path = self.root / "navigation.synctex.gz"
        with gzip.open(path, "wt") as stream:
            stream.write("SyncTeX Version:1\nInput:1:./main.tex\nInput:2:chapters/intro.tex\n")
        latex.normalize_synctex(path, self.source.parent)
        with gzip.open(path, "rt") as stream:
            content = stream.read()
        self.assertIn("Input:1:" + str(self.source), content)
        self.assertIn("Input:2:" + str(self.source.parent / "chapters/intro.tex"), content)


@unittest.skipUnless(shutil.which("latexmk"), "Install TeX Live/latexmk to run integration tests.")
class TeXIntegrationTests(Workspace):
    def test_nested_document_bibliography_and_synctex(self):
        shutil.copytree(REPO / "examples/minimal", self.root / "work/paper")
        self.make()
        self.assertTrue((self.root / "build/example.pdf").is_file())
        self.assertIn("Knuth", (self.root / "build/example.bbl").read_text())
        log = (self.root / "build/example.log").read_text()
        self.assertNotIn("undefined", log)
        with gzip.open(self.root / "build/example.synctex.gz", "rt") as stream:
            self.assertIn(str(self.root / "work/paper/example.tex"), stream.read())

    def test_real_latex_error_returns_failure(self):
        self.write("work/paper/main.tex", SIMPLE.replace("Release test.", r"\InvalidReleaseCommand"))
        result = self.make(success=False)
        self.assertNotIn("PDF ready", result.stdout)

    def test_nested_include(self):
        self.write("work/paper/main.tex", SIMPLE.replace("Release test.", r"\include{chapters/introduction}"))
        self.write("work/paper/chapters/introduction.tex", "A nested chapter.\n")
        self.make()
        self.assertTrue((self.root / "build/chapters/introduction.aux").exists())

    def test_project_config_without_compiler_still_produces_pdf(self):
        self.write("work/paper/main.tex", SIMPLE)
        self.write("work/paper/.latexmkrc", "$max_repeat = 6;\n")
        self.make()
        self.assertTrue((self.root / "build/main.pdf").exists())

    @unittest.skipUnless(shutil.which("biber"), "Biber is not installed.")
    def test_biber_project_relative_bibliography(self):
        source = SIMPLE.replace(r"\begin{document}", r"\usepackage{biblatex}\addbibresource{references.bib}" + "\n" + r"\begin{document}")
        source = source.replace("Release test.", r"Reference~\cite{knuth1984}.\printbibliography")
        self.write("work/paper/main.tex", source)
        shutil.copy(REPO / "examples/minimal/references.bib", self.root / "work/paper/references.bib")
        self.make()
        self.assertIn("Knuth", (self.root / "build/main.bbl").read_text())
        self.assertNotIn("undefined", (self.root / "build/main.log").read_text())

    def test_real_shell_escape_default_and_opt_in(self):
        self.write("work/paper/main.tex", SIMPLE.replace("Release test.", r"\immediate\write18{touch shell-marker} Release test."))
        self.make()
        self.assertFalse((self.root / "work/paper/shell-marker").exists())
        self.make("SHELL_ESCAPE=1")
        self.assertTrue((self.root / "work/paper/shell-marker").exists())

    @unittest.skipUnless(shutil.which("xelatex"), "XeLaTeX is not installed.")
    def test_project_xelatex_configuration(self):
        self.write("work/paper/main.tex", SIMPLE.replace(r"\begin{document}", r"\usepackage{fontspec}" + "\n" + r"\begin{document}"))
        self.write("work/paper/.latexmkrc", "$pdf_mode = 5;\n")
        self.make()
        self.assertIn("XeTeX", (self.root / "build/main.log").read_text())

    @unittest.skipUnless(shutil.which("lualatex"), "LuaLaTeX is not installed.")
    def test_explicit_lualatex(self):
        self.write("work/paper/main.tex", SIMPLE)
        self.make("COMPILER=lualatex")
        self.assertIn("Lua", (self.root / "build/main.log").read_text())


if __name__ == "__main__":
    unittest.main()
