"""python -m leakguard.api [--host 127.0.0.1 --port 8000]  (set LEAKGUARD_API_KEY to enable POST /approve)"""
import argparse

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    uvicorn.run("leakguard.api.app:app_from_env", factory=True, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
