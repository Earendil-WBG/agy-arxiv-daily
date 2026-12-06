import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';
import { buildManualDigestPrompt, ManualDigestModal } from './components/ManualDigestModal';
import { ProfileTab } from './components/ProfileTab';
import { SettingsTab } from './components/SettingsTab';
import {
  formatArxivAnnouncementLabel,
  formatArxivDateOption,
  getArxivUtcOffset,
  getLatestArxivAnnouncementDateStr,
} from './arxivDate';
import { DISCIPLINE_PRESETS, formatCategoriesLabel } from './presets';
import type {
  ApplyUpdateResult,
  ArxivScheduleInfo,
  AutomationStatus,
  DigestData,
  DigestPaper,
  InitialPayload,
  ProfileConfig,
  ProfilePayload,
  ProfileStateInfo,
  PublicationItem,
  TabKey,
  TierFilter,
  TokenUsageStats,
  UpdateStatus,
  ZoteroPreview,
} from './types';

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

function formatModelLabel(rawModel?: string): string {
  const s = (rawModel || '').trim();
  if (!s) return 'unknown';
  const m = /^(.+)-(low|medium|high|max|minimal)$/i.exec(s);
  if (m) {
    return `${m[1]} (${m[2].toLowerCase()})`;
  }
  return s;
}

function formatModelsSummary(usage: TokenUsageStats): string {
  if (usage.models && usage.models.length > 1) {
    return usage.models.map((m) => formatModelLabel(m)).join(' + ');
  }
  return formatModelLabel(usage.models?.[0] || usage.primary_model);
}

function formatTokenCount(n?: number): string {
  if (typeof n !== 'number' || Number.isNaN(n) || n <= 0) return '0';
  if (n < 1000) return String(Math.round(n));
  if (n < 1_000_000) {
    const val = n >= 100_000 ? (n / 1000).toFixed(0) : (n / 1000).toFixed(1).replace(/\.0$/, '');
    return `${val}k`;
  }
  return `${(n / 1_000_000).toFixed(2).replace(/\.00$/, '')}M`;
}

function buildTokenUsageTooltip(usage: TokenUsageStats): string {
  const inp = usage.input_tokens || 0;
  const cache = usage.cache_read_tokens || 0;
  const out = usage.output_tokens || 0;
  const totalIn = inp + cache;
  const hitRate = totalIn > 0 ? Math.round((cache / totalIn) * 100) : 0;
  const lines = [
    `Model: ${formatModelsSummary(usage)}`,
    `Input (uncached): ${inp.toLocaleString()} tokens`,
    `Cached: ${cache.toLocaleString()} tokens (hit rate ${hitRate}%)`,
    `Output: ${out.toLocaleString()} tokens`,
  ];
  if (typeof usage.steps === 'number' && usage.steps > 0) {
    lines.push(`Steps: ${usage.steps}`);
  }
  const byModel = usage.by_model;
  if (byModel && Object.keys(byModel).length > 1) {
    lines.push('Breakdown:');
    for (const [m, stats] of Object.entries(byModel)) {
      lines.push(
        `  - ${formatModelLabel(m)}: Input ${stats.input_tokens.toLocaleString()} / Cached ${stats.cache_read_tokens.toLocaleString()} / Output ${stats.output_tokens.toLocaleString()} (${stats.steps} steps)`,
      );
    }
  }
  return lines.join('\n');
}

