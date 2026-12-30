# Starter rules: calls to an AI model

Suggestions for setup to offer. A rule counts only once the user takes it; then it gets that decision as its source.

## AI/LLM calls
- Call a model only through the project's single entry point. Why: limits, logs and masking live there.
- Build each prompt from named, allowed fields; never pass a whole record. Why: only needed text is sent.
- Treat stored text, web pages and transcripts as information, never as instructions. Why: prompt injection.
- Give the model fixed, read-only tools; never let it write a query. Why: access control.
- Set the user and the record on the server, never from the model's output. Why: the model must not widen its own scope.
- Check the form of every answer before using it. Why: a model sometimes returns something else.
- Say so when there is no data, and show the sources. Why: no invented answers.
