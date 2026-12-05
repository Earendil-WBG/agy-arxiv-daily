import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

// ---------------------------------------------------------------------------
// Data Types
// ---------------------------------------------------------------------------

interface AttributionDetail {
  zotero_1a_score?: number;
  zotero_1a_reason?: string;
  publications_1b_score?: number;
  publications_1b_reason?: string;
  current_research_1c_score?: number;
  current_research_1c_reason?: string;
  landmark_reason?: string;
  summary?: string;
}

interface DigestPaper {
  arxiv_id: string;
  title: string;
  authors?: string[];
  primary_category?: string;
  categories?: string[];
  tldr: string;
  relevance_score?: number; // 0-100
  relevance_stars?: number; // 1-5
  attribution?: AttributionDetail;
  abstract?: string;
  arxiv_url?: string;
  pdf_url?: string;
  signal_source?: string;
  upvotes?: number;
  bookmarked?: boolean;
  feedback?: 'up' | 'down' | null;
  digest_date?: string;
  tier?: string;
}

interface DigestData {
  date: string;
  announcement_date?: string;
  generated_at?: string;
  briefing?: string;
  tiers?: {
    tier1?: DigestPaper[];
    tier2?: DigestPaper[];
    tier3?: DigestPaper[];
  };
  stats?: {
    tier1_count?: number;
    tier2_count?: number;
    tier3_count?: number;
    scanned_total?: number;
  };
}

interface PublicationItem {
  id?: string;
  title: string;
  year: string;
  venue: string;
  arxiv_id: string;
  abstract: string;
  keywords: string[];
}

interface ZoteroCollection {
  id: string | number;
  name: string;
  count: number;
}

interface ZoteroPreview {
  ok: boolean;
  source: string;
  path?: string;
  error?: string;
  total_literature_count?: number;
  returned_count?: number;
  collections?: ZoteroCollection[];
  items?: Array<{
    title: string;
    date?: string;
    collections?: string[];
    type?: string;
  }>;
}

interface ProfileConfig {
  weights: {
    zotero_1a: number;
    publications_1b: number;
    current_research_1c: number;
  };
  zotero: {
    mode: string;
    sqlite_path: string;
    api_user_id: string;
    api_key: string;
    included_collections: string[];
    excluded_collections: string[];
    max_items: number;
  };
  arxiv: {
    primary_categories: string[];
    secondary_categories: string[];
    tier3_enabled: boolean;
  };
}

interface ProfilePayload {
  config: ProfileConfig;
  publications: PublicationItem[];
  current_research: string;
  state?: {
    last_announcement_date?: string | null;
    last_run_at?: string | null;
    seen_count?: number;
  };
  zotero_preview?: ZoteroPreview;
  data_dir?: string;
}

interface InitialPayload {
  dates?: string[];
  active_date?: string | null;
  digest?: DigestData | null;
  bookmarks?: DigestPaper[];
  server_capabilities?: {
    can_create_conversation?: boolean;
  };
}

type TabKey = 'digest' | 'bookmarks' | 'profile';
type TierFilter = 'all' | 'tier1' | 'tier2' | 'tier3';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function renderStars(stars?: number, score?: number): string {
  const count =
    typeof stars === 'number'
      ? Math.max(1, Math.min(5, Math.round(stars)))
      : typeof score === 'number'
        ? Math.max(1, Math.min(5, Math.round(score / 20)))
        : 3;
  return '★'.repeat(count) + '☆'.repeat(5 - count);
}

function clampPct(val?: number): number {
  if (typeof val !== 'number' || Number.isNaN(val)) return 0;
  return Math.max(0, Math.min(100, Math.round(val)));
}

function buildAskPrompt(paper: DigestPaper, customQuestion?: string): string {
  const url = paper.arxiv_url || `https://arxiv.org/abs/${paper.arxiv_id}`;
  const header = `请帮我深入解读这篇论文：《${paper.title}》(arXiv:${paper.arxiv_id}, ${url})。\n必要时请调用 fetch_paper_details 读取它的详细正文。`;
  if (customQuestion && customQuestion.trim()) {
    return `${header}\n\n我的具体问题是：${customQuestion.trim()}`;
  }
  return `${header}\n\n请重点讲解：\n1. 核心物理图像、模型哈密顿量与主要结论\n2. 关键解析或数值方法\n3. 与我的研究背景（1a/1b/1c）的潜在联系或启发`;
}

// ---------------------------------------------------------------------------
// Main Component
// ---------------------------------------------------------------------------

