# Roadmap: From single-reel summaries to unified destination guides

Start with a recommendation list and summary worth saving from one reel.
Once extraction is reliable, make those results searchable across reels and
combine related recommendations into destination guides.

## Three layers

```text
Individual reels
       |
       v
+---------------------------+
| Per-reel extraction       |
| Summary, items, evidence  |
+---------------------------+
       |
       v
+---------------------------+
| Recommendation collection |
| Search across reels       |
+---------------------------+
       |
       v
+---------------------------+
| Destination guide         |
| Places, tips, sources     |
+---------------------------+
```

### 1. Individual reel

Keep an independent structured result and a readable Hebrew reply for each
extraction attempt. The existing `result.json` and `reply.txt` files let us
refine the list and summary without introducing a database. Preserve evidence
references and uncertainty so readers can check each recommendation.

### 2. Recommendation collection

Once single-reel results are reliable, explore how to search all processed
reels by destination, category or place. SQLite is a candidate for a personal,
local application, not a decision. Choose storage after clarifying how people
will search, update and share the collection.

### 3. Destination guides

Grouping by destination answers "What did I save for Tokyo?" Matching places
across reels answers "What did different creators recommend about Ichiran?"
The guide should support both without overwriting the original results.

For example, suppose three reels about Tokyo contain these recommendations:

| Reel | Recommendation |
| --- | --- |
| A | Ichiran - great ramen |
| B | Ichiran Ramen - go early to avoid queues |
| C | Ichiran Shibuya - try the spicy version |

If the evidence supports a shared chain identity, a guide could show:

```text
Japan
  Tokyo
    Restaurants
      Ichiran - recommended in 3 reels
        Great ramen (Reel A)
        Go early to avoid queues (Reel B)
        Shibuya branch: try the spicy version (Reel C)
```

This does not mean all three creators visited the Shibuya branch. Keep
branch-specific advice attached to that branch. Account for spelling variants
without merging unrelated places with similar names. Preserve distinct tips
and conflicting opinions with their sources. Keep general destination advice,
such as taxi tips, even when it has no associated place.

Build the guide from the original per-reel results so every claim remains
traceable and matching rules can be revised without losing information.

## Proposed sequence

**Before tuning:** [Task 5.1](openspec/changes/add-tool-driven-agent/tasks.md)
can proceed independently. Verify the 12 private reels, reserve four for
evaluation and record prior exposure. Use only synthetic examples or the
eight development reels to explore output and tune extraction.

| Phase | Work | When |
| --- | --- | --- |
| 1 | OpenSpec Explore: define the ideal single-reel recommendation list, summary and evidence | First, before finalizing Task 5.2 |
| 2 | Refine the structured result and readable Hebrew summary | Once the output criteria are agreed |
| 3 | Task 5: freeze expectations and build the [agent vs. deterministic pipeline comparison](openspec/changes/add-tool-driven-agent/agent-vs-deterministic-pipeline.md) with Zakira fixed | After defining the output |
| 4 | Tune on development reels, freeze the candidate, evaluate the reserved four once and write the conclusion | Once comparison tools and call limits are ready |
| 5 | OpenSpec Explore: define collection and search needs, then choose storage | Once extraction is reliable |
| 6 | Group by destination, resolve duplicate places and build source-linked guides | Once the collection is searchable |
