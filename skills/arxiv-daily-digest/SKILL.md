---
name: arxiv-daily-digest
description: Generate a personalized daily arXiv digest (cond-mat.str-el core, cross-section relevant, and cross-field landmark papers) weighted by 1a Zotero, 1b past publications, and 1c current research, persist it for the arXiv Daily MCP App, or answer deep follow-up questions on a paper.
---

# arXiv Daily Digest Workflow

This skill powers both the daily 4:00 PM scheduled automation and on-demand manual runs / paper Q&A via the `arxiv-daily` plugin's MCP tools (`arxiv-daily_reader`).

## Mode 1: Generate Daily Digest

Follow these exact steps:

1. **Check for arXiv Updates First**:
   - Call `check_arxiv_updates(force=false)` (use `force=true` only when the user explicitly requests a forced/preview run on a weekend or holiday).
   - If `has_updates` is `false` and `force` is `false`, do **not** generate a duplicate digest. Reply concisely with the reason (e.g., arXiv did not publish new announcements today, or today's batch was already processed) and stop.

2. **Fetch Candidates & Weighted Research Profile**:
   - Call `fetch_daily_candidates(force=...)`.
   - Inspect `profile`:
     - `weights`: relative weights for `1a_zotero`, `1b_publications`, `1c_current_research`.
     - `1a_zotero`: user's Zotero collections and recent papers.
     - `1b_publications`: user's past publications.
     - `1c_current_research`: user's editable current research markdown (including negative filters / directions to down-weight).
   - Inspect `candidates`: `tier1_candidates`, `tier2_candidates`, `tier3_candidates`, `announcement_date`, `all_seen_candidate_ids`.

3. **Curate, Score, and Attribute Papers**:
   - **Briefing (`briefing`)**: Write a cohesive 200–400 Chinese character executive summary at the top covering: (a) today's main themes in `cond-mat.str-el`, (b) the 2–3 most actionable papers directly connected to the user's research, and (c) the top cross-field highlight if any.
   - **Tier 1 (`tiers.tier1`, up to 10–12 papers)**: From `tier1_candidates` (`cond-mat.str-el`), select the highest-relevance papers sorted by `relevance_score` descending. Apply any negative filters in `1c_current_research`.
   - **Tier 2 (`tiers.tier2`, up to 4–6 papers)**: From `tier2_candidates` (other `cond-mat.*`, `quant-ph`, `hep-th`, etc.), select papers that are substantively important AND plausibly relevant to the user's models, methods, or concepts.
   - **Tier 3 (`tiers.tier3`, up to 1–3 papers)**: From `tier3_candidates`, apply a strict "Attention Is All You Need" standard — pick only 1–3 papers completely outside condensed matter that show extraordinary community signal or paradigm-shifting impact worth knowing about. Quality over quantity.
   - For **every selected paper**, produce:
     ```json
     {
       "arxiv_id": "2612.xxxxx",
       "title": "Exact English paper title",
       "authors": ["Author 1", "Author 2"],
       "primary_category": "cond-mat.str-el",
       "categories": ["cond-mat.str-el"],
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
         "zotero_1a_score": 78,
         "zotero_1a_reason": "对应 Zotero 中的 Kitaev Model / Quantum spin liquid 收藏。",
         "publications_1b_score": 60,
         "publications_1b_reason": "与既往发表的某方法/模型相关（若 1b 为空则如实说明尚未录入）。",
         "current_research_1c_score": 95,
         "current_research_1c_reason": "直接契合 1c 中关注的模型与数值方法。",
         "landmark_reason": "仅 Tier 3 填写：说明为什么即使与凝聚态无关，这篇工作也值得跨界了解。"
       }
     }
     ```
   - Include `"seen_candidate_ids": <candidates.all_seen_candidate_ids>` in the top-level digest object so subsequent runs skip already-evaluated papers.

4. **Persist & Present**:
   - Call `save_daily_digest(digest=..., mark_seen=True)`.
   - Call `open_arxiv_daily(date=<digest.date>)` to render the interactive reader UI.
   - Provide a concise chat summary (briefing + paper count per tier) so the user can skim right in the conversation or open the full **arXiv Daily** panel.

## Mode 2: Deep Paper Q&A

When the user asks a follow-up question about a paper from the **arXiv Daily** reader:

1. Call `fetch_paper_details(arxiv_id="<id>", include_html_excerpt=true)` to retrieve the full metadata and arXiv HTML text excerpt (when available).
2. If needed, call `get_research_profile()` so you can connect the paper's equations, models, and methods directly to the user's `1a/1b/1c` research context.
3. Give a rigorous, physics-accurate answer (explicit Hamiltonians, symmetries, approximations, numerical methods, and clear distinctions between what is in the paper vs. open questions).
