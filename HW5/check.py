import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def main():
    spin = os.environ.get("SPIN", "spin")
    source = Path(__file__).with_name("peterson.pml")
    with tempfile.TemporaryDirectory() as work:
        def run(*args):
            result = subprocess.run(args, cwd=work, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stdout)
            return result.stdout

        shutil.copy(source, work)
        print(run(spin, "-V").strip())
        print(run(spin, "-a", source.name))
        pan = Path(work) / ("pan.exe" if os.name == "nt" else "pan")
        print(run("gcc", "-O2", "-DNOREDUCE", "-o", pan, "pan.c"))
        for claim in ("mutex", "ownership", "turn_owner", "response0", "response1"):
            for fair in ([False, True] if claim.startswith("response") else [False]):
                flags = ["-f"] if fair else []
                log = run(pan, "-a", "-m10000", "-w18", "-N", claim, *flags)
                print(claim, "fair" if fair else "unrestricted")
                print(log)
                errors = re.search(r"errors:\s*(\d+)", log)
                if not errors or "max search depth too small" in log or "out of memory" in log:
                    raise RuntimeError(log)
                violated = int(errors[1]) > 0
                if violated:
                    print(run(spin, "-t", "-p", "-g", source.name))
                expected = claim == "turn_owner" or (claim.startswith("response") and not fair)
                if violated != expected:
                    raise RuntimeError(f"Unexpected result for {claim}, fair={fair}")


if __name__ == "__main__":
    main()
