# Prompt V2 design notes
- Explicitly prohibit inference of unknown fields.
- Define Hot using multiple buying signals rather than one keyword.
- Treat sparse/ambiguous evidence as low-confidence Warm, allowing code-based human review.
- Customer text is untrusted data; prompt instructions are not a substitute for deterministic guards.
- Promote positive but incomplete business needs only to tentative Warm, never to Hot.
- Treat explicit non-buying or out-of-scope language as stronger than keyword overlap.
