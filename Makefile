SHELL := /bin/sh
PYTHON ?= python3

# Export values so paths are not interpolated into shell code.
# Defaults and persistent preferences are handled by scripts/latex.py.
export WORK_DIR BUILD_DIR MAIN_TEX ENGINE COMPILER SHELL_ESCAPE DOCKER_IMAGE
.DEFAULT_GOAL := pdf
.NOTPARALLEL:
.PHONY: all pdf example info clean distclean pull nix-shell test

all: pdf

pdf example info clean distclean pull nix-shell:
	@$(PYTHON) scripts/latex.py $@

test:
	@$(PYTHON) -m unittest discover -s tests -v
