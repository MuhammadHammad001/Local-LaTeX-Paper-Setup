#!/usr/bin/env python3
"""Portable build entry points for the local LaTeX workspace (Python 3.9+)."""

import argparse
from contextlib import contextmanager
import fcntl
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


DEFAULTS = {
    "WORK_DIR": "work",
    "BUILD_DIR": "build",
    "MAIN_TEX": "",
    "ENGINE": "nix",
    "COMPILER": "auto",
    "SHELL_ESCAPE": "0",
    "DOCKER_IMAGE": "texlive/texlive:TL2025-historic",
}
NIX = ["nix", "--extra-experimental-features", "nix-command flakes", "develop"]
MARKER = ".latex-build-dir"
ARTIFACTS = {
    ".aux", ".bbl", ".blg", ".fdb_latexmk", ".fls", ".log", ".out",
    ".toc", ".lof", ".lot", ".bcf", ".xdv", ".dvi", ".nav", ".snm",
    ".vrb", ".w18", ".synctex.gz", ".run.xml",
}


class BuildError(Exception):
    pass


def require(command):
    if not shutil.which(command):
        raise BuildError(f"Required command not found: {command}. See README.md for installation.")


def settings(root):
    config = {}
    path = root / ".latex-build.json"
    if path.exists():
        config = json.loads(path.read_text())
        if not isinstance(config, dict) or set(config) - set(DEFAULTS):
            raise BuildError(".latex-build.json must contain only the documented build options.")
        if any(not isinstance(value, str) for value in config.values()):
            raise BuildError("Values in .latex-build.json must be strings.")
    return {key: os.environ.get(key) or config.get(key, value) for key, value in DEFAULTS.items()}


def within(path, parent):
    return path == parent or parent in path.parents


def project_path(root, value):
    path = (root / value).resolve()
    if not within(path, root):
        raise BuildError(f"Path is outside the workspace: {value}")
    return path


def uncomment(text):
    # A percent sign starts a comment unless preceded by an odd number of backslashes.
    return re.sub(r"(?<!\\)((?:\\\\)*)%[^\n]*", r"\1", text)


def is_main(path):
    return bool(re.search(r"\\documentclass\s*(?:\[|\{)", uncomment(path.read_text())))


def find_main(root, work):
    directory = project_path(root, work)
    if not directory.is_dir():
        raise BuildError(f"Work directory not found: {work}")
    matches = [p for p in sorted(directory.rglob("*.tex")) if is_main(p)]
    if not matches:
        raise BuildError(f"No main .tex file found under {work}. Add a project or run 'make example'.")
    if len(matches) > 1:
        choices = "\n".join(f"  {p.relative_to(root)}" for p in matches)
        raise BuildError(f"Multiple main .tex files found:\n{choices}\nSet MAIN_TEX explicitly.")
    return project_path(root, matches[0])


def main_file(root, config, argument=None):
    selected = config["MAIN_TEX"] or argument
    if selected:
        path = project_path(root, selected)
        if not path.is_file():
            raise BuildError(f"TeX file not found: {selected}")
        if is_main(path):
            return path
        match = re.search(r"(?im)^\s*%\s*!\s*tex\s+root\s*=\s*(.+?)\s*$", path.read_text())
        if match:
            target = project_path(root, path.parent / match[1])
            if target.is_file() and is_main(target):
                return target
            raise BuildError(f"Invalid TeX root directive in {selected}")
        if config["MAIN_TEX"]:
            raise BuildError("MAIN_TEX must name a file with an active \\documentclass declaration.")
    return find_main(root, config["WORK_DIR"])


def output_dir(root, config):
    raw = root / config["BUILD_DIR"]
    output = project_path(root, raw)
    protected = [root / name for name in (".git", ".vscode", "scripts", "tests", "examples")]
    protected.append(project_path(root, config["WORK_DIR"]))
    if output == root or any(within(output, p) or within(p, output) for p in protected):
        raise BuildError("BUILD_DIR must be separate from the workspace root and source directories.")
    for path in [raw, *raw.parents]:
        if path == root:
            break
        if path.is_symlink():
            raise BuildError("BUILD_DIR must not contain symlinks.")
    if output.exists() and any(p.suffix in {".tex", ".bib", ".sty", ".cls"} for p in output.rglob("*")):
        raise BuildError("BUILD_DIR contains source files; choose an output-only directory.")
    return output


@contextmanager
def workspace_lock(root):
    # Keep the lock outside the output directory so clean and build share the same inode.
    with (root / ".latex-build.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def backend(config):
    engine = config["ENGINE"]
    if engine == "auto":
        engine = next((name for name, binary in (("local", "latexmk"), ("nix", "nix"), ("docker", "docker"))
                       if shutil.which(binary)), "")
    if engine not in {"local", "nix", "docker"}:
        raise BuildError("ENGINE must be nix, local, docker, or auto (with an installed backend).")
    require({"local": "latexmk", "nix": "nix", "docker": "docker"}[engine])
    return engine


def compiler_args(config, source):
    compiler = config["COMPILER"]
    if compiler == "auto":
        directive = re.search(r"(?im)^\s*%\s*!\s*tex\s+program\s*=\s*(\S+)", source.read_text())
        if directive:
            compiler = directive[1].lower()
        elif any((source.parent / name).exists() for name in ("latexmkrc", ".latexmkrc")):
            return ["-e", "$pdf_mode ||= 1;"]
        else:
            compiler = "pdflatex"
    choices = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}
    if compiler not in choices:
        raise BuildError("COMPILER must be auto, pdflatex, xelatex, or lualatex.")
    return [choices[compiler]]


