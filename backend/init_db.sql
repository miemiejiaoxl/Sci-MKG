-- Sci-MKG 数据库初始化脚本
-- 使用方式: psql -h localhost -p 5433 -U postgres -f init_db.sql

-- 1. 创建数据库（如不存在）
SELECT 'CREATE DATABASE sci_mkg'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'sci_mkg')\gexec

\connect sci_mkg;

-- 2. 创建表

CREATE TABLE IF NOT EXISTS batches (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255),
    tag VARCHAR(100),
    status VARCHAR(20) NOT NULL DEFAULT 'queued',
    priority SMALLINT NOT NULL DEFAULT 2,
    source_type VARCHAR(20) NOT NULL DEFAULT 'upload',
    source_path VARCHAR(500),
    file_bucket VARCHAR(100) NOT NULL,
    total_files INTEGER DEFAULT 0,
    processed_files INTEGER DEFAULT 0,
    skipped_files INTEGER DEFAULT 0,
    failed_files INTEGER DEFAULT 0,
    last_processed_chunk INTEGER DEFAULT 0,
    created_by VARCHAR(50),
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS literature_metadata (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(255),
    original_file_format VARCHAR(50),
    original_file_hash VARCHAR(128) NOT NULL UNIQUE,
    file_bucket VARCHAR(100) NOT NULL,
    original_file_object_name VARCHAR(500),
    text_md_object_name VARCHAR(500),
    content_list_object_name VARCHAR(500),
    content_list_local_path VARCHAR(500),
    images_dir_local_path VARCHAR(500),
    literature_type VARCHAR(200) DEFAULT 'journal_article',
    identifier_doi VARCHAR(100),
    identifier_isbn VARCHAR(20),
    sensitivity_level SMALLINT DEFAULT 0,
    importance_tag SMALLINT DEFAULT 0,
    access_count INTEGER DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS batch_files (
    id SERIAL PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    file_id BIGINT REFERENCES literature_metadata(id) ON DELETE SET NULL,
    filename VARCHAR(255),
    status VARCHAR(20) NOT NULL,
    error_message TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_batch_file
    ON batch_files (batch_id, file_id)
    WHERE file_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS images (
    id SERIAL PRIMARY KEY,
    file_id BIGINT NOT NULL REFERENCES literature_metadata(id) ON DELETE CASCADE,
    image_name VARCHAR(255),
    image_object_name VARCHAR(512) NOT NULL,
    local_path VARCHAR(500),
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS graph_projects (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    working_dir VARCHAR(500),
    status VARCHAR(20) NOT NULL DEFAULT 'created',
    llm_config JSONB,
    embedding_config JSONB,
    vision_config JSONB,
    entity_types JSONB,
    language VARCHAR(50) DEFAULT 'English',
    node_count INTEGER DEFAULT 0,
    edge_count INTEGER DEFAULT 0,
    build_progress JSONB,
    error_message TEXT,
    created_by VARCHAR(50),
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS project_sources (
    id SERIAL PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES graph_projects(id) ON DELETE CASCADE,
    source_type VARCHAR(20) NOT NULL,
    batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
    file_id BIGINT NOT NULL REFERENCES literature_metadata(id) ON DELETE CASCADE,
    insert_status VARCHAR(20) NOT NULL DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_project_file UNIQUE (project_id, file_id)
);

-- 3. 常用索引

CREATE INDEX IF NOT EXISTS idx_batches_status ON batches(status);
CREATE INDEX IF NOT EXISTS idx_batches_created_at ON batches(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_batch_files_batch_id ON batch_files(batch_id);
CREATE INDEX IF NOT EXISTS idx_batch_files_file_id ON batch_files(file_id);
CREATE INDEX IF NOT EXISTS idx_literature_hash ON literature_metadata(original_file_hash);
CREATE INDEX IF NOT EXISTS idx_images_file_id ON images(file_id);
CREATE INDEX IF NOT EXISTS idx_project_sources_project ON project_sources(project_id);
CREATE INDEX IF NOT EXISTS idx_project_sources_file ON project_sources(file_id);
