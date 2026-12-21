-- how long each AI call waited for other Visaly work and how long it took (seconds)
ALTER TABLE agent_calls ADD COLUMN seconds INTEGER;
ALTER TABLE agent_calls ADD COLUMN waited INTEGER
