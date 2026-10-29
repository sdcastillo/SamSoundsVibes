"""Ship presets/ and irs/ inside the installed package."""

from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
DATA_PKG = "samsoundsvibes_data"


class BuildPy(build_py):
    def run(self):
        super().run()
        dest = Path(self.build_lib) / DATA_PKG
        dest.mkdir(parents=True, exist_ok=True)
        init_src = ROOT / DATA_PKG / "__init__.py"
        init_dest = dest / "__init__.py"
        if init_src.is_file():
            shutil.copy2(init_src, init_dest)
        elif not init_dest.is_file():
            init_dest.write_text('"""Installed SamSoundsVibes data."""\n', encoding="utf-8")
        for folder in ("presets", "irs"):
            source = ROOT / folder
            target = dest / folder
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
        backup = ROOT / "POD Go Backup 2023-Nov-08.pgb"
        if backup.is_file():
            shutil.copy2(backup, dest / backup.name)
        site = ROOT / "site"
        if site.is_dir():
            target = dest / "site"
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(site, target)


setup(cmdclass={"build_py": BuildPy})