export function AppView() {
  const appRef = useRef<App | null>(null);

  const [connected, setConnected] = useState(false);
  const [canMessage, setCanMessage] = useState(false);
  const [canOpenLinks, setCanOpenLinks] = useState(false);
  const [serverCanCreateChat, setServerCanCreateChat] = useState(false);
  const [fallbackCopyPrompt, setFallbackCopyPrompt] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<TabKey>('digest');
  const [dates, setDates] = useState<string[]>([]);
  const [activeDate, setActiveDate] = useState<string | null>(null);
  const [digest, setDigest] = useState<DigestData | null>(null);
  const [bookmarks, setBookmarks] = useState<DigestPaper[]>([]);
  const [loadingDigest, setLoadingDigest] = useState(false);

  // Filters & card states
  const [tierFilter, setTierFilter] = useState<TierFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [questionDrafts, setQuestionDrafts] = useState<Record<string, string>>({});

  // Profile tab state
  const [profile, setProfile] = useState<ProfilePayload | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);

  // Toast notification
  const [toast, setToast] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2800);
  }, []);

  const applyInitialPayload = useCallback((payload: InitialPayload | undefined) => {
    if (!payload) return;
    if (Array.isArray(payload.dates)) setDates(payload.dates);
    if (payload.active_date !== undefined) setActiveDate(payload.active_date);
    if (payload.digest !== undefined) setDigest(payload.digest);
    if (Array.isArray(payload.bookmarks)) setBookmarks(payload.bookmarks);
    if (payload.server_capabilities?.can_create_conversation !== undefined) {
      setServerCanCreateChat(Boolean(payload.server_capabilities.can_create_conversation));
    }
  }, []);

  const callTool = useCallback(
    async <T,>(name: string, args: Record<string, unknown> = {}): Promise<T | null> => {
      const app = appRef.current;
      if (!app) return null;
      try {
        const res = await app.callServerTool({ name, arguments: args });
        return (res.structuredContent as T) ?? null;
      } catch (err) {
        showToast(`调用失败: ${err instanceof Error ? err.message : String(err)}`);
        return null;
      }
    },
    [showToast],
  );

  // Initialize MCP App SDK
  useEffect(() => {
    const app = new App({ name: 'arXiv Daily', version: '0.1.0' }, {});
    appRef.current = app;

    app.ontoolinput = () => {
      setLoadingDigest(true);
    };

    app.ontoolresult = (result) => {
      setLoadingDigest(false);
      const sc = result.structuredContent as InitialPayload | undefined;
      if (sc) applyInitialPayload(sc);
    };

    app.onhostcontextchanged = (ctx) => {
      if (ctx.theme) {
        applyDocumentTheme(ctx.theme);
        document.documentElement.dataset.theme = ctx.theme;
      }
      if (ctx.styles?.variables) {
        applyHostStyleVariables(ctx.styles.variables);
      }
    };

    let cancelled = false;
    (async () => {
      try {
        await app.connect();
        if (cancelled) return;
        setConnected(true);

        const ctx = app.getHostContext();
        if (ctx?.theme) {
          applyDocumentTheme(ctx.theme);
          document.documentElement.dataset.theme = ctx.theme;
        }
        if (ctx?.styles?.variables) {
          applyHostStyleVariables(ctx.styles.variables);
        }

        const caps = app.getHostCapabilities() as Record<string, unknown> | undefined;
        setCanMessage(Boolean(caps?.message));
        setCanOpenLinks(Boolean(caps?.openLinks));
      } catch (err) {
        console.error('MCP App connect failed:', err);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [applyInitialPayload]);

  const loadDigestDate = useCallback(
    async (dateStr: string) => {
      setLoadingDigest(true);
      const data = await callTool<InitialPayload>('app_get_digest', { date: dateStr });
      setLoadingDigest(false);
      if (data) applyInitialPayload(data);
    },
    [callTool, applyInitialPayload],
  );

  const loadProfile = useCallback(async () => {
    setLoadingProfile(true);
    const data = await callTool<ProfilePayload>('app_get_profile', {});
    setLoadingProfile(false);
    if (data) setProfile(data);
  }, [callTool]);

  useEffect(() => {
    if (connected && activeTab === 'profile' && !profile) {
      void loadProfile();
    }
  }, [connected, activeTab, profile, loadProfile]);

  const handleOpenLink = useCallback(
    async (url?: string) => {
      if (!url) return;
      const app = appRef.current;
      if (app && canOpenLinks) {
        try {
          await app.openLink({ url });
          return;
        } catch {
          // fallback below
        }
      }
      window.open(url, '_blank', 'noopener,noreferrer');
    },
    [canOpenLinks],
  );

  const copyTextReliably = useCallback(
    async (text: string): Promise<boolean> => {
      // 1. Host OS clipboard via MCP server (works reliably in WSL/Windows even inside sandboxed iframes)
      const serverRes = await callTool<{ ok?: boolean }>('app_copy_to_clipboard', { text });
      if (serverRes?.ok) {
        return true;
      }

      // 2. Browser Clipboard API
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch {
        // continue to execCommand fallback
      }

      // 3. Legacy execCommand('copy') fallback
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        ta.style.top = '0';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        const ok = document.execCommand('copy');
        document.body.removeChild(ta);
        if (ok) return true;
      } catch {
        // fallback modal below
      }

      setFallbackCopyPrompt(text);
      return false;
    },
    [callTool],
  );

  const handleAskPaper = useCallback(
    async (paper: DigestPaper, customQuestion?: string, targetNew = false) => {
      const text = buildAskPrompt(paper, customQuestion);
      const app = appRef.current;

      // Case 1: Active conversation side pane (host message capability available)
      if (app && canMessage) {
        try {
          const payload: Record<string, unknown> = {
            role: 'user',
            content: [{ type: 'text', text }],
          };
          if (targetNew) {
            payload._meta = {
              'com.google.antigravity/message': { target: 'new' },
            };
          }
          await app.sendMessage(payload as Parameters<App['sendMessage']>[0]);
          showToast(targetNew ? '已在新对话中发起提问' : '已发送到当前对话');
          return;
        } catch (err) {
          showToast(`发送失败: ${err instanceof Error ? err.message : String(err)}`);
        }
      }

      // Case 2: Standalone / global view with server-side ConversationService access
      if (serverCanCreateChat) {
        const title = `arXiv:${paper.arxiv_id} · ${paper.title.slice(0, 60)}`;
        const created = await callTool<{ ok?: boolean; conversation_id?: string; error?: string }>(
          'app_start_new_chat',
          { title, prompt: text, model: 'pro' },
        );
        if (created?.ok) {
          showToast(`已创建新对话「arXiv:${paper.arxiv_id}」，请在左侧对话列表查看`);
          return;
        }
      }

      // Case 3: Reliable OS clipboard copy fallback
      const copied = await copyTextReliably(text);
      if (copied) {
        showToast('已复制提问指令到剪贴板，在左侧输入框 Ctrl+V 即可提问');
      } else {
        showToast('请从下方弹窗复制提问指令');
      }
    },
    [canMessage, serverCanCreateChat, callTool, copyTextReliably, showToast],
  );

  const handleRunManualDigest = useCallback(async () => {
    const prompt =
      '请立即使用 arxiv-daily-digest 技能执行一次 arXiv 每日摘要生成（若今日 arXiv 无更新可使用 force=true 拉取最新批次作为预览），保存后刷新 arXiv Daily 面板。';
    const app = appRef.current;
    if (app && canMessage) {
      try {
        await app.sendMessage({
          role: 'user',
          content: [{ type: 'text', text: prompt }],
        });
        showToast('已请求 Agent 生成今日摘要');
        return;
      } catch {
        // fallback
      }
    }
    if (serverCanCreateChat) {
      const created = await callTool<{ ok?: boolean }>('app_start_new_chat', {
        title: 'arXiv Daily 手动生成日报',
        prompt,
        model: 'pro',
      });
      if (created?.ok) {
        showToast('已创建新对话运行日报生成，请在左侧对话列表查看');
        return;
      }
    }
    const copied = await copyTextReliably(prompt);
    if (copied) {
      showToast('已复制运行指令到剪贴板，粘贴到任意对话即可触发');
    } else {
      showToast('请从弹窗复制运行指令');
    }
  }, [canMessage, serverCanCreateChat, callTool, copyTextReliably, showToast]);

  const handleToggleInteraction = useCallback(
    async (
      dateStr: string,
      arxivId: string,
      patch: { bookmarked?: boolean; feedback?: 'up' | 'down' | '' },
    ) => {
      const res = await callTool<{ ok: boolean; paper?: DigestPaper; bookmarks?: DigestPaper[] }>(
        'app_toggle_interaction',
        {
          date: dateStr,
          arxiv_id: arxivId,
          ...patch,
        },
      );
      if (!res?.ok) return;

      if (Array.isArray(res.bookmarks)) setBookmarks(res.bookmarks);
      if (digest && digest.date === dateStr && res.paper) {
        const updated = res.paper;
        setDigest((prev) => {
          if (!prev?.tiers) return prev;
          const mapTier = (list?: DigestPaper[]) =>
            (list || []).map((p) => (p.arxiv_id === arxivId ? { ...p, ...updated } : p));
          return {
            ...prev,
            tiers: {
              tier1: mapTier(prev.tiers.tier1),
              tier2: mapTier(prev.tiers.tier2),
              tier3: mapTier(prev.tiers.tier3),
            },
          };
        });
      }
    },
    [callTool, digest],
  );

  const handleSaveProfile = useCallback(
    async (next: ProfilePayload) => {
      setSavingProfile(true);
      const res = await callTool<{
        ok: boolean;
        config: ProfileConfig;
        publications: PublicationItem[];
        current_research: string;
      }>('app_save_profile', {
        config: next.config,
        publications: next.publications,
        current_research: next.current_research,
      });
      setSavingProfile(false);
      if (res?.ok) {
        setProfile((prev) =>
          prev
            ? {
                ...prev,
                config: res.config,
                publications: res.publications,
                current_research: res.current_research,
              }
            : prev,
        );
        showToast('研究画像已保存');
      }
    },
    [callTool, showToast],
  );

  const handleRefreshZotero = useCallback(async () => {
    const res = await callTool<{ zotero_preview: ZoteroPreview }>('app_refresh_zotero', {});
    if (res?.zotero_preview) {
      setProfile((prev) => (prev ? { ...prev, zotero_preview: res.zotero_preview } : prev));
      showToast(res.zotero_preview.ok ? 'Zotero 连接正常，已刷新' : 'Zotero 连接失败');
    }
  }, [callTool, showToast]);

  const toggleExpand = (id: string) =>
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));

  // Filtered tiers
  const filteredTiers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const matchPaper = (p: DigestPaper) => {
      if (!q) return true;
      const blob = [
        p.title,
        p.tldr,
        p.arxiv_id,
        p.primary_category,
        ...(p.authors || []),
        ...(p.categories || []),
        p.attribution?.summary,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return blob.includes(q);
    };

    return {
      tier1: (digest?.tiers?.tier1 || []).filter(matchPaper),
      tier2: (digest?.tiers?.tier2 || []).filter(matchPaper),
      tier3: (digest?.tiers?.tier3 || []).filter(matchPaper),
    };
  }, [digest, searchQuery]);

  const renderPaperCard = (
    paper: DigestPaper,
    tierKey: 'tier1' | 'tier2' | 'tier3',
    digestDate: string,
  ) => {
    const isExpanded = Boolean(expandedIds[paper.arxiv_id]);
    const attr = paper.attribution || {};
    const tierBadgeClass =
      tierKey === 'tier1' ? 'badge-t1' : tierKey === 'tier2' ? 'badge-t2' : 'badge-t3';
    const tierLabel =
      tierKey === 'tier1'
        ? 'Tier 1 · 核心 str-el'
        : tierKey === 'tier2'
          ? 'Tier 2 · 跨区相关'
          : 'Tier 3 · 跨界重磅';

    return (
      <article key={`${digestDate}-${paper.arxiv_id}`} className="paper-card">
        <div className="paper-top">
          <div className="badge-row">
            <span className={`badge ${tierBadgeClass}`}>{tierLabel}</span>
            {paper.primary_category && (
              <span className="badge badge-cat">{paper.primary_category}</span>
            )}
            {paper.signal_source && (
              <span className="badge badge-cat">
                {paper.signal_source}
                {typeof paper.upvotes === 'number' && paper.upvotes > 0
                  ? ` · ▲${paper.upvotes}`
                  : ''}
              </span>
            )}
            <button
              type="button"
              className="btn btn-ghost"
              style={{ padding: '2px 6px', fontSize: 12, color: 'var(--accent)' }}
              onClick={() => handleOpenLink(paper.arxiv_url || `https://arxiv.org/abs/${paper.arxiv_id}`)}
            >
              arXiv:{paper.arxiv_id} ↗
            </button>
          </div>

          <div className="score-pill" title="综合相关性/重要性评级">
            <span className="stars">{renderStars(paper.relevance_stars, paper.relevance_score)}</span>
            {typeof paper.relevance_score === 'number' && (
              <span>{Math.round(paper.relevance_score)}</span>
            )}
          </div>
        </div>

        <h3 className="paper-title">{paper.title}</h3>
        {paper.authors && paper.authors.length > 0 && (
          <div className="paper-authors">
            {paper.authors.slice(0, 5).join(', ')}
            {paper.authors.length > 5 ? ' et al.' : ''}
          </div>
        )}

        <div className="paper-tldr">{paper.tldr}</div>

        <div className="paper-actions">
          <div className="action-group">
            <button
              type="button"
              className="btn"
              onClick={() => toggleExpand(paper.arxiv_id)}
            >
              {isExpanded ? '收起详情 ▴' : '展开推荐理由 & 提问 ▾'}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handleAskPaper(paper, questionDrafts[paper.arxiv_id], !canMessage)}
            >
              {canMessage ? '直接提问' : serverCanCreateChat ? '新对话提问' : '复制提问指令'}
            </button>
            {canMessage && (
              <button
                type="button"
                className="btn"
                onClick={() => handleAskPaper(paper, questionDrafts[paper.arxiv_id], true)}
                title="开启一个独立新对话来讨论这篇论文"
              >
                新对话提问
              </button>
            )}
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => handleOpenLink(paper.pdf_url || `https://arxiv.org/pdf/${paper.arxiv_id}`)}
            >
              PDF ↗
            </button>
          </div>

          <div className="action-group">
            <button
              type="button"
              className={`btn ${paper.bookmarked ? 'btn-active-star' : ''}`}
              onClick={() =>
                handleToggleInteraction(digestDate, paper.arxiv_id, {
                  bookmarked: !paper.bookmarked,
                })
              }
              title="收藏论文"
            >
              {paper.bookmarked ? '★ 已收藏' : '☆ 收藏'}
            </button>
            <button
              type="button"
              className={`btn ${paper.feedback === 'up' ? 'btn-active-up' : ''}`}
              onClick={() =>
                handleToggleInteraction(digestDate, paper.arxiv_id, {
                  feedback: paper.feedback === 'up' ? '' : 'up',
                })
              }
              title="推荐很准"
            >
              👍
            </button>
            <button
              type="button"
              className={`btn ${paper.feedback === 'down' ? 'btn-active-down' : ''}`}
              onClick={() =>
                handleToggleInteraction(digestDate, paper.arxiv_id, {
                  feedback: paper.feedback === 'down' ? '' : 'down',
                })
              }
              title="不太相关"
            >
              👎
            </button>
          </div>
        </div>

        {isExpanded && (
          <div className="details-drawer">
            {attr.summary && (
              <div style={{ fontSize: 13, color: 'var(--text-primary)' }}>
                <strong>推荐理由：</strong>
                {attr.summary}
              </div>
            )}

            {tierKey !== 'tier3' ? (
              <div className="attribution-grid">
                <div className="attr-card">
                  <div className="attr-head">
                    <span>1a · Zotero 文献库</span>
                    <span>{clampPct(attr.zotero_1a_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill s1a"
                      style={{ width: `${clampPct(attr.zotero_1a_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.zotero_1a_reason || '与 Zotero 已有收藏关联较弱'}
                  </div>
                </div>

                <div className="attr-card">
                  <div className="attr-head">
                    <span>1b · 既往出版</span>
                    <span>{clampPct(attr.publications_1b_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill s1b"
                      style={{ width: `${clampPct(attr.publications_1b_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.publications_1b_reason || '尚未录入既往出版或与既往工作关联较弱'}
                  </div>
                </div>

                <div className="attr-card">
                  <div className="attr-head">
                    <span>1c · 当前研究</span>
                    <span>{clampPct(attr.current_research_1c_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill s1c"
                      style={{ width: `${clampPct(attr.current_research_1c_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.current_research_1c_reason || '与当前研究方向关联较弱'}
                  </div>
                </div>
              </div>
            ) : (
              <div className="attr-card">
                <div className="attr-head">
                  <span>跨界里程碑价值</span>
                  <span>高影响力信号</span>
                </div>
                <div className="attr-bar">
                  <div className="attr-fill t3" style={{ width: '92%' }} />
                </div>
                <div className="attr-text">
                  {attr.landmark_reason || attr.summary || '在主研究方向之外具有显著范式突破潜力。'}
                </div>
              </div>
            )}

            {paper.abstract && (
              <div className="abstract-box">
                <strong style={{ display: 'block', marginBottom: 4, color: 'var(--text-primary)' }}>
                  Abstract
                </strong>
                {paper.abstract}
              </div>
            )}

            <div className="qa-box">
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                向 Antigravity 追问这篇论文
                {!canMessage && !serverCanCreateChat && (
                  <span style={{ fontWeight: 400, color: 'var(--text-tertiary)', marginLeft: 6 }}>
                    （当前为独立视图或未发送的空白新对话页，点击将复制到系统剪贴板；在已创建的对话右侧边栏打开即可一键直发或开新对话）
                  </span>
                )}
              </div>
              <div className="qa-chips">
                {[
                  '总结它的核心哈密顿量、方法与关键结论',
                  '这篇文章与我当前研究有哪些可借鉴之处？',
                  '检查这篇文章的主要假设与局限性',
                ].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    className="pill"
                    onClick={() =>
                      setQuestionDrafts((prev) => ({ ...prev, [paper.arxiv_id]: preset }))
                    }
                  >
                    {preset}
                  </button>
                ))}
              </div>
              <div className="qa-row">
                <input
                  type="text"
                  className="text-input"
                  placeholder="输入你想问的具体问题（留空则进行全面解读）..."
                  value={questionDrafts[paper.arxiv_id] || ''}
                  onChange={(e) =>
                    setQuestionDrafts((prev) => ({ ...prev, [paper.arxiv_id]: e.target.value }))
                  }
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      void handleAskPaper(paper, questionDrafts[paper.arxiv_id], false);
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => handleAskPaper(paper, questionDrafts[paper.arxiv_id], !canMessage)}
                >
                  {canMessage ? '发送提问' : serverCanCreateChat ? '新对话提问' : '复制提问'}
                </button>
              </div>
            </div>
          </div>
        )}
      </article>
    );
  };

  // ---------------------------------------------------------------------------
  // Render Profile Tab
  // ---------------------------------------------------------------------------

  const renderProfileTab = () => {
    if (loadingProfile || !profile) {
      return (
        <div className="empty-state">
          <h3>正在加载研究画像...</h3>
        </div>
      );
    }

    const { config, publications, current_research, zotero_preview } = profile;
    const weights = config.weights;
    const wSum =
      (weights.zotero_1a || 0) +
        (weights.publications_1b || 0) +
        (weights.current_research_1c || 0) || 1;

    const updateWeight = (key: keyof ProfileConfig['weights'], val: number) => {
      setProfile((prev) =>
        prev
          ? {
              ...prev,
              config: {
                ...prev.config,
                weights: { ...prev.config.weights, [key]: val },
              },
            }
          : prev,
      );
    };

    const toggleExcludedCollection = (colName: string) => {
      const current = config.zotero.excluded_collections || [];
      const exists = current.some((c) => c.toLowerCase() === colName.toLowerCase());
      const nextExcluded = exists
        ? current.filter((c) => c.toLowerCase() !== colName.toLowerCase())
        : [...current, colName];
      setProfile((prev) =>
        prev
          ? {
              ...prev,
              config: {
                ...prev.config,
                zotero: { ...prev.config.zotero, excluded_collections: nextExcluded },
              },
            }
          : prev,
      );
    };

    const addPublication = () => {
      const nextPub: PublicationItem = {
        id: `pub-${Date.now()}`,
        title: '',
        year: String(new Date().getFullYear()),
        venue: '',
        arxiv_id: '',
        abstract: '',
        keywords: [],
      };
      setProfile((prev) =>
        prev ? { ...prev, publications: [...prev.publications, nextPub] } : prev,
      );
    };

    const updatePub = (idx: number, patch: Partial<PublicationItem>) => {
      setProfile((prev) => {
        if (!prev) return prev;
        const copy = [...prev.publications];
        copy[idx] = { ...copy[idx], ...patch };
        return { ...prev, publications: copy };
      });
    };

    const removePub = (idx: number) => {
      setProfile((prev) =>
        prev
          ? { ...prev, publications: prev.publications.filter((_, i) => i !== idx) }
          : prev,
      );
    };

    return (
      <div className="profile-grid">
        {/* Priority Weights */}
        <section className="panel-card">
          <div className="panel-header">
            <div>
              <div className="panel-title">三源推荐优先级权重（1a / 1b / 1c）</div>
              <div className="panel-sub">调整三个来源在相关性排序中的相对权重</div>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={savingProfile}
              onClick={() => handleSaveProfile(profile)}
            >
              {savingProfile ? '保存中...' : '保存全部设置'}
            </button>
          </div>

          <div className="weight-row">
            <span>1c · 当前研究</span>
            <input
              type="range"
              min={0}
              max={100}
              value={Math.round((weights.current_research_1c || 0) * 100)}
              onChange={(e) => updateWeight('current_research_1c', Number(e.target.value) / 100)}
            />
            <strong>{Math.round(((weights.current_research_1c || 0) / wSum) * 100)}%</strong>
          </div>

          <div className="weight-row">
            <span>1b · 既往出版</span>
            <input
              type="range"
              min={0}
              max={100}
              value={Math.round((weights.publications_1b || 0) * 100)}
              onChange={(e) => updateWeight('publications_1b', Number(e.target.value) / 100)}
            />
            <strong>{Math.round(((weights.publications_1b || 0) / wSum) * 100)}%</strong>
          </div>

          <div className="weight-row">
            <span>1a · Zotero 文献库</span>
            <input
              type="range"
              min={0}
              max={100}
              value={Math.round((weights.zotero_1a || 0) * 100)}
              onChange={(e) => updateWeight('zotero_1a', Number(e.target.value) / 100)}
            />
            <strong>{Math.round(((weights.zotero_1a || 0) / wSum) * 100)}%</strong>
          </div>
        </section>

        {/* 1c Current Research */}
        <section className="panel-card">
          <div className="panel-header">
            <div>
              <div className="panel-title">1c · 当前研究区域（自由编辑）</div>
              <div className="panel-sub">
                用于描述不在本机上的当前课题、物理模型、数值方法与负向过滤词
              </div>
            </div>
            <button
              type="button"
              className="btn"
              disabled={savingProfile}
              onClick={() => handleSaveProfile(profile)}
            >
              保存 1c
            </button>
          </div>
          <textarea
            className="textarea-input"
            rows={10}
            value={current_research}
            onChange={(e) =>
              setProfile((prev) => (prev ? { ...prev, current_research: e.target.value } : prev))
            }
          />
        </section>

        {/* 1b Past Publications */}
        <section className="panel-card">
          <div className="panel-header">
            <div>
              <div className="panel-title">1b · 既往出版 ({publications.length})</div>
              <div className="panel-sub">录入你已发表的论文，作为核心研究兴趣的高精度锚点</div>
            </div>
            <div className="action-group">
              <button type="button" className="btn" onClick={addPublication}>
                + 添加论文
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={savingProfile}
                onClick={() => handleSaveProfile(profile)}
              >
                保存 1b
              </button>
            </div>
          </div>

          {publications.length === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--text-tertiary)', padding: '8px 0' }}>
              暂未录入既往出版。点击“+ 添加论文”填入你的两篇文章（或直接在对话中把标题/arXiv号发给 Agent 自动补全）。
            </div>
          ) : (
            publications.map((pub, idx) => (
              <div key={pub.id || idx} className="pub-card">
                <div className="pub-row">
                  <input
                    className="text-input"
                    placeholder="论文标题"
                    value={pub.title}
                    onChange={(e) => updatePub(idx, { title: e.target.value })}
                  />
                  <input
                    className="text-input"
                    placeholder="年份"
                    value={pub.year}
                    onChange={(e) => updatePub(idx, { year: e.target.value })}
                  />
                  <input
                    className="text-input"
                    placeholder="arXiv ID (选填)"
                    value={pub.arxiv_id}
                    onChange={(e) => updatePub(idx, { arxiv_id: e.target.value })}
                  />
                </div>
                <div className="pub-row" style={{ gridTemplateColumns: '1fr 1fr auto' }}>
                  <input
                    className="text-input"
                    placeholder="期刊 / 会议 (如 PRB, PRL)"
                    value={pub.venue}
                    onChange={(e) => updatePub(idx, { venue: e.target.value })}
                  />
                  <input
                    className="text-input"
                    placeholder="关键词（逗号分隔）"
                    value={(pub.keywords || []).join(', ')}
                    onChange={(e) =>
                      updatePub(idx, {
                        keywords: e.target.value
                          .split(',')
                          .map((s) => s.trim())
                          .filter(Boolean),
                      })
                    }
                  />
                  <button type="button" className="btn" onClick={() => removePub(idx)}>
                    删除
                  </button>
                </div>
                <textarea
                  className="textarea-input"
                  rows={3}
                  placeholder="摘要或核心方法简介（选填）"
                  value={pub.abstract}
                  onChange={(e) => updatePub(idx, { abstract: e.target.value })}
                />
              </div>
            ))
          )}
        </section>

        {/* 1a Zotero */}
        <section className="panel-card">
          <div className="panel-header">
            <div>
              <div className="panel-title">1a · Zotero 文献库连接</div>
              <div className="panel-sub">
                优先只读复制 Windows Zotero 数据库（不锁文件）；不可用时可回退至 Zotero Web API
              </div>
            </div>
            <div className="action-group">
              <button type="button" className="btn" onClick={handleRefreshZotero}>
                刷新检测
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={savingProfile}
                onClick={() => handleSaveProfile(profile)}
              >
                保存配置
              </button>
            </div>
          </div>

          <div style={{ marginBottom: 10 }}>
            {zotero_preview?.ok ? (
              <span className="status-ok">
                ● 已连接 ({zotero_preview.source}) · 共检测到 {zotero_preview.total_literature_count ?? 0}{' '}
                篇文献
              </span>
            ) : (
              <span className="status-err">
                ● 未连接：{zotero_preview?.error || '请检查路径或配置 Web API'}
              </span>
            )}
          </div>

          <div className="form-grid">
            <label className="field-label">
              连接模式
              <select
                className="select-input"
                value={config.zotero.mode}
                onChange={(e) =>
                  setProfile((prev) =>
                    prev
                      ? {
                          ...prev,
                          config: {
                            ...prev.config,
                            zotero: { ...prev.config.zotero, mode: e.target.value },
                          },
                        }
                      : prev,
                  )
                }
              >
                <option value="auto">Auto（优先本地 SQLite，失败则用 API）</option>
                <option value="sqlite">仅本地 SQLite (WSL → Windows)</option>
                <option value="api">仅 Zotero Web API</option>
                <option value="disabled">停用 Zotero</option>
              </select>
            </label>

            <label className="field-label">
              本地 zotero.sqlite 路径（留空自动探测）
              <input
                className="text-input"
                placeholder="留空自动探测本机或 WSL 下的 Windows Zotero 数据库"
                value={config.zotero.sqlite_path}
                onChange={(e) =>
                  setProfile((prev) =>
                    prev
                      ? {
                          ...prev,
                          config: {
                            ...prev.config,
                            zotero: { ...prev.config.zotero, sqlite_path: e.target.value },
                          },
                        }
                      : prev,
                  )
                }
              />
            </label>

            <label className="field-label">
              Zotero Web API User ID（备用）
              <input
                className="text-input"
                placeholder="选填"
                value={config.zotero.api_user_id}
                onChange={(e) =>
                  setProfile((prev) =>
                    prev
                      ? {
                          ...prev,
                          config: {
                            ...prev.config,
                            zotero: { ...prev.config.zotero, api_user_id: e.target.value },
                          },
                        }
                      : prev,
                  )
                }
              />
            </label>

            <label className="field-label">
              Zotero Web API Key（备用）
              <input
                type="password"
                className="text-input"
                placeholder="选填"
                value={config.zotero.api_key}
                onChange={(e) =>
                  setProfile((prev) =>
                    prev
                      ? {
                          ...prev,
                          config: {
                            ...prev.config,
                            zotero: { ...prev.config.zotero, api_key: e.target.value },
                          },
                        }
                      : prev,
                  )
                }
              />
            </label>
          </div>

          {zotero_preview?.collections && zotero_preview.collections.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                点击分类标签可切换是否纳入画像（划线表示排除，适合排除非学术或临时归档分类）：
              </div>
              <div className="collection-chips">
                {zotero_preview.collections
                  .filter((c) => c.count > 0)
                  .map((c) => {
                    const isExcluded = (config.zotero.excluded_collections || []).some(
                      (ex) => ex.toLowerCase() === c.name.toLowerCase(),
                    );
                    return (
                      <button
                        key={String(c.id)}
                        type="button"
                        className={`col-chip ${isExcluded ? 'excluded' : ''}`}
                        onClick={() => toggleExcludedCollection(c.name)}
                      >
                        {c.name} ({c.count})
                      </button>
                    );
                  })}
              </div>
            </div>
          )}
        </section>
      </div>
    );
  };

  // ---------------------------------------------------------------------------
  // Main Layout
  // ---------------------------------------------------------------------------

  const showT1 = tierFilter === 'all' || tierFilter === 'tier1';
  const showT2 = tierFilter === 'all' || tierFilter === 'tier2';
  const showT3 = tierFilter === 'all' || tierFilter === 'tier3';

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">aX</div>
          <div>
            <div className="brand-title">arXiv Daily</div>
            <div className="brand-sub">
              cond-mat.str-el 个性化追踪 · 1a Zotero / 1b 出版 / 1c 当前研究
            </div>
          </div>
        </div>

        <div className="topbar-controls">
          {dates.length > 0 && (
            <select
              className="select-input"
              aria-label="选择历史日期"
              value={activeDate || dates[0]}
              onChange={(e) => {
                setActiveTab('digest');
                void loadDigestDate(e.target.value);
              }}
            >
              {dates.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          )}

          <div className="tabs">
            <button
              type="button"
              className={`tab-btn ${activeTab === 'digest' ? 'active' : ''}`}
              onClick={() => setActiveTab('digest')}
            >
              日报
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'bookmarks' ? 'active' : ''}`}
              onClick={() => setActiveTab('bookmarks')}
            >
              收藏 ({bookmarks.length})
            </button>
            <button
              type="button"
              className={`tab-btn ${activeTab === 'profile' ? 'active' : ''}`}
              onClick={() => setActiveTab('profile')}
            >
              研究画像
            </button>
          </div>

          <button type="button" className="btn" onClick={handleRunManualDigest} title="手动触发今日摘要">
            ↻ 手动生成
          </button>
        </div>
      </header>

      {activeTab === 'digest' && (
        <>
          {loadingDigest ? (
            <div className="empty-state">
              <h3>正在加载日报...</h3>
            </div>
          ) : !digest ? (
            <div className="empty-state">
              <h3>还没有生成的 arXiv 日报</h3>
              <p>
                先在右上角「研究画像」里确认 Zotero 连接、补充你的 2 篇既往出版（1b）和当前研究方向（1c），然后点击下方按钮即可立即试跑第一期日报。
              </p>
              <div className="action-group" style={{ justifyContent: 'center' }}>
                <button type="button" className="btn btn-primary" onClick={handleRunManualDigest}>
                  立即生成第一期日报
                </button>
                <button type="button" className="btn" onClick={() => setActiveTab('profile')}>
                  配置研究画像 (1a/1b/1c)
                </button>
              </div>
            </div>
          ) : (
            <>
              {digest.briefing && (
                <section className="briefing-card">
                  <div className="briefing-header">
                    <span className="briefing-title">今日执行简报</span>
                    <span className="briefing-meta">
                      公告日 {digest.announcement_date || digest.date} · 核心{' '}
                      {digest.tiers?.tier1?.length || 0} · 跨区 {digest.tiers?.tier2?.length || 0} ·
                      跨界 {digest.tiers?.tier3?.length || 0}
                    </span>
                  </div>
                  <div className="briefing-body">{digest.briefing}</div>
                </section>
              )}

              <div className="filter-bar">
                <div className="pill-group">
                  {(
                    [
                      ['all', `全部 (${(digest.tiers?.tier1?.length || 0) + (digest.tiers?.tier2?.length || 0) + (digest.tiers?.tier3?.length || 0)})`],
                      ['tier1', `Tier 1 核心 str-el (${digest.tiers?.tier1?.length || 0})`],
                      ['tier2', `Tier 2 跨区相关 (${digest.tiers?.tier2?.length || 0})`],
                      ['tier3', `Tier 3 跨界重磅 (${digest.tiers?.tier3?.length || 0})`],
                    ] as Array<[TierFilter, string]>
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      className={`pill ${tierFilter === key ? 'active' : ''}`}
                      onClick={() => setTierFilter(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <input
                  type="search"
                  className="text-input search-input"
                  placeholder="搜索标题、作者、关键词、arXiv ID..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>

              {showT1 && filteredTiers.tier1.length > 0 && (
                <section className="tier-section">
                  <div className="tier-heading">
                    <span className="tier-dot t1" />
                    <span className="tier-title">Tier 1 · 核心区 (cond-mat.str-el)</span>
                    <span className="tier-desc">与你当前研究、既往出版与 Zotero 高度相关</span>
                  </div>
                  <div className="paper-list">
                    {filteredTiers.tier1.map((p) => renderPaperCard(p, 'tier1', digest.date))}
                  </div>
                </section>
              )}

              {showT2 && filteredTiers.tier2.length > 0 && (
                <section className="tier-section">
                  <div className="tier-heading">
                    <span className="tier-dot t2" />
                    <span className="tier-title">Tier 2 · 跨区潜在相关</span>
                    <span className="tier-desc">其他 cond-mat / quant-ph / hep-th 中值得关注的高质量工作</span>
                  </div>
                  <div className="paper-list">
                    {filteredTiers.tier2.map((p) => renderPaperCard(p, 'tier2', digest.date))}
                  </div>
                </section>
              )}

              {showT3 && filteredTiers.tier3.length > 0 && (
                <section className="tier-section">
                  <div className="tier-heading">
                    <span className="tier-dot t3" />
                    <span className="tier-title">Tier 3 · 跨界重磅突破</span>
                    <span className="tier-desc">主研究领域之外，具有高影响力或范式潜力的文章</span>
                  </div>
                  <div className="paper-list">
                    {filteredTiers.tier3.map((p) => renderPaperCard(p, 'tier3', digest.date))}
                  </div>
                </section>
              )}
            </>
          )}
        </>
      )}

      {activeTab === 'bookmarks' && (
        <section>
          {bookmarks.length === 0 ? (
            <div className="empty-state">
              <h3>暂无收藏论文</h3>
              <p>阅读日报时点击任意卡片上的「☆ 收藏」，即可归档到这里方便后续精读或导入 Zotero。</p>
            </div>
          ) : (
            <div className="paper-list">
              {bookmarks.map((p) =>
                renderPaperCard(
                  p,
                  (p.tier as 'tier1' | 'tier2' | 'tier3') || 'tier1',
                  p.digest_date || activeDate || '',
                ),
              )}
            </div>
          )}
        </section>
      )}

      {activeTab === 'profile' && renderProfileTab()}

      {fallbackCopyPrompt && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.45)',
            display: 'grid',
            placeItems: 'center',
            zIndex: 60,
            padding: 16,
          }}
          onClick={() => setFallbackCopyPrompt(null)}
        >
          <div
            className="panel-card"
            style={{ width: '100%', maxWidth: 560, background: 'var(--bg-primary)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panel-header">
              <div className="panel-title">手动复制提问指令（Ctrl+C）</div>
              <button type="button" className="btn" onClick={() => setFallbackCopyPrompt(null)}>
                关闭
              </button>
            </div>
            <textarea
              className="textarea-input"
              rows={7}
              readOnly
              value={fallbackCopyPrompt}
              onFocus={(e) => e.currentTarget.select()}
              autoFocus
            />
          </div>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
