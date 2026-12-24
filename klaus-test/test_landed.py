"""Runs landed.py (same folder) inside try.yml, which cannot upload an artifact: both files are printed in the log, gzip and base64."""
import os, pathlib, runpy
os.environ["LANDED_PRINT"] = "1"
runpy.run_path(str(pathlib.Path(__file__).resolve().parent / "landed.py"), run_name="__main__")