function buildAskPrompt(
  paper: DigestPaper,
  customQuestion?: string,
  qaFocusHint?: string,
): string {
  const url = paper.arxiv_url || `https://arxiv.org/abs/${paper.arxiv_id}`;
  const header = `请帮我深入解读这篇论文：《${paper.title}》(arXiv:${paper.arxiv_id}, ${url})。\n必要时请调用 fetch_paper_details 读取它的详细正文。`;
  if (customQuestion && customQuestion.trim()) {
    return `${header}\n\n我的具体问题是：${customQuestion.trim()}`;
  }
  const focus =
    qaFocusHint?.trim() || DISCIPLINE_PRESETS[0].qa_focus_hint;
  return `${header}\n\n请${focus.startsWith('重点') ? '' : '重点分析：\n'}${focus}`;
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
  const [initialConfig, setInitialConfig] = useState<ProfileConfig | null>(null);
  const [arxivSchedule, setArxivSchedule] = useState<ArxivScheduleInfo | null>(null);
  const [loadingDigest, setLoadingDigest] = useState(false);
  const [manualModalOpen, setManualModalOpen] = useState(false);

  // Filters & card states
  const [tierFilter, setTierFilter] = useState<TierFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [questionDrafts, setQuestionDrafts] = useState<Record<string, string>>({});

  // Profile & Settings state
  const [profile, setProfile] = useState<ProfilePayload | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);

  // Plugin update state
  const [updateStatus, setUpdateStatus] = useState<UpdateStatus | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [applyingUpdate, setApplyingUpdate] = useState(false);
  const [updateResult, setUpdateResult] = useState<ApplyUpdateResult | null>(null);
  const silentUpdateCheckedRef = useRef(false);

  // Toast notification
  const [toast, setToast] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const activeConfig = profile?.config ?? initialConfig;
  const latestAnnouncementDate =
    arxivSchedule?.latest_announcement_date || getLatestArxivAnnouncementDateStr();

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
    if (payload.config) setInitialConfig(payload.config);
    if (payload.arxiv_schedule) setArxivSchedule(payload.arxiv_schedule);
    if (payload.server_capabilities?.can_create_conversation !== undefined) {
      setServerCanCreateChat(Boolean(payload.server_capabilities.can_create_conversation));
    }
    if (payload.update_status) {
      setUpdateStatus(payload.update_status);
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
    const app = new App({ name: 'arXiv Daily', version: '0.1.1' }, {});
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
    if (data) {
      setProfile(data);
      if (data.config) setInitialConfig(data.config);
      if (data.update_status) setUpdateStatus(data.update_status);
    }
  }, [callTool]);

  useEffect(() => {
    if (connected && (activeTab === 'profile' || activeTab === 'settings') && !profile) {
      void loadProfile();
    }
  }, [connected, activeTab, profile, loadProfile]);

  useEffect(() => {
    if (!connected || silentUpdateCheckedRef.current) return;
    const app = appRef.current;
    if (!app) return;
    silentUpdateCheckedRef.current = true;
    (async () => {
      try {
        const res = await app.callServerTool({
          name: 'app_check_update',
          arguments: { force: false },
        });
        const sc = res.structuredContent as { update_status?: UpdateStatus } | undefined;
        if (sc?.update_status) {
          setUpdateStatus(sc.update_status);
        }
      } catch {
        // Silent background check: ignore transient errors
      }
    })();
  }, [connected]);

  const handleCheckUpdate = useCallback(
    async (force = true) => {
      setCheckingUpdate(true);
      const res = await callTool<{ update_status?: UpdateStatus }>('app_check_update', { force });
      setCheckingUpdate(false);
      const next = res?.update_status;
      if (!next) return;
      setUpdateStatus(next);
      if (!next.ok) {
        showToast(next.error || '检查更新失败');
      } else if (next.update_available && next.latest_version) {
        showToast(`发现新版本 v${next.latest_version}`);
      } else {
        showToast(next.message || `当前已是最新版本 v${next.current_version}`);
      }
    },
    [callTool, showToast],
  );

  const handleApplyUpdate = useCallback(async () => {
    setApplyingUpdate(true);
    setUpdateResult(null);
    const res = await callTool<ApplyUpdateResult>('app_apply_update', {});
    setApplyingUpdate(false);
    if (!res) return;
    setUpdateResult(res);
    if (res.update_status) {
      setUpdateStatus(res.update_status);
    }
    if (res.ok) {
      showToast(res.restart_required ? `已更新至 v${res.new_version}，请重启 MCP 服务` : `已更新至 v${res.new_version}，重开面板即可生效`);
    } else {
      showToast(res.error || '更新失败');
    }
  }, [callTool, showToast]);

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
      const serverRes = await callTool<{ ok?: boolean }>('app_copy_to_clipboard', { text });
      if (serverRes?.ok) {
        return true;
      }

      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch {
        // continue to execCommand fallback
      }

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
      const text = buildAskPrompt(
        paper,
        customQuestion,
        activeConfig?.output?.qa_focus_hint,
      );
      const model = activeConfig?.models?.qa_model ?? '';
      const app = appRef.current;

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

      if (serverCanCreateChat) {
        const title = `arXiv:${paper.arxiv_id} · ${paper.title.slice(0, 60)}`;
        const created = await callTool<{ ok?: boolean; conversation_id?: string; error?: string }>(
          'app_start_new_chat',
          { title, prompt: text, model },
        );
        if (created?.ok) {
          showToast(`已创建新对话「arXiv:${paper.arxiv_id}」，请在左侧对话列表查看`);
          return;
        }
      }

      const copied = await copyTextReliably(text);
      if (copied) {
        showToast('已复制提问指令到剪贴板，在左侧输入框 Ctrl+V 即可提问');
      } else {
        showToast('请从下方弹窗复制提问指令');
      }
    },
    [activeConfig, canMessage, serverCanCreateChat, callTool, copyTextReliably, showToast],
  );

  const handleRunManualDigest = useCallback(
    async (targetDateStr: string, isLatest: boolean, customPrompt?: string) => {
      const offset = getArxivUtcOffset(targetDateStr);
      const prompt = customPrompt?.trim() || buildManualDigestPrompt(targetDateStr, isLatest);
      const model = activeConfig?.models?.digest_model ?? '';
      const app = appRef.current;

      if (app && canMessage) {
        try {
          const payload: Record<string, unknown> = {
            role: 'user',
            content: [{ type: 'text', text: prompt }],
            _meta: {
              'com.google.antigravity/message': { target: 'new' },
            },
          };
          await app.sendMessage(payload as Parameters<App['sendMessage']>[0]);
          showToast(`已在新对话中发起 ${targetDateStr} (${offset}) 日报生成`);
          return;
        } catch {
          // fallback
        }
      }
      if (serverCanCreateChat) {
        const created = await callTool<{ ok?: boolean }>('app_start_new_chat', {
          title: `arXiv Daily ${targetDateStr} (${offset}) 日报生成`,
          prompt,
          model,
        });
        if (created?.ok) {
          showToast(`已创建新对话生成 ${targetDateStr} (${offset}) 日报，请在左侧对话列表查看`);
          return;
        }
      }
      const copied = await copyTextReliably(prompt);
      if (copied) {
        showToast('已复制运行指令到剪贴板，粘贴到任意对话即可触发');
      } else {
        showToast('请从弹窗复制运行指令');
      }
    },
    [activeConfig, canMessage, serverCanCreateChat, callTool, copyTextReliably, showToast],
  );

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
        setInitialConfig(res.config);
        showToast('配置已保存');
      }
    },
    [callTool, showToast],
  );

  const handleRefreshZotero = useCallback(
    async (draftZotero: ProfileConfig['zotero']) => {
      const res = await callTool<{ zotero_preview: ZoteroPreview }>('app_refresh_zotero', {
        zotero_config: draftZotero,
      });
      if (res?.zotero_preview) {
        setProfile((prev) => (prev ? { ...prev, zotero_preview: res.zotero_preview } : prev));
        showToast(res.zotero_preview.ok ? 'Zotero 连接正常，已刷新' : 'Zotero 连接失败');
      }
    },
    [callTool, showToast],
  );

  const handleResetState = useCallback(
    async (opts: { clear_seen_ids: boolean; clear_last_announcement: boolean }) => {
      const res = await callTool<{ ok?: boolean; state?: ProfileStateInfo }>('app_reset_state', opts);
      if (res?.ok && res.state) {
        setProfile((prev) => (prev ? { ...prev, state: res.state } : prev));
        showToast(opts.clear_seen_ids ? '已清空已读去重缓存并重置更新锁' : '已重置今日更新锁');
      }
    },
    [callTool, showToast],
  );

  const handleSyncAutomation = useCallback(
    async (autoCfg: ProfileConfig['automation'], digestModel: string) => {
      const res = await callTool<{
        ok?: boolean;
        config?: ProfileConfig;
        automation_status?: AutomationStatus;
      }>('app_sync_automation', {
        schedule_time: autoCfg.schedule_time,
        timezone_name: autoCfg.timezone,
        weekdays_only: autoCfg.weekdays_only,
        digest_model: digestModel,
      });
      if (res?.ok) {
        setProfile((prev) =>
          prev
            ? {
                ...prev,
                config: res.config ?? prev.config,
                automation_status: res.automation_status ?? prev.automation_status,
              }
            : prev,
        );
        if (res.config) setInitialConfig(res.config);
        showToast('定时任务配置已写入（请在 Automations 面板中确认开启）');
      }
    },
    [callTool, showToast],
  );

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

  const primaryCats = activeConfig?.arxiv?.primary_categories;
  const secondaryCats = activeConfig?.arxiv?.secondary_categories;
  const primaryLabel = formatCategoriesLabel(primaryCats, 2);
  const secondaryLabel =
    secondaryCats && secondaryCats.length > 0
      ? formatCategoriesLabel(secondaryCats, 3)
      : '跨学科关联分区';
  const qaPresets =
    activeConfig?.output?.qa_presets && activeConfig.output.qa_presets.length > 0
      ? activeConfig.output.qa_presets
      : DISCIPLINE_PRESETS[0].qa_presets;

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
        ? 'Tier 1 · 核心'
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
                    <span>Zotero 文献库</span>
                    <span>{clampPct(attr.zotero_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill zotero"
                      style={{ width: `${clampPct(attr.zotero_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.zotero_reason || '与 Zotero 已有收藏关联较弱'}
                  </div>
                </div>

                <div className="attr-card">
                  <div className="attr-head">
                    <span>既往发表</span>
                    <span>{clampPct(attr.publications_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill publications"
                      style={{ width: `${clampPct(attr.publications_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.publications_reason || '尚未录入既往发表或与既往工作关联较弱'}
                  </div>
                </div>

                <div className="attr-card">
                  <div className="attr-head">
                    <span>当前研究</span>
                    <span>{clampPct(attr.current_research_score)}%</span>
                  </div>
                  <div className="attr-bar">
                    <div
                      className="attr-fill current-research"
                      style={{ width: `${clampPct(attr.current_research_score)}%` }}
                    />
                  </div>
                  <div className="attr-text">
                    {attr.current_research_reason || '与当前研究方向关联较弱'}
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
                    （当前为独立视图或空白新对话页，点击将复制到剪贴板；在已创建对话的右侧边栏打开即可一键直发）
                  </span>
                )}
              </div>
              <div className="qa-chips">
                {qaPresets.map((preset) => (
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
                  placeholder="输入你想问的具体问题（留空则按设置的默认视角全面解读）..."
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
              {primaryLabel} 个性化追踪 · Zotero / 既往发表 / 当前研究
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
                  {formatArxivDateOption(d)}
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
            <button
              type="button"
              className={`tab-btn ${activeTab === 'settings' ? 'active' : ''}`}
              onClick={() => setActiveTab('settings')}
              title={
                updateStatus?.update_available && updateStatus.latest_version
                  ? `发现新版本 v${updateStatus.latest_version}`
                  : undefined
              }
            >
              设置
              {updateStatus?.update_available && (
                <span
                  className="tab-badge-dot"
                  aria-label={
                    updateStatus.latest_version
                      ? `发现新版本 v${updateStatus.latest_version}`
                      : '有可用更新'
                  }
                />
              )}
            </button>
          </div>

          <button
            type="button"
            className="btn"
            onClick={() => setManualModalOpen(true)}
            title="选择公告日期手动生成或补录过往日报"
          >
            <svg
              width={14}
              height={14}
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
              <line x1="16" y1="2" x2="16" y2="6" />
              <line x1="8" y1="2" x2="8" y2="6" />
              <line x1="3" y1="10" x2="21" y2="10" />
            </svg>
            <span>手动生成</span>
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
                先在「设置」里选择你的学科订阅分类并检查 Zotero 连接，并在「研究画像」中填写既往发表与当前研究方向，然后即可立即试跑第一期日报。
              </p>
              <div className="action-group" style={{ justifyContent: 'center' }}>
                <button type="button" className="btn btn-primary" onClick={() => setManualModalOpen(true)}>
                  立即生成第一期日报
                </button>
                <button type="button" className="btn" onClick={() => setActiveTab('profile')}>
                  配置研究画像
                </button>
                <button type="button" className="btn" onClick={() => setActiveTab('settings')}>
                  打开系统设置
                </button>
              </div>
            </div>
          ) : (
            <>
              {digest.briefing && (
                <section className="briefing-card">
                  <div className="briefing-header">
                    <span className="briefing-title">
                      {digest.date === latestAnnouncementDate ? '今日执行简报' : '执行简报'}
                    </span>
                    <span className="briefing-meta">
                      公告日 {formatArxivAnnouncementLabel(digest)} · 核心{' '}
                      {digest.tiers?.tier1?.length || 0} · 跨区 {digest.tiers?.tier2?.length || 0} ·
                      跨界 {digest.tiers?.tier3?.length || 0}
                    </span>
                  </div>
                  <div className="briefing-body">{digest.briefing}</div>
                  {digest.stats?.token_usage && (
                    <div
                      className="briefing-footer"
                      title={buildTokenUsageTooltip(digest.stats.token_usage)}
                    >
                      <span className="token-usage-model">
                        {formatModelsSummary(digest.stats.token_usage)}:
                      </span>
                      <span>
                        Input {formatTokenCount(digest.stats.token_usage.input_tokens)} / Cached{' '}
                        {formatTokenCount(digest.stats.token_usage.cache_read_tokens)} / Output{' '}
                        {formatTokenCount(digest.stats.token_usage.output_tokens)}
                      </span>
                    </div>
                  )}
                </section>
              )}

              <div className="filter-bar">
                <div className="pill-group">
                  {(
                    [
                      [
                        'all',
                        `全部 (${(digest.tiers?.tier1?.length || 0) + (digest.tiers?.tier2?.length || 0) + (digest.tiers?.tier3?.length || 0)})`,
                      ],
                      ['tier1', `Tier 1 核心 (${digest.tiers?.tier1?.length || 0})`],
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
                    <span className="tier-title">Tier 1 · 核心订阅 ({primaryLabel})</span>
                    <span className="tier-desc">与你当前研究、既往出版与 Zotero 文献高度相关</span>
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
                    <span className="tier-desc">{secondaryLabel} 中值得关注的高相关性工作</span>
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

      {activeTab === 'profile' && (
        <ProfileTab
          profile={profile}
          loading={loadingProfile}
          saving={savingProfile}
          onChangeProfile={setProfile}
          onSaveProfile={handleSaveProfile}
          onGoSettings={() => setActiveTab('settings')}
          onShowToast={showToast}
        />
      )}

      {activeTab === 'settings' && (
        <SettingsTab
          profile={profile}
          loading={loadingProfile}
          saving={savingProfile}
          updateStatus={updateStatus}
          checkingUpdate={checkingUpdate}
          applyingUpdate={applyingUpdate}
          updateResult={updateResult}
          onChangeProfile={setProfile}
          onSaveProfile={handleSaveProfile}
          onRefreshZotero={handleRefreshZotero}
          onResetState={handleResetState}
          onSyncAutomation={handleSyncAutomation}
          onCheckUpdate={handleCheckUpdate}
          onApplyUpdate={handleApplyUpdate}
          onOpenLink={handleOpenLink}
          onCopyText={copyTextReliably}
          onShowToast={showToast}
        />
      )}

      <ManualDigestModal
        open={manualModalOpen}
        dates={dates}
        latestAnnouncementDate={latestAnnouncementDate}
        canMessage={canMessage}
        serverCanCreateChat={serverCanCreateChat}
        onClose={() => setManualModalOpen(false)}
        onViewDate={(dateStr) => {
          setActiveTab('digest');
          void loadDigestDate(dateStr);
        }}
        onGenerateDate={(dateStr, isLatest, customPrompt) => {
          void handleRunManualDigest(dateStr, isLatest, customPrompt);
        }}
      />

      {fallbackCopyPrompt && (
        <div className="modal-backdrop" onClick={() => setFallbackCopyPrompt(null)}>
          <div className="panel-card modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="panel-header">
              <div className="panel-title">手动复制内容（Ctrl+C）</div>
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
