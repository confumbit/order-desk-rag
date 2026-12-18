-- Restricted analytics projection for the reviewed August request build.
CREATE OR REPLACE VIEW public.rag_mentions AS
SELECT mention_id, conversation_id, evidence_message_ids, item_code,
       CASE WHEN item_code IS NULL THEN normalized_name END AS normalized_name,
       request_mention_id, quantity, quantity_unit, outcome,
       substitute_offered IS NOT NULL AS substitute_offered
FROM public.medicine_mentions;

CREATE OR REPLACE VIEW public.rag_request_build AS
SELECT count(*) = 3990
       AND count(*) FILTER (WHERE mention_id = request_mention_id) = 2819 AS complete
FROM public.medicine_mentions;

REVOKE ALL ON public.rag_mentions, public.rag_request_build FROM PUBLIC;
GRANT SELECT ON public.rag_mentions, public.rag_request_build TO rag_analytics;
