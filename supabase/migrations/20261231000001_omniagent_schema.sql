-- ============================================================================
-- OmniAgent — Universal Embeddable AI Agent Platform
-- Supabase / PostgreSQL Migration (pgvector + HNSW + Full-Text RRF + RLS)
-- ============================================================================

-- 1. Required Extensions
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 2. Utility Trigger: auto-update updated_at
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

-- 3. Multi-Tenant Platforms Table
CREATE TABLE IF NOT EXISTS public.platforms (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id            UUID,                                   -- Optional Supabase auth.users id
    name                TEXT NOT NULL,
    slug                TEXT NOT NULL UNIQUE,
    widget_key          TEXT NOT NULL UNIQUE,                   -- Public key: pk_live_xxx
    allowed_origins     TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],-- CORS allowlist (e.g. https://example.com)
    bot_name            TEXT NOT NULL DEFAULT 'OmniAgent',
    welcome_message     TEXT NOT NULL DEFAULT 'Hi! How can I help you today?',
    primary_color       TEXT NOT NULL DEFAULT '#2563EB',
    avatar_url          TEXT,
    system_persona      TEXT NOT NULL DEFAULT 'You are a helpful, accurate, and concise assistant for this platform.',
    fallback_message    TEXT NOT NULL DEFAULT 'I don''t have enough verified information from this platform to answer that. Would you like to contact support?',
    similarity_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.35 CHECK (similarity_threshold >= 0 AND similarity_threshold <= 1),
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_platforms_widget_key ON public.platforms (widget_key);
CREATE INDEX IF NOT EXISTS idx_platforms_owner_id ON public.platforms (owner_id);

DROP TRIGGER IF EXISTS trg_platforms_updated_at ON public.platforms;
CREATE TRIGGER trg_platforms_updated_at
    BEFORE UPDATE ON public.platforms
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 4. Per-Tenant Encrypted BYOK LLM Provider Configuration
CREATE TABLE IF NOT EXISTS public.platform_api_keys (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    provider            TEXT NOT NULL CHECK (provider IN ('gemini', 'openrouter', 'openai', 'anthropic', 'openai_compatible')),
    encrypted_api_key   TEXT NOT NULL,                          -- Fernet-encrypted API key
    key_hint            TEXT NOT NULL,                          -- Masked display hint (e.g. AIza...x9Qp)
    base_url            TEXT,                                   -- Custom base URL for openrouter / openai_compatible
    default_model       TEXT,                                   -- e.g. gemini-2.5-flash, openai/gpt-4o-mini
    embedding_model     TEXT,                                   -- e.g. text-embedding-004, text-embedding-3-small
    is_primary          BOOLEAN NOT NULL DEFAULT FALSE,
    is_fallback         BOOLEAN NOT NULL DEFAULT FALSE,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform_id, provider)
);

CREATE INDEX IF NOT EXISTS idx_platform_api_keys_platform_id ON public.platform_api_keys (platform_id);

