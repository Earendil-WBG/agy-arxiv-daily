---
name: arxiv-daily-digest
description: Generate a personalized daily arXiv digest (configured primary categories core, cross-section relevant, and cross-field landmark papers) weighted by Zotero library, past publications, and current research, persist it for the arXiv Daily MCP App, or answer deep follow-up questions on a paper.
---

# arXiv Daily Digest Workflow

This skill powers both the scheduled automation and on-demand manual runs / paper Q&A via the `arxiv-daily` plugin's MCP tools (`arxiv-daily_reader`).

## Mode 1: Generate Daily Digest

### arXiv Canonical Timezone & Announcement Schedule
- arXiv publishes new announcement batches **Sunday through Thursday at 20:00 (8pm) US Eastern Time (`America/New_York`)**, which is `UTC-5` during Standard Time (EST) and `UTC-4` during Daylight Saving Time (EDT). There are **no announcements on Friday or Saturday (ET)**.
- All digest `date` and `announcement_date` values are normalized to this `YYYY-MM-DD` US Eastern announcement date (regardless of the user's local timezone).

Follow these exact steps:

1. **Check for arXiv Updates First**:
   - Call `check_arxiv_updates(force=false)` (or `check_arxiv_updates(force=true, target_date="YYYY-MM-DD")` when the user requests a specific historical or manual announcement date).
   - Use `force=true` only when the user explicitly requests a forced/preview run on a weekend or holiday, or a manual/historical regeneration.
   - Note: when `force=false`, `check_arxiv_updates` also returns `has_updates: false` (`already_archived: true`) if a digest for that announcement batch already exists on disk (e.g. generated manually), so scheduled runs skip duplicate generation automatically.
   - If `has_updates` is `false` and `force` is `false` (or if `ok` is `false` for an invalid `target_date`), do **not** generate a duplicate or invalid digest. Reply concisely with `reason` and stop.

2. **Fetch Candidates & Weighted Research Profile**:
   - Call `fetch_daily_candidates(force=..., target_date=...)` (omit `target_date` for standard daily runs; pass `target_date="YYYY-MM-DD"` in `America/New_York` for historical backfill or specific-date regeneration).
   - Inspect `profile`:
     - `weights`: relative weights for `zotero`, `publications`, `current_research`.
     - `arxiv_config`: user's configured `primary_categories`, `secondary_categories`, `tier3_enabled`, and `tier3_sources`.
     - `output_preferences`: user's configured `briefing_words_min`, `briefing_words_max`, `max_tier1_papers`, `max_tier2_papers`, and `max_tier3_papers`.
     - `zotero`: user's Zotero collections and recent papers.
     - `publications`: user's past publications.
     - `current_research`: user's editable current research markdown (including negative filters / directions to down-weight).
   - Inspect `candidates`: `tier1_candidates`, `tier2_candidates`, `tier3_candidates`, `announcement_date`, `announcement_at`, `announcement_timezone`, `announcement_utc_offset`, `historical_mode`, `all_seen_candidate_ids`.
   - When building the digest JSON, set `"date"` and `"announcement_date"` to `candidates.announcement_date`, and copy `"announcement_at"`, `"announcement_timezone"`, and `"announcement_utc_offset"` from `candidates`.

3. **Curate, Score, and Attribute Papers**:
   - **Briefing (`briefing`)**: Write a cohesive Chinese executive summary respecting `output_preferences.briefing_words_min`–`briefing_words_max` characters (default 200–400) covering: (a) today's main themes across `arxiv_config.primary_categories`, (b) the 2–3 most actionable papers directly connected to the user's research, and (c) the top cross-field highlight if any.
   - **Tier 1 (`tiers.tier1`, up to `output_preferences.max_tier1_papers` papers)**: From `tier1_candidates` (user's primary categories), select the highest-relevance papers sorted by `relevance_score` descending. Apply any negative filters in `current_research`.
   - **Tier 2 (`tiers.tier2`, up to `output_preferences.max_tier2_papers` papers)**: From `tier2_candidates` (user's `secondary_categories`; skip if empty), select papers that are substantively important AND plausibly relevant to the user's research questions, models, or methods.
   - **Tier 3 (`tiers.tier3`, up to `output_preferences.max_tier3_papers` papers, when `arxiv_config.tier3_enabled` is true)**: From `tier3_candidates`, apply a strict "Attention Is All You Need" standard — pick only high-signal landmark papers outside the user's core field that show extraordinary community impact or paradigm-shifting value worth knowing about. Quality over quantity.
   - For **every selected paper**, produce:
     ```json
     {
       "arxiv_id": "2612.xxxxx",
       "title": "Exact English paper title",
       "authors": ["Author 1", "Author 2"],
       "primary_category": "cs.LG or cond-mat.str-el",
       "categories": ["cs.LG"],
       "tldr": "2-3句凝练中文摘要，说清研究对象、核心方法与关键结论。",
       "relevance_score": 92,
       "relevance_stars": 5,
       "abstract": "Original English abstract",
       "arxiv_url": "https://arxiv.org/abs/2612.xxxxx",
       "pdf_url": "https://arxiv.org/pdf/2612.xxxxx",
       "signal_source": "HuggingFace Daily Papers (Tier 3 only, optional)",
       "upvotes": 42,
       "attribution": {
         "summary": "1-2句综合推荐理由。",
         "zotero_score": 78,
         "zotero_reason": "对应 Zotero 中的某相关文献收藏与研究主题。",
         "publications_score": 60,
         "publications_reason": "与既往发表的某方法/课题相关（若既往发表为空则如实说明尚未录入）。",
         "current_research_score": 95,
         "current_research_reason": "直接契合当前研究方向中关注的课题与研究方法。",
         "landmark_reason": "仅 Tier 3 填写：说明为什么即使在主领域之外，这篇工作也值得跨界了解。"
       }
     }
     ```
   - Include `"seen_candidate_ids": <candidates.all_seen_candidate_ids>` in the top-level digest object so subsequent runs skip already-evaluated papers.

4. **Persist & Present**:
   - Call `save_daily_digest(digest=..., mark_seen=..., conversation_id="<your Conversation ID>")` (set `mark_seen=False` when `candidates.historical_mode` is `true` so historical backfills do not perturb the daily cursor; otherwise `mark_seen=True`; pass `conversation_id` when available so Antigravity token usage is recorded alongside the digest).
   - Call `open_arxiv_daily(date=<digest.date>)` to render the interactive reader UI.
   - Provide a concise chat summary (briefing + paper count per tier) so the user can skim right in the conversation or open the full **arXiv Daily** panel.

## Mode 2: Deep Paper Q&A

When the user asks a follow-up question about a paper from the **arXiv Daily** reader:

1. Call `fetch_paper_details(arxiv_id="<id>", include_html_excerpt=true)` to retrieve the full metadata and arXiv HTML text excerpt (when available).
2. If needed, call `get_research_profile()` so you can connect the paper's core ideas, models, and methods directly to the user's research profile (Zotero library, past publications, and current research).
3. Give a rigorous, domain-accurate answer adapted to the paper's field (e.g., for physics: explicit Hamiltonians, symmetries, approximations, numerical/analytical methods; for AI/CS: problem formulation, model architecture, training/ablation details, compute trade-offs; for math/quant: exact theorem hypotheses, proof strategy, and technical lemmas), clearly distinguishing what is established in the paper vs. open questions.
