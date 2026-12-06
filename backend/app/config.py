import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    key: str = field(repr=False)
    data_dir: Path
    frontend_dir: Path
    origins: tuple[str, ...] = (
        "http://localhost:8000", "http://127.0.0.1:8000",
        "http://localhost:5173", "http://127.0.0.1:5173",
    )

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env")
        return cls(
            key=os.getenv("RELEASERELAY_SECRET_KEY", ""),
            data_dir=Path(os.getenv("RELEASERELAY_DATA_DIR", str(ROOT / "data"))).resolve(),
            frontend_dir=Path(os.getenv("RELEASERELAY_FRONTEND_DIR", str(ROOT / "frontend/dist"))).resolve(),
        )