DROP TRIGGER IF EXISTS trg_platform_api_keys_updated_at ON public.platform_api_keys;
CREATE TRIGGER trg_platform_api_keys_updated_at
    BEFORE UPDATE ON public.platform_api_keys
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 5. Knowledge Sources (URLs, uploaded docs, manual Q&A collections)
CREATE TABLE IF NOT EXISTS public.knowledge_sources (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    source_type         TEXT NOT NULL CHECK (source_type IN ('website', 'document', 'golden_qa', 'sitemap', 'rss')),
    title               TEXT NOT NULL,
    source_uri          TEXT,                                   -- Root URL or original filename
    crawl_frequency     TEXT NOT NULL DEFAULT 'manual' CHECK (crawl_frequency IN ('manual', 'daily', 'weekly')),
    max_pages           INTEGER NOT NULL DEFAULT 25 CHECK (max_pages >= 1 AND max_pages <= 500),
    content_hash        TEXT,                                   -- SHA-256 hash for incremental change detection
    chunk_count         INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'indexed', 'failed')),
    last_error          TEXT,
    last_synced_at      TIMESTAMPTZ,
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_knowledge_sources_platform_id ON public.knowledge_sources (platform_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_sources_status ON public.knowledge_sources (status);
CREATE INDEX IF NOT EXISTS idx_knowledge_sources_sync ON public.knowledge_sources (crawl_frequency, last_synced_at)
    WHERE crawl_frequency IN ('daily', 'weekly');

DROP TRIGGER IF EXISTS trg_knowledge_sources_updated_at ON public.knowledge_sources;
CREATE TRIGGER trg_knowledge_sources_updated_at
    BEFORE UPDATE ON public.knowledge_sources
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 6. Golden Q&A Pairs (authoritative admin-verified answers — highest retrieval priority)
CREATE TABLE IF NOT EXISTS public.golden_qa (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    source_id           UUID REFERENCES public.knowledge_sources(id) ON DELETE SET NULL,
    question            TEXT NOT NULL,
    answer              TEXT NOT NULL,
    source_url          TEXT,
    priority            INTEGER NOT NULL DEFAULT 10 CHECK (priority >= 1 AND priority <= 100),
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_golden_qa_platform_id ON public.golden_qa (platform_id);
CREATE INDEX IF NOT EXISTS idx_golden_qa_source_id ON public.golden_qa (source_id);

DROP TRIGGER IF EXISTS trg_golden_qa_updated_at ON public.golden_qa;
CREATE TRIGGER trg_golden_qa_updated_at
    BEFORE UPDATE ON public.golden_qa
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 7. Vectorized Document Chunks (pgvector + tsvector Hybrid Store)
-- Dimension 768 matches Gemini text-embedding-004 and OpenAI text-embedding-3-small (dimensions=768).
CREATE TABLE IF NOT EXISTS public.documents (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    source_id           UUID REFERENCES public.knowledge_sources(id) ON DELETE CASCADE,
    golden_qa_id        UUID REFERENCES public.golden_qa(id) ON DELETE CASCADE,
    source_type         TEXT NOT NULL CHECK (source_type IN ('website', 'document', 'golden_qa', 'sitemap', 'rss')),
    source_url          TEXT,
    page_title          TEXT,
    section_heading     TEXT,
    content             TEXT NOT NULL,
    content_hash        TEXT NOT NULL,                          -- SHA-256 of chunk/page content
    token_count         INTEGER NOT NULL DEFAULT 0,
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    embedding           vector(768) NOT NULL,
    fts                 TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('english', COALESCE(page_title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(section_heading, '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(content, '')), 'C')
    ) STORED,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Tenant isolation & FK lookup indexes
CREATE INDEX IF NOT EXISTS idx_documents_platform_id ON public.documents (platform_id);
CREATE INDEX IF NOT EXISTS idx_documents_source_id ON public.documents (source_id);
CREATE INDEX IF NOT EXISTS idx_documents_golden_qa_id ON public.documents (golden_qa_id);
CREATE INDEX IF NOT EXISTS idx_documents_platform_url_hash ON public.documents (platform_id, source_url, content_hash);

-- HNSW cosine similarity index for fast dense vector retrieval
CREATE INDEX IF NOT EXISTS idx_documents_embedding_hnsw
    ON public.documents USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- GIN full-text search index for sparse keyword retrieval
CREATE INDEX IF NOT EXISTS idx_documents_fts_gin
    ON public.documents USING gin (fts);

-- 8. Conversations & Messages
CREATE TABLE IF NOT EXISTS public.conversations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    visitor_id          TEXT,                                   -- Anonymous client session id
    origin              TEXT,
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conversations_platform_id ON public.conversations (platform_id);
CREATE INDEX IF NOT EXISTS idx_conversations_visitor_id ON public.conversations (platform_id, visitor_id);

DROP TRIGGER IF EXISTS trg_conversations_updated_at ON public.conversations;
CREATE TRIGGER trg_conversations_updated_at
    BEFORE UPDATE ON public.conversations
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TABLE IF NOT EXISTS public.messages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES public.conversations(id) ON DELETE CASCADE,
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    role                TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content             TEXT NOT NULL,
    citations           JSONB NOT NULL DEFAULT '[]'::JSONB,     -- [{url, title, score, source_type}]
    confidence_score    DOUBLE PRECISION,
    is_fallback         BOOLEAN NOT NULL DEFAULT FALSE,
    provider_used       TEXT,
    model_used          TEXT,
    latency_ms          INTEGER,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_id ON public.messages (conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_messages_platform_id ON public.messages (platform_id, created_at DESC);

-- 9. Self-Learning: User Feedback
CREATE TABLE IF NOT EXISTS public.message_feedback (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    message_id          UUID NOT NULL REFERENCES public.messages(id) ON DELETE CASCADE,
    rating              SMALLINT NOT NULL CHECK (rating IN (-1, 1)), -- -1 thumbs down, 1 thumbs up
    correction_note     TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (message_id)
);

CREATE INDEX IF NOT EXISTS idx_message_feedback_platform_id ON public.message_feedback (platform_id);
CREATE INDEX IF NOT EXISTS idx_message_feedback_message_id ON public.message_feedback (message_id);

-- 10. Self-Learning: Knowledge Gaps Queue
CREATE TABLE IF NOT EXISTS public.knowledge_gaps (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    message_id          UUID REFERENCES public.messages(id) ON DELETE SET NULL,
    query_text          TEXT NOT NULL,
    reason              TEXT NOT NULL CHECK (reason IN ('low_confidence', 'fallback_refusal', 'negative_feedback', 'manual')),
    top_score           DOUBLE PRECISION,
    suggested_answer    TEXT,
    final_answer        TEXT,
    status              TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'promoted', 'dismissed')),
    promoted_qa_id      UUID REFERENCES public.golden_qa(id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_knowledge_gaps_platform_status ON public.knowledge_gaps (platform_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_knowledge_gaps_message_id ON public.knowledge_gaps (message_id);

DROP TRIGGER IF EXISTS trg_knowledge_gaps_updated_at ON public.knowledge_gaps;
CREATE TRIGGER trg_knowledge_gaps_updated_at
    BEFORE UPDATE ON public.knowledge_gaps
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 11. Versioned Training & Ingestion Jobs
CREATE TABLE IF NOT EXISTS public.training_jobs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id         UUID NOT NULL REFERENCES public.platforms(id) ON DELETE CASCADE,
    source_id           UUID REFERENCES public.knowledge_sources(id) ON DELETE SET NULL,
    job_type            TEXT NOT NULL CHECK (job_type IN ('crawl', 'recrawl', 'document_upload', 'golden_qa_promotion', 'reindex')),
    status              TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    pages_processed     INTEGER NOT NULL DEFAULT 0,
    pages_skipped       INTEGER NOT NULL DEFAULT 0,
    chunks_created      INTEGER NOT NULL DEFAULT 0,
    error_log           TEXT,
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    started_at          TIMESTAMPTZ,
    completed_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_training_jobs_platform_id ON public.training_jobs (platform_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_training_jobs_source_id ON public.training_jobs (source_id);

-- ============================================================================
-- 12. Hybrid Search RPC with Reciprocal Rank Fusion (RRF)
--     Combines Dense Vector Search (pgvector HNSW cosine distance) +
--     Sparse Full-Text Search (tsvector / ts_rank_cd), strictly scoped to platform_id.
--     Golden Q&A documents receive a deterministic RRF priority boost.
-- ============================================================================
CREATE OR REPLACE FUNCTION public.hybrid_match_documents(
    p_platform_id       UUID,
    p_query_text        TEXT,
    p_query_embedding   vector(768),
    p_match_count       INTEGER DEFAULT 8,
    p_full_text_weight  DOUBLE PRECISION DEFAULT 1.0,
    p_semantic_weight   DOUBLE PRECISION DEFAULT 1.2,
    p_golden_boost      DOUBLE PRECISION DEFAULT 1.4,
    p_rrf_k             INTEGER DEFAULT 50
)
RETURNS TABLE (
    id                  UUID,
    source_id           UUID,
    golden_qa_id        UUID,
    source_type         TEXT,
    source_url          TEXT,
    page_title          TEXT,
    section_heading     TEXT,
    content             TEXT,
    metadata            JSONB,
    semantic_score      DOUBLE PRECISION,
    fts_score           DOUBLE PRECISION,
    rrf_score           DOUBLE PRECISION
)
LANGUAGE sql
STABLE
AS $$
WITH semantic_search AS (
    SELECT
        d.id,
        (1.0 - (d.embedding <=> p_query_embedding))::DOUBLE PRECISION AS semantic_score,
        ROW_NUMBER() OVER (ORDER BY d.embedding <=> p_query_embedding) AS rank_ix
    FROM public.documents d
    WHERE d.platform_id = p_platform_id
    ORDER BY d.embedding <=> p_query_embedding
    LIMIT GREATEST(p_match_count * 4, 20)
),
keyword_search AS (
    SELECT
        d.id,
        ts_rank_cd(d.fts, websearch_to_tsquery('english', p_query_text))::DOUBLE PRECISION AS fts_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(d.fts, websearch_to_tsquery('english', p_query_text)) DESC
        ) AS rank_ix
    FROM public.documents d
    WHERE d.platform_id = p_platform_id
      AND NULLIF(TRIM(p_query_text), '') IS NOT NULL
      AND d.fts @@ websearch_to_tsquery('english', p_query_text)
    ORDER BY fts_score DESC
    LIMIT GREATEST(p_match_count * 4, 20)
),
combined AS (
    SELECT
        COALESCE(s.id, k.id) AS doc_id,
        COALESCE(s.semantic_score, 0.0) AS semantic_score,
        COALESCE(k.fts_score, 0.0) AS fts_score,
        (
            COALESCE(p_semantic_weight / (p_rrf_k + s.rank_ix), 0.0) +
            COALESCE(p_full_text_weight / (p_rrf_k + k.rank_ix), 0.0)
        ) AS base_rrf
    FROM semantic_search s
    FULL OUTER JOIN keyword_search k ON s.id = k.id
)
SELECT
    d.id,
    d.source_id,
    d.golden_qa_id,
    d.source_type,
    d.source_url,
    d.page_title,
    d.section_heading,
    d.content,
    d.metadata,
    CASE
        WHEN c.semantic_score > 0 THEN c.semantic_score
        ELSE (1.0 - (d.embedding <=> p_query_embedding))::DOUBLE PRECISION
    END AS semantic_score,
    c.fts_score,
    (
        c.base_rrf * CASE WHEN d.source_type = 'golden_qa' THEN p_golden_boost ELSE 1.0 END
    )::DOUBLE PRECISION AS rrf_score
FROM combined c
JOIN public.documents d ON d.id = c.doc_id
WHERE d.platform_id = p_platform_id
ORDER BY rrf_score DESC, semantic_score DESC
LIMIT p_match_count;
$$;

-- ============================================================================
-- 13. Row Level Security (RLS) for Strict Multi-Tenant Isolation
--     Backend connects with service_role (or postgres superuser), bypassing RLS.
--     Direct client/anon/authenticated access is strictly scoped by owner_id or
--     transaction-local setting `app.current_platform_id`.
-- ============================================================================
ALTER TABLE public.platforms ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_api_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.golden_qa ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.message_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_gaps ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.training_jobs ENABLE ROW LEVEL SECURITY;

-- Owner policies for platforms
CREATE POLICY platforms_owner_all ON public.platforms
    FOR ALL
    USING (
        owner_id = (SELECT auth.uid())
        OR id = NULLIF(current_setting('app.current_platform_id', true), '')::UUID
    )
    WITH CHECK (
        owner_id = (SELECT auth.uid())
        OR id = NULLIF(current_setting('app.current_platform_id', true), '')::UUID
    );

-- Helper tenant-isolation policies for child tables
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'platform_api_keys',
        'knowledge_sources',
        'golden_qa',
        'documents',
        'conversations',
        'messages',
        'message_feedback',
        'knowledge_gaps',
        'training_jobs'
    ]
    LOOP
        EXECUTE format(
            'DROP POLICY IF EXISTS %I_tenant_isolation ON public.%I;',
            tbl, tbl
        );
        EXECUTE format(
            'CREATE POLICY %I_tenant_isolation ON public.%I
                FOR ALL
                USING (
                    platform_id = NULLIF(current_setting(''app.current_platform_id'', true), '''')::UUID
                    OR EXISTS (
                        SELECT 1 FROM public.platforms p
                        WHERE p.id = %I.platform_id
                          AND p.owner_id = (SELECT auth.uid())
                    )
                )
                WITH CHECK (
                    platform_id = NULLIF(current_setting(''app.current_platform_id'', true), '''')::UUID
                    OR EXISTS (
                        SELECT 1 FROM public.platforms p
                        WHERE p.id = %I.platform_id
                          AND p.owner_id = (SELECT auth.uid())
                    )
                );',
            tbl, tbl, tbl, tbl
        );
    END LOOP;
END;
$$;
