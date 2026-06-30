"""
parallel.py — Parallel file operations & file indexing.

MultiRead: read multiple files in parallel (8x faster)
BatchGrep: grep multiple patterns/files in parallel
FileIndex: build and query a project file index
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.engine.config import STATE_DIR, safe_read_text


def read_file_safe(filepath: str, max_lines: int = 100) -> str:
    """Read a file safely, returning key lines only."""
    try:
        content = safe_read_text(filepath)
        if content is None:
            return f"ERROR: Cannot read '{filepath}' (OneDrive placeholder or missing)"
        lines = content.split('\n')[:max_lines]
        return '\n'.join(lines)
    except Exception as e:
        return f"ERROR: {e}"


def multi_read(file_paths: list[str], max_lines: int = 100,
               max_workers: int = 8) -> dict[str, str]:
    """Read multiple files in parallel."""
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(read_file_safe, fp, max_lines): fp
            for fp in file_paths
        }
        for future in as_completed(futures):
            fp = futures[future]
            try:
                results[fp] = future.result()
            except Exception as e:
                results[fp] = f"ERROR: {e}"
    return results


def batch_grep(pattern: str, file_paths: list[str],
               root_dir: str = '.', max_workers: int = 8) -> str:
    """Grep multiple files in parallel using ripgrep."""
    import subprocess

    if file_paths:
        # Grep specific files
        cmd = ['rg', '--no-heading', '-n', pattern] + file_paths
    else:
        cmd = ['rg', '--no-heading', '-n', pattern, root_dir]

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        return r.stdout[:12000] if r.stdout else "No matches"
    except Exception as e:
        return f"ERROR: {e}"


class FileIndex:
    """Build and query a project file index for ms-speed search."""

    def __init__(self, root_dir: str = '.'):
        self.root = Path(root_dir).resolve()
        self.index_file = STATE_DIR / 'file_index.json'
        self.files: dict[str, dict] = {}  # filename → {path, size, mtime, type}

    def build(self) -> int:
        """Build/rebuild the file index."""
        self.files = {}
        extensions = {'.py', '.ps1', '.psm1', '.js', '.ts', '.json',
                     '.md', '.txt', '.toml', '.yaml', '.yml', '.html',
                     '.css', '.sh', '.bat', '.cmd', '.dockerfile',
                     '.gitignore', '.env', '.cfg', '.ini'}

        for root, dirs, filenames in os.walk(str(self.root)):
            # Skip hidden and cache directories
            dirs[:] = [d for d in dirs
                      if not d.startswith('.') and d != '__pycache__'
                      and d != 'node_modules' and d != 'venv']

            for fn in filenames:
                fp = Path(root) / fn
                ext = fp.suffix.lower()
                if ext in extensions or fn in extensions:
                    try:
                        stat = fp.stat()
                        self.files[str(fp)] = {
                            'name': fn,
                            'path': str(fp),
                            'size': stat.st_size,
                            'mtime': stat.st_mtime,
                            'type': ext or fn
                        }
                    except OSError:
                        pass

        self._save()
        return len(self.files)

    def _save(self):
        """Save index to disk."""
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(json.dumps({
            'root': str(self.root),
            'built': datetime.now().isoformat(),
            'file_count': len(self.files),
            'files': self.files
        }, indent=2))

    def load(self) -> bool:
        """Load existing index from disk."""
        if not self.index_file.exists():
            return False
        try:
            data = json.loads(safe_read_text(self.index_file))
            self.files = data.get('files', {})
            return True
        except Exception:
            return False

    def search(self, query: str) -> list[str]:
        """Search the index for matching files."""
        query_lower = query.lower()
        results = []
        for fp, info in self.files.items():
            if query_lower in info['name'].lower() or query_lower in fp.lower():
                results.append(fp)
        return results[:50]

    def by_type(self, ext: str) -> list[str]:
        """Get all files of a specific type."""
        return [fp for fp, info in self.files.items()
                if info['type'] == ext]

    def stats(self) -> dict:
        """Get index statistics."""
        types = {}
        total_size = 0
        for info in self.files.values():
            t = info['type']
            types[t] = types.get(t, 0) + 1
            total_size += info['size']

        return {
            'total_files': len(self.files),
            'total_size_mb': round(total_size / 1024 / 1024, 2),
            'types': dict(sorted(types.items(), key=lambda x: -x[1])[:10])
        }
