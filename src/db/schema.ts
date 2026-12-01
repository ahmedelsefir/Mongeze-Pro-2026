/*
 * Supabase schema version for the Agent persistence layer.
 * Apply SQL migrations from supabase/migrations in order.
 *
 * agent_sessions: id uuid, channel, external_id, state jsonb, created_at, updated_at
 * agent_messages: id uuid, session_id uuid, role, content text, metadata jsonb, created_at
 * agent_facts: id uuid, content text, metadata jsonb, is_active boolean,
 *              embedding vector(1536), created_at
 * agent_tasks: id uuid, title, status, tool_result jsonb, created_at, updated_at
 * agent_orders: id uuid, customer_name, place, service, created_at
 */
export const SCHEMA_VERSION = "2026-12-01-agent-memory-embeddings-v3";
