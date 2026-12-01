-- Add lifecycle and embedding fields consumed by the agent's Supabase memory tools.
-- Facts are active by default; pgvector stores 1536-dimensional embeddings.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

ALTER TABLE public.agent_facts
  ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS embedding extensions.vector(1536);

CREATE INDEX IF NOT EXISTS idx_agent_facts_active_created_at
  ON public.agent_facts (is_active, created_at DESC);

COMMENT ON COLUMN public.agent_facts.is_active IS
  'Whether this fact should be returned to the agent as current memory.';
COMMENT ON COLUMN public.agent_facts.embedding IS
  '1536-dimensional embedding generated when a fact is saved.';
