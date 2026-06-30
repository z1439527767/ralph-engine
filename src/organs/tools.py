"""Tools organ — web, git, parallel execution, syntax, testing."""
from src.tools.exec import check_syntax, run_pytest, run_python
from src.tools.git import git_commit, git_diff, git_snapshot, git_status
from src.tools.parallel import FileIndex, multi_read
from src.tools.registry import TOOL_SCHEMAS
from src.tools.web import web_fetch, web_search

__all__ = ["TOOL_SCHEMAS", "web_search", "web_fetch",
           "git_status", "git_diff", "git_commit", "git_snapshot",
           "multi_read", "FileIndex", "run_python", "run_pytest", "check_syntax",
           "ToolsOrgan"]


class ToolsOrgan:
    """Tool registry: web search, git, file ops, test running."""

    @staticmethod
    def search_web(query: str, max_results: int = 5) -> str:
        return web_search(query, max_results)

    @staticmethod
    def fetch_url(url: str) -> str:
        return web_fetch(url)

    @staticmethod
    def git_state() -> str:
        return git_status()

    @staticmethod
    def run_tests(path: str = "src/tests/") -> str:
        return run_pytest(path)

    @staticmethod
    def run_python_code(code: str) -> str:
        return run_python(code)

    @staticmethod
    def index_files(root: str = ".") -> int:
        return FileIndex().build()
