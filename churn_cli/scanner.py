# scanner.py
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

IGNORE = {'node_modules', '.git', 'dist', 'build', '__pycache__', '.env', 'venv', 'churn-env', '.next'}

SOURCE_SUFFIXES = (
    '.py', '.js', '.ts', '.tsx', '.jsx', '.java', '.go',
    '.c', '.h', '.cc', '.cpp', '.cxx', '.hh', '.hpp', '.hxx',
    '.rs', '.cs', '.rb', '.php', '.env.example',
)

GITHUB_URL_RE = re.compile(r'^https?://(www\.)?github\.com/[^/\s]+/[^/\s]+/?(\.git)?/?$')


def is_github_url(path: str) -> bool:
    """True if the given project_path looks like a GitHub repo URL rather than a local path."""
    return bool(GITHUB_URL_RE.match(path.strip()))


def _build_clone_url(url: str, token: str | None) -> str:
    url = url.strip().rstrip('/')
    if not url.endswith('.git'):
        url += '.git'
    if token:
        # https://<token>@github.com/owner/repo.git — lets private repos clone too
        return url.replace('https://', f'https://{token}@', 1)
    return url


def clone_repo(url: str, token: str | None = None) -> str:
    """Shallow-clones a GitHub repo into a fresh temp dir and returns its path.
    Raises RuntimeError on failure. Caller must clean up with cleanup_clone()."""
    temp_dir = tempfile.mkdtemp(prefix="churn-clone-")
    clone_url = _build_clone_url(url, token)
    result = subprocess.run(
        ['git', 'clone', '--depth', '1', clone_url, temp_dir],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        shutil.rmtree(temp_dir, ignore_errors=True)
        err = result.stderr.strip()
        if token:
            err = err.replace(token, '***')  # never leak the token in error output
        raise RuntimeError(err or "unknown git error")
    return temp_dir


def cleanup_clone(temp_dir: str):
    """Deletes a directory created by clone_repo(). Safe to call even if it's already gone."""
    shutil.rmtree(temp_dir, ignore_errors=True)



def is_safe_project_file(path: str, project_root: str) -> bool:
    """Only read regular files resolving inside the root; skip symlinked files."""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        root = os.path.realpath(project_root)
        resolved = os.path.realpath(path)
        return os.path.commonpath((root, resolved)) == root
    except (OSError, ValueError):
        # Different drives on Windows or inaccessible paths are not trusted.
        return False


def get_git_important_files(project_path: str) -> list[str]:
    try:
        result = subprocess.run(
            ['git', 'log', '--stat', '--pretty=format:', '-20'],
            cwd=project_path,
            capture_output=True,
            text=True
        )
        files = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if line and '|' in line:
                filename = line.split('|')[0].strip()
                full_path = os.path.join(project_path, filename.replace('/', os.sep))
                if is_safe_project_file(full_path, project_path):
                    files.append(full_path)
        return list(dict.fromkeys(files))  # deduplicate
    except:
        return []

def scan(project_path: str, extra_ignore: set = None) -> list[str]:
    # Bare folder names match at any depth. Multi-part paths start at the project root.
    entries = {Path(entry.replace('\\', '/')) for entry in extra_ignore or ()}
    names = IGNORE | {entry.name for entry in entries if len(entry.parts) == 1}
    paths = {entry for entry in entries if len(entry.parts) > 1}

    def ignored(directory: Path) -> bool:
        return directory.name in names or directory in paths

    # Git supplies files independently of os.walk, including files under pruned folders.
    git_files = sorted(
        file for file in get_git_important_files(project_path)
        if Path(file).name.endswith(SOURCE_SUFFIXES)
        and not any(ignored(parent) for parent in Path(file).relative_to(project_path).parents)
    )

    # phir walk karo andar tak
    all_files = []
    for root, dirs, filenames in os.walk(project_path):
        relative_root = Path(root).relative_to(project_path)
        dirs[:] = [d for d in dirs if not ignored(relative_root / d)]
        for file in filenames:
            if file.endswith(SOURCE_SUFFIXES):
                full_path = os.path.join(root, file)
                if is_safe_project_file(full_path, project_path):
                    all_files.append(full_path)

    # os.walk() order isn't guaranteed stable across separate clones/checkouts of
    # the same repo (varies by filesystem dirent ordering) — sort so the compressed
    # output (and its hash, used for docs caching) is deterministic every run.
    all_files.sort()

    # git wali files pehle, baaki baad mein
    combined = git_files + [f for f in all_files if f not in git_files]
    return combined