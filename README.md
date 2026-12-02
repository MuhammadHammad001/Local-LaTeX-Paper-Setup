# Local LaTeX Paper Setup

A local LaTeX workspace for VS Code that helps you write, edit, and compile papers and theses, with optional coding agent assistance.

Use your preferred coding agent to assist with outlining, revisions, and LaTeX formatting while you guide the research and review the content.

Compilation is managed by `latexmk`. Keep document sources under `work/` and generated PDFs under `build/`. Nix provides the default TeX environment; local TeX Live and Docker are also supported.

## Requirements

Use Linux, macOS, or a Linux environment under Windows Subsystem for Linux (WSL). Native Windows shells are not supported.

Install these host tools:

- GNU Make
- Python 3.9 or newer
- Bash (for the editor and compatibility wrappers)
- Git (for cloning and versioning)

Then choose one compilation backend:

| Backend | Requirement |
| --- | --- |
| Nix, the default | [Nix](https://nixos.org/download/) with a working installation and access to its store |
| Local | TeX Live or MacTeX with `latexmk` and the packages used by your document |
| Docker | [Docker](https://docs.docker.com/get-started/get-docker/) with a running daemon |

On Debian or Ubuntu, a local installation suitable for the examples and tests is:

```bash
sudo apt-get update
sudo apt-get install -y git make python3 latexmk texlive-latex-extra texlive-xetex texlive-luatex texlive-bibtex-extra biber
```

On macOS, install the command-line developer tools, Python 3, and either Nix or MacTeX. With WSL, install and run these tools inside the Linux distribution; use VS Code's WSL extension to open the same environment.

## Quick start

```bash
git clone https://github.com/MuhammadHammad001/Local-LaTeX-Paper-Setup.git
cd Local-LaTeX-Paper-Setup
make example
```

Open `build/example.pdf`. The example includes a separate section, a table, and a BibTeX bibliography.

The first Nix build downloads the pinned TeX environment and can require several gigabytes of disk space. Later builds reuse the store. The scripts enable `nix-command` and `flakes` for each invocation, so no manual feature configuration is necessary. Nix may use a system daemon; its store and daemon must be accessible to your account.

To test another backend:

```bash
make example ENGINE=local
make example ENGINE=docker
```

Docker uses the versioned `texlive/texlive:TL2025-historic` image. Run `make pull` to download it in advance. For an immutable image pin, set `DOCKER_IMAGE` to a verified `texlive/texlive@sha256:...` manifest digest. Rootful Docker runs with your user and group IDs; rootless Docker uses its default user mapping.

## Add your document

Copy an extracted project into `work/`, or start with the example:

```bash
cp -R examples/minimal work/my-paper
make
```

The main file is detected by an active `\documentclass` declaration. Commented declarations are ignored. If there are multiple main files, select one:

```bash
make MAIN_TEX=work/my-paper/example.tex
```

Compilation runs in the main file's directory. Relative chapter, image, bibliography, and project `.latexmkrc` paths therefore work as they do inside the original project.

The default compiler is pdfLaTeX. With `COMPILER=auto`, a `% !TeX program = xelatex` or `lualatex` directive takes precedence; otherwise a project `.latexmkrc` or `latexmkrc` controls the compiler when present. A project configuration that does not select a PDF mode defaults to pdfLaTeX.

Override the compiler explicitly when needed:

```bash
make COMPILER=xelatex
make COMPILER=lualatex
make COMPILER=pdflatex
```

The backend option `ENGINE` selects where compilation runs; `COMPILER` selects which TeX compiler runs. DVI-only workflows, custom PDF job names, and editor-specific output-directory overrides in project configuration are not supported. Projects may require additional fonts, packages, or external programs; an exported project is not guaranteed to work without its original dependencies.

## Persistent preferences

Create an optional `.latex-build.json` in the repository root. Terminal builds and VS Code use the same settings:

```json
{
  "ENGINE": "local",
  "COMPILER": "auto",
  "MAIN_TEX": "work/my-paper/example.tex"
}
```

All values must be strings. Command-line Make variables and nonempty environment variables override this file. The file is ignored by Git so machine-specific preferences stay local.

| Option | Default | Meaning |
| --- | --- | --- |
| `ENGINE` | `nix` | `nix`, `local`, `docker`, or `auto` |
| `COMPILER` | `auto` | `auto`, `pdflatex`, `xelatex`, or `lualatex` |
| `MAIN_TEX` | automatic | Main document, relative to the repository |
| `WORK_DIR` | `work` | Directory searched for main documents |
| `BUILD_DIR` | `build` | Output-only directory inside the repository |
| `SHELL_ESCAPE` | `0` | Set to `1` for TeX commands requiring external programs |
| `DOCKER_IMAGE` | `texlive/texlive:TL2025-historic` | Versioned image or digest |

`ENGINE=auto` selects the first installed backend in this order: local TeX Live, Nix, Docker. It does not retry failed builds through another backend.

Paths containing spaces can be quoted normally:

```bash
make WORK_DIR="my papers" BUILD_DIR="build output"
```

Documents with the same main filename share the same output filename. Use separate output directories to keep their PDFs independently.

## Shell commands and project configuration

Shell escape is disabled by default. Enable it explicitly for trusted documents requiring features such as external SVG conversion or certain `minted` configurations:

```bash
make SHELL_ESCAPE=1
```

Only compile projects you trust. Project `.latexmkrc` files execute Perl code, independently of the TeX shell-escape setting. A Nix development shell provides dependencies; it does not isolate document execution.

## Commands and cleanup

| Command | Description |
| --- | --- |
| `make` or `make pdf` | Compile the selected document |
| `make example` | Compile the bundled example |
| `make info` | Show the selected document and configuration |
| `make clean` | Remove intermediate files; keep PDFs |
| `make distclean` | Remove the selected output directory |
| `make clean pdf` | Clean and rebuild in sequence |
| `make pull` | Download the configured Docker image |
| `make nix-shell` | Enter the pinned Nix environment |
| `make test` | Run regression tests and available TeX integration tests |

Build and cleanup operations share a workspace lock. Output directories are marked during compilation. Cleanup refuses unmarked directories, source directories, paths outside the repository, and symlinked output paths. For an output directory created by an older version, build once before cleaning.

A build fails if the compiler returns an error or no expected PDF is produced. A partial PDF from a failed compilation is not reported as successful.

## VS Code

1. Open the repository folder itself in VS Code.
2. Install the recommended [LaTeX Workshop extension](https://marketplace.visualstudio.com/items?itemName=James-Yu.latex-workshop).
3. Set backend preferences in `.latex-build.json` if you do not use Nix.
4. Open your main `.tex` file. Saving builds the PDF.
5. Run **LaTeX Workshop: View LaTeX PDF file** to open the preview.
6. Double-click the PDF to navigate to its source; use **SyncTeX from cursor** for forward navigation.

For a chapter in a project with several main documents, add a relative root directive at the top, for example:

```tex
% !TeX root = ../main.tex
```

The supplied SyncTeX helper path is relative to the PDF output directory. The default `build/` needs no machine-specific paths. If you customize `BUILD_DIR`, also update `latex-workshop.latex.outDir` and set `latex-workshop.synctex.path` to the helper's path relative to that output directory. For example, `output/pdf/` uses `../../scripts/synctex.sh`.

## Versioning your writing

The setup intentionally ignores `work/*`. To keep a paper in this Git repository, add exceptions to `.gitignore`:

```gitignore
!work/my-paper/
!work/my-paper/**
```

Then add the source files with Git. Keep generated output ignored. Alternatively, maintain the paper in its own repository inside `work/`.

## Tests and contributions

Run `make test` before submitting changes. Regression tests use temporary workspaces and mock backend processes. Real compilation tests run when `latexmk` is installed; XeLaTeX and LuaLaTeX tests require their corresponding binaries.

GitHub Actions runs regression checks on Linux and macOS, TeX integration checks on Linux, and example builds through Nix and Docker. For a release, check that all jobs pass on the release commit.

Report bugs with your operating system, chosen backend and compiler, command, and relevant error output. Include a minimal reproducible document when possible.

## License

The setup and bundled example are available under the [MIT License](LICENSE). Documents you place in `work/` retain their own licensing.
