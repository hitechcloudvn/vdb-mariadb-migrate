-- pgvector example (translated to MariaDB Vector, needs --target 11.8)
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE TABLE public.docs (
    id bigserial PRIMARY KEY,
    title text NOT NULL,
    embedding vector(3)
);
CREATE INDEX docs_embedding_idx ON public.docs USING hnsw (embedding vector_cosine_ops);
