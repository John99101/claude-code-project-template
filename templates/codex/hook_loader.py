# The command verifies this file before executing it. EXPECTED and PROJECT_SCOPE
# are prepended by the installer, covered by the same hash.
import hashlib
import json
from pathlib import Path


def verified(folder):
    sources = {}
    for filename, digest in EXPECTED.items():
        path = folder / filename
        try:
            if not path.is_file() or path.resolve() != path:
                raise ValueError
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError
        except (OSError, ValueError, RuntimeError):
            return filename, None
        sources[filename] = data
    return None, sources


# The bootstrap's p is the verified loader path, relative to neither the
# installation machine nor the hook's Python environment.
folder = Path(p).parent
changed, sources = verified(folder)
if changed:
    scope = f'--project "{folder.parent.parent}"' if PROJECT_SCOPE else "--global"
    print(json.dumps({"systemMessage": f"Project Kit guards are off: {changed} changed. From the kit checkout, run "
                                     f"`python3 install.py --tool codex {scope} --update` and re-review in /hooks."}))
else:
    # Execute the bytes we actually verified (no reload or cached bytecode).
    path = str(folder / "lifecycle.py")
    exec(compile(sources["lifecycle.py"], path, "exec"), {
        "__name__": "__main__", "__file__": path,
        "VERIFIED_SOURCES": sources, "PROJECT_SCOPE": PROJECT_SCOPE,
    })
