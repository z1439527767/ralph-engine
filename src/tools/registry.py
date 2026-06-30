"""
registry.py — Tool schemas (for LLM function calling).

All 14 tools the engine can use. LLM sees these schemas.
Execution dispatch is in core.py.
"""
import subprocess, json, glob as globmod
from pathlib import Path

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "Read",
            "description": "Read a file from the local filesystem.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path to the file"},
                    "offset": {"type": "integer", "description": "Line number to start from"},
                    "limit": {"type": "integer", "description": "Number of lines to read"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Write",
            "description": "Write (overwrite) a file. Creates parent directories if needed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path"},
                    "content": {"type": "string", "description": "File content"}
                },
                "required": ["file_path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Edit",
            "description": "Exact string replacement in a file. old_string must match exactly including whitespace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "old_string": {"type": "string", "description": "Exact text to replace"},
                    "new_string": {"type": "string", "description": "Replacement text"}
                },
                "required": ["file_path", "old_string", "new_string"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Bash",
            "description": "Execute a shell command.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The command to execute"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Glob",
            "description": "Find files by glob pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern, e.g. src/**/*.py"}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Grep",
            "description": "Search files with regex (uses ripgrep).",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex pattern"},
                    "path": {"type": "string", "description": "Directory or file to search in"}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Agent",
            "description": "Spawn a subagent for independent work. Use for code review, security audit, or research.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "Short description"},
                    "prompt": {"type": "string", "description": "Task for the subagent"},
                    "subagent_type": {"type": "string", "description": "e.g. adversarial-reviewer, security-auditor"}
                },
                "required": ["description", "prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "MultiRead",
            "description": "Read multiple files in parallel. Token-efficient: returns key lines only, not whole files. 8x faster than sequential reads.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_paths": {"type": "array", "items": {"type": "string"}, "description": "File paths to read in parallel"},
                    "lines": {"type": "integer", "description": "Lines per file (default 100)"}
                },
                "required": ["file_paths"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "BatchGrep",
            "description": "Grep multiple files/patterns in parallel using ripgrep. 8x faster than sequential grep. Returns file->matches mapping.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex pattern to search for"},
                    "file_paths": {"type": "array", "items": {"type": "string"}, "description": "Optional: specific files to search"},
                    "root_dir": {"type": "string", "description": "Root directory to search"}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SafeEdit",
            "description": "Edit a file with automatic git snapshot backup. Undo-able. Safer than raw Edit.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"}
                },
                "required": ["file_path", "old_string", "new_string"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "IndexBuild",
            "description": "Build a file index for the project. Enables ms-speed file search. Run once per session.",
            "parameters": {
                "type": "object",
                "properties": {
                    "root_dir": {"type": "string", "description": "Root directory to index"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "WebSearch",
            "description": "Search the web. Returns titles, URLs, and snippets.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Max results (default 5)"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "WebFetch",
            "description": "Fetch a URL and return its content as readable text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch"}
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "CheckSyntax",
            "description": "Check syntax of a file. Uses py_compile for Python, PowerShell parser for PS1, json.loads for JSON. Returns 'OK' or error details.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "File to syntax-check"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "RunTests",
            "description": "Run project tests. Wraps pytest. Use --lf to rerun only last failures, -x to stop on first failure.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Test file or directory (default: tests/)"},
                    "flags": {"type": "string", "description": "Extra pytest flags, e.g. '-x --lf -q'"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "FindReferences",
            "description": "Find all references to a symbol (function, class, variable) across the codebase. Uses ripgrep with word-boundary matching.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol name to find"},
                    "path": {"type": "string", "description": "Directory to search (default: current project)"}
                },
                "required": ["symbol"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "TaskCreate",
            "description": "Create a task for tracking complex multi-step work. Use for 3+ step tasks to stay organized.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Task title (imperative, e.g. 'Fix auth bug')"},
                    "description": {"type": "string", "description": "What needs to be done"}
                },
                "required": ["title", "description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "TaskUpdate",
            "description": "Update a task's status. Mark as in_progress when starting, completed when done.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "Task ID (number)"},
                    "status": {"type": "string", "description": "New status: pending, in_progress, completed"}
                },
                "required": ["task_id", "status"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "GitDiff",
            "description": "Show current git diff (unstaged changes). Use before committing to review what changed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "staged": {"type": "boolean", "description": "Show staged diff instead (default: false = unstaged)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "GitLog",
            "description": "Show recent git commit history.",
            "parameters": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer", "description": "Number of commits to show (default: 10)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "GitStatus",
            "description": "Show current git working tree status (modified, staged, untracked files).",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ProjectVerify",
            "description": "Run a comprehensive project health check. Scans for: syntax errors, TODO/FIXME/HACK markers, large files (>500 lines), missing tests, git status, dead imports. Returns a structured report with issue counts by severity (P0/P1/P2). Like Linear's project overview but for code health.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Project root to scan (default: current directory)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ProjectLint",
            "description": "Lint the project with available linters. Tries: ruff + mypy (Python), PSScriptAnalyzer (PowerShell), eslint (JS/TS). Returns only errors/warnings, not style nits.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to lint (default: current project)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ProjectAudit",
            "description": "Security and dependency audit. Checks: known vulnerabilities (pip audit / npm audit), exposed secrets in code, suspicious file permissions. Returns findings sorted by severity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Project root (default: current directory)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "StructuralSearch",
            "description": "AST-level structural code search. Find code by PATTERN, not text. e.g. 'function $NAME($$$) { $$$ }' finds all functions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "AST pattern in ast-grep syntax"},
                    "language": {"type": "string", "description": "Language: python, javascript, typescript, rust, go"}
                },
                "required": ["pattern"]
            }
        }
    }
]
