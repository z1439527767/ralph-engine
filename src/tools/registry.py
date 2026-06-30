"""
registry.py — Tool schemas (for LLM function calling).

All 14 tools the engine can use. LLM sees these schemas.
Execution dispatch is in core.py.
"""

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
            "description": "Execute a shell command (sh/bash on Unix, cmd.exe on Windows). For PowerShell, use the PowerShell tool. For Python code, use the Python tool.",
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
            "name": "PowerShell",
            "description": "Execute a PowerShell command via pwsh.exe. Use for Windows admin, registry, or PS-specific tasks. Not for bash/POSIX commands.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "PowerShell command to execute"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Python",
            "description": "Execute Python code and return stdout/stderr. Use for quick calculations, data processing, or testing code snippets without leaving the terminal.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python code to execute"},
                    "timeout": {"type": "integer", "description": "Max seconds (default 30)"}
                },
                "required": ["code"]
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
            "description": "Security and dependency audit. Checks: bandit (Python SAST), known vulnerabilities (pip audit / npm audit), exposed secrets in code. Returns findings sorted by severity.",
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
            "name": "TaskList",
            "description": "List all tracked tasks with their status. Use to see what's pending, in progress, or completed.",
            "parameters": {"type": "object", "properties": {}, "required": []}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "KnowledgeSearch",
            "description": "Search the knowledge graph for past fixes, error patterns, and learned solutions. Use before debugging unknown errors.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Error message or problem description to search for"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "GoToDefinition",
            "description": "Find where a symbol (function, class, variable) is defined. Use before editing to understand code structure.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol name to find"},
                    "path": {"type": "string", "description": "File or directory to search in (default '.')"}
                },
                "required": ["symbol"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SelfRepair",
            "description": "Trigger self-healing on a file. Analyzes errors and applies automatic fixes (encoding, BOM, syntax, imports). Use when a tool returns ERROR.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "File that needs repair"},
                    "error_message": {"type": "string", "description": "The exact error message from the failed tool"}
                },
                "required": ["file_path", "error_message"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ConventionCheck",
            "description": "Check a file for code convention violations (bare except, missing encoding, mutable defaults, etc). Run after editing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "File to check for convention violations"}
                },
                "required": ["file_path"]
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
    },
    {
        "type": "function",
        "function": {
            "name": "GitBlame",
            "description": "Show who last modified each line of a file. Use to understand code history and find the right person to ask.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "File to blame"},
                    "max_lines": {"type": "integer", "description": "Max lines to show (default 30)"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "TodoWrite",
            "description": "Write a structured task plan before starting complex work. Shows what WILL be done, preventing scope drift.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tasks": {"type": "string", "description": "Numbered list of tasks to complete, one per line"}
                },
                "required": ["tasks"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Hover",
            "description": "Get type info and docstring for a symbol at a specific location. Use to understand unfamiliar code without reading the whole file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol to inspect"},
                    "path": {"type": "string", "description": "File or directory to search (default '.')"}
                },
                "required": ["symbol"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SkillsSearch",
            "description": "Search the skills.sh directory for reusable AI agent skills. Skills add capabilities like PDF reading, image generation, web scraping, etc. Use to find tools that extend the agent's abilities.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What kind of skill to find (e.g. 'pdf', 'frontend', 'api', 'image')"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SkillsInstall",
            "description": "Install a skill from skills.sh. Skills are reusable AI agent capabilities. After installing, the skill's tools become available.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string", "description": "Skill name in owner/repo format (e.g. 'anthropics/skill-creator')"}
                },
                "required": ["skill"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "GitHubPR",
            "description": "Create or search GitHub Pull Requests. Use to submit code changes for review. Requires gh CLI installed and authenticated.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "create, list, view, or search"},
                    "title": {"type": "string", "description": "PR title (for create)"},
                    "body": {"type": "string", "description": "PR description (for create)"},
                    "base": {"type": "string", "description": "Target branch (default: main)"},
                    "query": {"type": "string", "description": "Search query (for search/list)"}
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "InstallPackage",
            "description": "Install Python packages ultra-fast using uv. 10-100x faster than pip. Use to add missing dependencies.",
            "parameters": {
                "type": "object",
                "properties": {
                    "package": {"type": "string", "description": "Package name(s) to install (e.g. 'requests' or 'ruff pytest')"}
                },
                "required": ["package"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SQLQuery",
            "description": "Run a SQL query against a SQLite database. Use to analyze data, inspect tables, or query stored state.",
            "parameters": {
                "type": "object",
                "properties": {
                    "database": {"type": "string", "description": "Path to .db or .sqlite file"},
                    "query": {"type": "string", "description": "SQL SELECT query to execute (read-only, safe)"}
                },
                "required": ["database", "query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "CodeMetrics",
            "description": "Analyze a Python file for: line count, function count, cyclomatic complexity, maintainability index. Use before refactoring to measure improvement.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Python file to analyze"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "DeadImports",
            "description": "Find unused imports in a Python file. Use to clean up code and reduce dependency bloat.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Python file to scan for dead imports"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "CoverageReport",
            "description": "Run test coverage on a specific file or directory. Shows which lines are covered by tests and which are not.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File or directory to check coverage for (default: src/)"}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "LSPDiagnostics",
            "description": "Run pyright LSP diagnostics on a file. Returns REAL type errors, unused variables, import issues — much more accurate than CheckSyntax. Requires: npm install -g pyright.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path to Python file"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "SemanticSearch",
            "description": "Find functions/classes semantically similar to a query using the symbol index. Better than Grep for finding related code.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Natural language or symbol name to search for"},
                    "top_n": {"type": "integer", "description": "Max results (default 10)"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "Undo",
            "description": "Undo the last edit(s). Restores file content from the edit journal. Use when a change went wrong.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Specific file to undo (omit to undo last edit across all files)"},
                    "steps": {"type": "integer", "description": "Number of edits to undo (default 1)"}
                },
                "required": []
            }
        }
    }
]
