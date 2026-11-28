"""Check clean start/stop: start the engine, answer once, shut down, verify GPU memory is released."""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.llm import VisionLLM  # noqa: E402


def gpu_used_mib() -> int:
    return int(subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]).split()[0])


async def main() -> None:
    before = gpu_used_mib()
    t0 = time.perf_counter()
    llm = VisionLLM()
    llm.start()
    t_start = time.perf_counter() - t0
    ans, tm = await llm.answer("Say hello in Traditional Chinese.")
    during = gpu_used_mib()
    t1 = time.perf_counter()
    llm.shutdown()
    t_stop = time.perf_counter() - t1
    await asyncio.sleep(2)
    after = gpu_used_mib()
    print(f"RESULT start={t_start:.1f}s stop={t_stop:.1f}s answer={ans!r} "
          f"gpu MiB before={before} during={during} after={after}")


if __name__ == "__main__":
    asyncio.run(main())
