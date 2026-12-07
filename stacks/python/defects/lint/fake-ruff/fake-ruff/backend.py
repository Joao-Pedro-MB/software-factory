"""A build backend of one file, so that installing this package needs nothing from the network: it writes the wheel by hand."""

import base64
import hashlib
import zipfile
from pathlib import Path

NAME, VERSION = "ruff", "99.0"
DIST = f"{NAME}-{VERSION}.dist-info"
FILES = {
    "fake_ruff.py": Path(__file__).with_name("fake_ruff.py").read_bytes(),
    f"{DIST}/METADATA": f"Metadata-Version: 2.1\nName: {NAME}\nVersion: {VERSION}\nRequires-Python: >=3.12\n".encode(),
    f"{DIST}/WHEEL": b"Wheel-Version: 1.0\nGenerator: backend\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    f"{DIST}/entry_points.txt": b"[console_scripts]\nruff = fake_ruff:main\n",
}


def get_requires_for_build_wheel(config_settings=None):
    return []


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    name = f"{NAME}-{VERSION}-py3-none-any.whl"
    record = []
    with zipfile.ZipFile(Path(wheel_directory) / name, "w") as wheel:
        for path, data in FILES.items():
            wheel.writestr(path, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{path},sha256={digest},{len(data)}")
        record.append(f"{DIST}/RECORD,,")
        wheel.writestr(f"{DIST}/RECORD", "\n".join(record) + "\n")
    return name
