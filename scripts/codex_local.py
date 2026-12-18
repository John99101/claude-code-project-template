"""Reversible local Git metadata for the Codex installer."""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path


def git_output(base, *args):
    try:
        executable = shutil.which('git')
        if executable is None:
            return None
        executable = Path(executable).resolve()
        if base in executable.parents:
            return None
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env['NoDefaultCurrentDirectoryInExePath'] = '1'
        result = subprocess.run([str(executable), *args], cwd=base, capture_output=True,
                                text=True, timeout=5, env=env)
        return result.stdout.rstrip('\r\n') if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def git_path(base, value):
    path = Path(value)
    return Path(os.path.abspath(path if path.is_absolute() else base / path))


def local_file(path):
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError(f'Cannot use redirected or non-regular local file: {path}')
    return path


def exclude_plan(base, record, action):
    """Plan a one-line edit without touching .gitignore or pre-existing entries."""
    name = git_output(base, 'rev-parse', '--git-path', 'info/exclude')
    prefix = git_output(base, 'rev-parse', '--show-prefix')
    if not name or prefix is None:
        return None, None
    path = local_file(git_path(base, name))
    present = path.exists()
    raw = path.read_bytes() if present else b''
    prefix = ''.join('\\' + ch if ch in '\\*?[] ' else ch for ch in prefix)
    if '\n' in prefix or '\r' in prefix:
        raise ValueError('Cannot write a multi-line Git exclude pattern')
    line = ('/' + prefix + '.codex/cct/checks.local.json').encode('utf-8')
    matched = [part for part in raw.splitlines(keepends=True)
               if part.rstrip(b'\r\n') == line]
    if action == 'uninstall':
        if not isinstance(record, dict) or record.get('line') != line.decode():
            return None, None
        if len(matched) != 1:
            return None, None  # The user removed or duplicated the line.
        lines = raw.splitlines(keepends=True)
        lines.remove(matched[0])
        updated = b''.join(lines)
        if record.get('separator'):
            for ending in (b'\r\n', b'\n'):
                if updated.endswith(ending) and fingerprint(updated[:-len(ending)]) == record.get('before'):
                    updated = updated[:-len(ending)]
                    break
        if not record.get('had_file') and not updated:
            return (path, None), None
        return (path, updated), None
    if isinstance(record, dict):
        return None, record  # Retain the owner's later change, even removal.
    if matched or line[1:] in raw.splitlines():
        return None, None
    ending = b'\r\n' if b'\r\n' in raw else b'\n'
    separator = bool(raw and not raw.endswith(b'\n'))
    updated = raw + (ending if separator else b'') + line + ending
    return (path, updated), {'line': line.decode(), 'had_file': present,
                             'separator': separator, 'before': fingerprint(raw)}


def backup_path(base, project, fallback):
    if project:
        directory = git_output(base, 'rev-parse', '--git-dir')
        if directory:
            prefix = git_output(base, 'rev-parse', '--show-prefix') or ''
            tag = fingerprint(prefix.encode('utf-8'))[:12]
            return local_file(git_path(base, directory) / f'cct-codex-hooks-{tag}.local')
    return local_file(fallback)
