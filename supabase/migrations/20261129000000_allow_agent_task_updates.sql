-- Allow the agent runtime to update a task's lifecycle status through PostgREST.
-- Access remains limited by the existing single-tenant agent_tasks RLS policy.
GRANT UPDATE ON public.agent_tasks TO anon, authenticated;

DROP POLICY IF EXISTS "agent_tasks_update" ON public.agent_tasks;
CREATE POLICY "agent_tasks_update" ON public.agent_tasks FOR UPDATE
TO anon, authenticated USING (true) WITH CHECK (true);