def docker_prefix(root, config, cwd):
    require("docker")
    probe = subprocess.run(["docker", "info", "--format", "{{json .SecurityOptions}}"],
                           capture_output=True, text=True)
    if probe.returncode:
        raise BuildError("Docker daemon is not reachable. Start Docker or use ENGINE=nix/local.")
    user = [] if "rootless" in probe.stdout else ["--user", f"{os.getuid()}:{os.getgid()}"]
    # Matching mount paths keep PDF source navigation valid on the host.
    return ["docker", "run", "--rm", *user, "-v", f"{root}:{root}", "-w", str(cwd),
            "-e", "TEXMFVAR=/tmp/texmf-var", "-e", "TEXMFCONFIG=/tmp/texmf-config",
            "-e", "XDG_CACHE_HOME=/tmp/cache", config["DOCKER_IMAGE"]]


def normalize_synctex(path, source_dir):
    if not path.exists():
        return
    with gzip.open(path, "rt", errors="surrogateescape") as stream:
        content = stream.read()

    def normalize(match):
        filename = Path(match[2])
        if not filename.is_absolute():
            filename = source_dir / filename
        return match[1] + str(filename.resolve())

    content = re.sub(r"(?m)^(Input:\d+:)(.+)$", normalize, content)
    temporary = path.with_name(path.name + ".tmp")
    with gzip.open(temporary, "wt", errors="surrogateescape") as stream:
        stream.write(content)
    temporary.replace(path)


def build(root, config, argument=None):
    source = main_file(root, config, argument)
    output = output_dir(root, config)
    if within(source, output):
        raise BuildError("The source file must not be inside BUILD_DIR.")
    engine = backend(config)
    if config["SHELL_ESCAPE"] not in {"0", "1"}:
        raise BuildError("SHELL_ESCAPE must be 0 or 1.")
    args = ["latexmk", *compiler_args(config, source),
            "-shell-escape" if config["SHELL_ESCAPE"] == "1" else "-no-shell-escape",
            "-synctex=1", "-interaction=nonstopmode", "-halt-on-error",
            f"-outdir={output}", "./" + source.name]
    prefix = []
    if engine == "nix":
        prefix = [*NIX, str(root), "--command"]
    elif engine == "docker":
        prefix = docker_prefix(root, config, source.parent)
    with workspace_lock(root):
        output.mkdir(parents=True, exist_ok=True)
        (output / MARKER).write_text("Generated LaTeX output directory.\n")
        pdf = output / (source.stem + ".pdf")
        pdf.unlink(missing_ok=True)
        result = subprocess.run([*prefix, *args], cwd=source.parent)
        if result.returncode:
            raise BuildError(f"Compilation failed (exit {result.returncode}). Check {output / (source.stem + '.log')}.")
        if not pdf.is_file():
            raise BuildError(f"Compilation did not produce the expected PDF: {pdf}")
        normalize_synctex(output / (source.stem + ".synctex.gz"), source.parent)
        print(f"PDF ready: {pdf.relative_to(root)}")


def clean(root, config, remove_all=False):
    with workspace_lock(root):
        output = output_dir(root, config)
        if not output.exists():
            return
        if not (output / MARKER).is_file():
            raise BuildError("Refusing to clean an unmarked directory. Build once to mark its output directory.")
        if remove_all:
            shutil.rmtree(output)
        else:
            for path in sorted(output.rglob("*"), reverse=True):
                if path.is_symlink():
                    continue
                if path.is_file() and any(path.name.endswith(suffix) for suffix in ARTIFACTS):
                    path.unlink()
                elif path.is_dir() and path.name.startswith("_minted-"):
                    shutil.rmtree(path)


def synctex(root, config, args):
    if shutil.which("synctex"):
        return subprocess.call(["synctex", *args])
    engine = backend(config)
    if engine == "nix":
        return subprocess.call([*NIX, str(root), "--command", "synctex", *args])
    if engine == "docker":
        return subprocess.call([*docker_prefix(root, config, root), "synctex", *args])
    raise BuildError("The local TeX installation must provide synctex for PDF navigation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("command", choices=["pdf", "example", "info", "find-main", "clean", "distclean", "pull", "nix-shell", "synctex"])
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    root = options.workspace.resolve()
    try:
        config = settings(root)
        command = options.command
        if command == "pdf":
            build(root, config, options.arguments[0] if options.arguments else None)
        elif command == "example":
            build(root, {**config, "MAIN_TEX": "examples/minimal/example.tex"})
        elif command == "find-main":
            print(find_main(root, options.arguments[0] if options.arguments else config["WORK_DIR"]).relative_to(root))
        elif command == "info":
            source = main_file(root, config)
            for key, value in config.items():
                print(f"{key:12} = {source.relative_to(root) if key == 'MAIN_TEX' else value}")
            print(f"OUTPUT_PDF   = {(output_dir(root, config) / (source.stem + '.pdf')).relative_to(root)}")
        elif command in {"clean", "distclean"}:
            clean(root, config, command == "distclean")
        elif command == "pull":
            require("docker")
            return subprocess.call(["docker", "pull", config["DOCKER_IMAGE"]], cwd=root)
        elif command == "nix-shell":
            require("nix")
            return subprocess.call([*NIX, str(root)], cwd=root)
        elif command == "synctex":
            return synctex(root, config, options.arguments)
    except (BuildError, OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
