-- Ralph Engine State Schema
-- Persistent storage for autonomous AI coding assistant

-- Conversations: chat history
CREATE TABLE IF NOT EXISTS conversations (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,                   -- user | assistant | system
    content     TEXT NOT NULL,
    tool_calls  JSONB,
    token_count INTEGER,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_conversations_session ON conversations(session_id, created_at);

-- Tasks: task tracking (TaskCreate/TaskUpdate)
CREATE TABLE IF NOT EXISTS tasks (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  TEXT,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | in_progress | completed | deleted
    owner       TEXT,
    blocked_by  TEXT[] DEFAULT '{}',
    metadata    JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_tasks_session ON tasks(session_id);

-- Learnings: patterns discovered by the engine
CREATE TABLE IF NOT EXISTS learnings (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pattern     TEXT NOT NULL,
    category    TEXT,                            -- bug | optimization | convention | architecture
    source_file TEXT,
    confidence  REAL DEFAULT 0.0,
    applied     BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_learnings_category ON learnings(category);

-- Tool executions: audit log
CREATE TABLE IF NOT EXISTS tool_executions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  TEXT,
    tool_name   TEXT NOT NULL,
    args        JSONB,
    result_summary TEXT,
    success     BOOLEAN NOT NULL DEFAULT true,
    duration_ms INTEGER,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_tool_execs_tool ON tool_executions(tool_name, created_at);
CREATE INDEX idx_tool_execs_session ON tool_executions(session_id);

-- State snapshots: periodic engine state dumps
CREATE TABLE IF NOT EXISTS state_snapshots (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    component   TEXT NOT NULL,                   -- brain | heartbeat | evolve | enforce
    state       JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_snapshots_component ON state_snapshots(component, created_at DESC);

-- Enable realtime for tasks
ALTER PUBLICATION supabase_realtime ADD TABLE tasks;
