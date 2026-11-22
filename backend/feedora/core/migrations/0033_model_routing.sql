-- OpenRouter's routing mode of a Text generation or Chat setting (ai/models.py):
-- 'nitro' (fastest) or 'floor' (cheapest), sent as the model's suffix; NULL is
-- Balanced, OpenRouter's default routing.
ALTER TABLE ai_models ADD COLUMN routing TEXT;
