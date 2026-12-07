"""Build the demo snapshot the hosted app unpacks on first start.

Runs the full demo build (synthetic data at the demo scale, load, models, alert checks) in a
temporary folder, then packs it into demo/compound_intelligence_demo.tar.gz with a manifest.
Takes about three minutes. Run it again after changing the data generator, the database
format or the pinned library versions, and commit the new file.

    python scripts/build_demo_snapshot.py            # seed 42, scale 20
    python scripts/build_demo_snapshot.py --scale 5  # smaller and quicker (risk model off)

Everything in the snapshot is synthetic. No credentials or company data are involved.
"""
import argparse
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.db import snapshot  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--scale", type=int, default=20)
    ap.add_argument("--out", type=Path, default=snapshot.SNAPSHOT)
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="ci-snapshot-") as tmp:
        storage = Path(tmp) / "storage"
        env = dict(os.environ, CI_STORAGE_DIR=str(storage))
        env.pop("CI_DATABASE_URL", None)
        print(f"Building the demo (seed {args.seed}, scale {args.scale}) in a temporary "
              "folder…")
        subprocess.run([sys.executable, str(ROOT / "scripts" / "reset_demo.py"),
                        "--seed", str(args.seed), "--scale", str(args.scale),
                        "--dir", str(storage / "demo_data")], check=True, env=env)
        shutil.rmtree(storage / "demo_data", ignore_errors=True)   # CSVs are in raw_files
        con = sqlite3.connect(storage / snapshot.DB_NAME)
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                  ("clean_production_batches", "clean_lab_tests", "alerts",
                   "model_registry")}
        con.close()
        import numpy
        import pandas
        import sklearn
        info = {"app": config.APP_NAME, "app_version": config.APP_VERSION,
                "seed": args.seed, "scale": args.scale,
                "built_at": datetime.now().replace(microsecond=0).isoformat(),
                "python": platform.python_version(), "scikit_learn": sklearn.__version__,
                "numpy": numpy.__version__, "pandas": pandas.__version__, "counts": counts}
        manifest = snapshot.pack(storage, args.out, info)
    size = args.out.stat().st_size / 1e6
    print(f"Wrote {args.out.relative_to(ROOT)} ({size:.1f} MB): "
          f"{manifest['counts']['clean_production_batches']:,} batches, "
          f"{manifest['counts']['alerts']} alerts, "
          f"{manifest['counts']['model_registry']} models.")


if __name__ == "__main__":
    main()
