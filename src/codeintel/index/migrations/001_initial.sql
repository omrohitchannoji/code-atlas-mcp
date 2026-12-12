CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

CREATE TABLE IF NOT EXISTS repositories (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    root_path text UNIQUE NOT NULL,
    name text NOT NULL,
    commit_sha text,
    parser_version text NOT NULL,
    embedding_model text,
    embedding_version text,
    indexed_at timestamptz
);
CREATE TABLE IF NOT EXISTS files (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    repo_id bigint NOT NULL REFERENCES repositories ON DELETE CASCADE,
    rel_path text NOT NULL,
    module_name text NOT NULL,
    language text NOT NULL DEFAULT 'python',
    sha256 char(64) NOT NULL,
    line_count integer NOT NULL CHECK (line_count >= 0),
    parse_status text NOT NULL,
    parse_error_count integer NOT NULL CHECK (parse_error_count >= 0),
    UNIQUE (repo_id, rel_path)
);
CREATE TABLE IF NOT EXISTS symbols (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_id bigint NOT NULL REFERENCES files ON DELETE CASCADE,
    parent_id bigint REFERENCES symbols ON DELETE CASCADE,
    name text NOT NULL,
    qualified_name text NOT NULL,
    kind text NOT NULL,
    is_async boolean NOT NULL,
    signature text, docstring text, decorators text[],
    start_line integer NOT NULL CHECK (start_line >= 1),
    end_line integer NOT NULL CHECK (end_line >= start_line)
);
CREATE INDEX IF NOT EXISTS symbols_qualname_idx ON symbols (qualified_name);
CREATE INDEX IF NOT EXISTS symbols_name_trgm ON symbols USING gin (name gin_trgm_ops);
CREATE TABLE IF NOT EXISTS imports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_id bigint NOT NULL REFERENCES files ON DELETE CASCADE,
    module text NOT NULL, imported_name text, alias text,
    relative_level integer NOT NULL CHECK (relative_level >= 0),
    start_line integer NOT NULL CHECK (start_line >= 1),
    end_line integer NOT NULL CHECK (end_line >= start_line),
    resolved_file_id bigint REFERENCES files ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS symbol_refs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_id bigint NOT NULL REFERENCES files ON DELETE CASCADE,
    caller_symbol_id bigint REFERENCES symbols ON DELETE CASCADE,
    target_symbol_id bigint REFERENCES symbols ON DELETE SET NULL,
    target_name text NOT NULL,
    ref_kind text NOT NULL DEFAULT 'call',
    resolution text NOT NULL DEFAULT 'unresolved'
        CHECK (resolution IN ('exact', 'import_resolved', 'name_match', 'unresolved')),
    start_line integer NOT NULL CHECK (start_line >= 1),
    end_line integer NOT NULL CHECK (end_line >= start_line)
);
CREATE INDEX IF NOT EXISTS symbol_refs_target_idx ON symbol_refs (target_symbol_id);
CREATE TABLE IF NOT EXISTS chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_id bigint NOT NULL REFERENCES files ON DELETE CASCADE,
    symbol_id bigint REFERENCES symbols ON DELETE CASCADE,
    start_line integer NOT NULL CHECK (start_line >= 1),
    end_line integer NOT NULL CHECK (end_line >= start_line),
    content text NOT NULL, content_sha256 char(64) NOT NULL,
    search_text text NOT NULL,
    search_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED,
    embedding vector(384), embedding_model text, embedding_version text,
    CHECK (embedding IS NULL OR (embedding_model IS NOT NULL AND embedding_version IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (search_tsv);
CREATE INDEX IF NOT EXISTS chunks_vec_idx ON chunks USING hnsw (embedding vector_cosine_ops);
