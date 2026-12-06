import React, { useMemo, useState } from 'react';
import { formatArxivDateOption } from '../arxivDate';
import {
  COMMON_ARXIV_CATEGORIES,
  COMMON_TIMEZONES,
  DISCIPLINE_PRESETS,
  MODEL_PRESET_OPTIONS,
  sanitizeConfigForExport,
  type DisciplinePreset,
} from '../presets';
import type {
  ApplyUpdateResult,
  ProfileConfig,
  ProfilePayload,
  PublicationItem,
  UpdateStatus,
} from '../types';

interface SettingsTabProps {
  profile: ProfilePayload | null;
  loading: boolean;
  saving: boolean;
  updateStatus: UpdateStatus | null;
  checkingUpdate: boolean;
  applyingUpdate: boolean;
  updateResult: ApplyUpdateResult | null;
  onChangeProfile: React.Dispatch<React.SetStateAction<ProfilePayload | null>>;
  onSaveProfile: (next: ProfilePayload) => Promise<void>;
  onRefreshZotero: (draftZotero: ProfileConfig['zotero']) => Promise<void>;
  onResetState: (opts: { clear_seen_ids: boolean; clear_last_announcement: boolean }) => Promise<void>;
  onSyncAutomation: (autoCfg: ProfileConfig['automation'], digestModel: string) => Promise<void>;
  onCheckUpdate: (force?: boolean) => Promise<void>;
  onApplyUpdate: () => Promise<void>;
  onOpenLink: (url?: string) => Promise<void>;
  onCopyText: (text: string) => Promise<boolean>;
  onShowToast: (msg: string) => void;
}

const ARXIV_CAT_RE = /^[a-zA-Z\-]+(\.[a-zA-Z\-]+)?$/;
const KNOWN_MODEL_VALUES = new Set(MODEL_PRESET_OPTIONS.map((o) => o.value));

function buildCronPreview(scheduleTime: string, timezone: string, weekdaysOnly: boolean): string {
  const m = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec((scheduleTime || '').trim());
  const hour = m ? Number(m[1]) : 16;
  const minute = m ? Number(m[2]) : 0;
  const dow = weekdaysOnly ? '1-5' : '*';
  const bare = `${minute} ${hour} * * ${dow}`;
  const tz = (timezone || '').trim();
  if (!tz || /\s/.test(tz)) {
    return bare;
  }
  return `CRON_TZ=${tz} ${bare}`;
}

export function SettingsTab({
  profile,
  loading,
  saving,
  updateStatus,
  checkingUpdate,
  applyingUpdate,
  updateResult,
  onChangeProfile,
  onSaveProfile,
  onRefreshZotero,
  onResetState,
  onSyncAutomation,
  onCheckUpdate,
  onApplyUpdate,
  onOpenLink,
  onCopyText,
  onShowToast,
}: SettingsTabProps) {
  const [primaryInput, setPrimaryInput] = useState('');
  const [secondaryInput, setSecondaryInput] = useState('');
  const [showApiKey, setShowApiKey] = useState(false);
  const [syncingAuto, setSyncingAuto] = useState(false);
  const [confirmResetMode, setConfirmResetMode] = useState<'lock' | 'all' | null>(null);
  const [exportIncludePersonal, setExportIncludePersonal] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importText, setImportText] = useState('');
  const [customDigestModelOpen, setCustomDigestModelOpen] = useState(false);
  const [customQaModelOpen, setCustomQaModelOpen] = useState(false);
  const [customTzOpen, setCustomTzOpen] = useState(false);

  const browserTz = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    } catch {
      return '';
    }
  }, []);

  if (loading || !profile) {
    return (
      <div className="empty-state">
        <h3>正在加载系统设置...</h3>
      </div>
    );
  }

  const { config, state, automation_status, zotero_preview, data_dir } = profile;
  const effUpdateStatus = updateStatus ?? profile.update_status ?? null;
  const arxivCfg = config.arxiv;
  const outputCfg = config.output;
  const zoteroCfg = config.zotero;
  const modelsCfg = config.models ?? { digest_model: '', qa_model: '' };
  const autoCfg = config.automation;

  const isCustomDigest =
    customDigestModelOpen ||
    (Boolean(modelsCfg.digest_model) && !KNOWN_MODEL_VALUES.has(modelsCfg.digest_model));
  const isCustomQa =
    customQaModelOpen ||
    (Boolean(modelsCfg.qa_model) && !KNOWN_MODEL_VALUES.has(modelsCfg.qa_model));

  const browserTzExtra =
    browserTz && !COMMON_TIMEZONES.some((tz) => tz.value === browserTz) ? browserTz : '';
  const knownTimezones = browserTzExtra
    ? [...COMMON_TIMEZONES.map((tz) => tz.value), browserTzExtra]
    : COMMON_TIMEZONES.map((tz) => tz.value);
  const isCustomTz =
    customTzOpen || (Boolean(autoCfg.timezone) && !knownTimezones.includes(autoCfg.timezone));

  const cronPreview = buildCronPreview(
    autoCfg.schedule_time,
    autoCfg.timezone,
    autoCfg.weekdays_only,
  );

  const patchConfig = (updater: (prevCfg: ProfileConfig) => ProfileConfig) => {
    onChangeProfile((prev) => (prev ? { ...prev, config: updater(prev.config) } : prev));
  };

  const applyPreset = (preset: DisciplinePreset) => {
    patchConfig((prevCfg) => ({
      ...prevCfg,
      arxiv: {
        ...prevCfg.arxiv,
        preset_id: preset.id,
        primary_categories: [...preset.primary_categories],
        secondary_categories: [...preset.secondary_categories],
        candidate_pool: { ...preset.candidate_pool },
      },
      output: {
        ...prevCfg.output,
        qa_focus_hint: preset.qa_focus_hint,
        qa_presets: [...preset.qa_presets],
      },
    }));
    onShowToast(`已套用「${preset.label}」预设（点击“保存设置”生效）`);
  };

  const addCategories = (tier: 'primary_categories' | 'secondary_categories', raw: string) => {
    const tokens = raw
      .split(/[\s,;，；]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (tokens.length === 0) return;

    const invalid = tokens.filter((t) => !ARXIV_CAT_RE.test(t));
    if (invalid.length > 0) {
      onShowToast(`分类格式有误: ${invalid.join(', ')}（示例: cs.LG 或 cond-mat.str-el）`);
      return;
    }

    patchConfig((prevCfg) => {
      const existing = prevCfg.arxiv[tier] || [];
      const merged = [...existing];
      for (const tok of tokens) {
        if (!merged.includes(tok)) merged.push(tok);
      }
      return {
        ...prevCfg,
        arxiv: {
          ...prevCfg.arxiv,
          preset_id: 'custom',
          [tier]: merged,
        },
      };
    });

    if (tier === 'primary_categories') setPrimaryInput('');
    else setSecondaryInput('');
  };

  const removeCategory = (tier: 'primary_categories' | 'secondary_categories', code: string) => {
    const existing = arxivCfg[tier] || [];
    if (tier === 'primary_categories' && existing.length <= 1) {
      onShowToast('Tier 1 核心分类至少需保留 1 个');
      return;
    }
    patchConfig((prevCfg) => ({
      ...prevCfg,
      arxiv: {
        ...prevCfg.arxiv,
        preset_id: 'custom',
        [tier]: (prevCfg.arxiv[tier] || []).filter((c) => c !== code),
      },
    }));
  };

  const toggleTier3Source = (sourceId: string) => {
    const current = arxivCfg.tier3_sources || [];
    const next = current.includes(sourceId)
      ? current.filter((s) => s !== sourceId)
      : [...current, sourceId];
    patchConfig((prevCfg) => ({
      ...prevCfg,
      arxiv: { ...prevCfg.arxiv, tier3_sources: next },
    }));
  };

  const qaPresets = [
    outputCfg.qa_presets?.[0] ?? '',
    outputCfg.qa_presets?.[1] ?? '',
    outputCfg.qa_presets?.[2] ?? '',
  ];

  const updateQaPreset = (idx: number, val: string) => {
    const next = [...qaPresets];
    next[idx] = val;
    patchConfig((prevCfg) => ({
      ...prevCfg,
      output: {
        ...prevCfg.output,
        qa_presets: next.map((s) => s.trim()).filter(Boolean),
      },
    }));
  };

  const handleModelSelectChange = (
    field: 'digest_model' | 'qa_model',
    val: string,
  ) => {
    const setOpen =
      field === 'digest_model' ? setCustomDigestModelOpen : setCustomQaModelOpen;
    if (val === '__custom__') {
      setOpen(true);
      patchConfig((prevCfg) => {
        const prevModels = prevCfg.models ?? { digest_model: '', qa_model: '' };
        const current = prevModels[field] ?? '';
        const nextVal = KNOWN_MODEL_VALUES.has(current) ? '' : current;
        return {
          ...prevCfg,
          models: { ...prevModels, [field]: nextVal },
        };
      });
    } else {
      setOpen(false);
      patchConfig((prevCfg) => ({
        ...prevCfg,
        models: { ...(prevCfg.models ?? { digest_model: '', qa_model: '' }), [field]: val },
      }));
    }
  };

  const handleTimezoneSelectChange = (val: string) => {
    if (val === '__custom__') {
      setCustomTzOpen(true);
      patchConfig((prevCfg) => {
        const current = prevCfg.automation.timezone || '';
        const nextTz = !current || knownTimezones.includes(current) ? '' : current;
        return {
          ...prevCfg,
          automation: { ...prevCfg.automation, timezone: nextTz },
        };
      });
    } else {
      setCustomTzOpen(false);
      patchConfig((prevCfg) => ({
        ...prevCfg,
        automation: { ...prevCfg.automation, timezone: val },
      }));
    }
  };

  const handleSaveModels = async () => {
    await onSaveProfile(profile);
    const currentDigestModel = modelsCfg.digest_model.trim() || null;
    const installedModel = automation_status?.model || null;
    if (automation_status?.installed && currentDigestModel !== installedModel) {
      await onSyncAutomation(autoCfg, modelsCfg.digest_model);
    }
  };

  const handleExportConfig = async () => {
    const payload: Record<string, unknown> = {
      schema_version: 1,
      exported_at: new Date().toISOString(),
      config: sanitizeConfigForExport(config),
    };
    if (exportIncludePersonal) {
      payload.publications = profile.publications;
      payload.current_research = profile.current_research;
    }
    const text = JSON.stringify(payload, null, 2);
    const ok = await onCopyText(text);
    if (ok) {
      onShowToast(
        exportIncludePersonal
          ? '已复制完整配置（已脱敏路径/密钥）'
          : '已复制脱敏后的通用配置 JSON 到剪贴板',
      );
    }
  };

  const handleImportSubmit = async () => {
    try {
      const parsed = JSON.parse(importText) as Record<string, unknown>;
      if (!parsed || typeof parsed !== 'object') {
        onShowToast('JSON 格式无效');
        return;
      }
      const rawCfg = (
        parsed.config && typeof parsed.config === 'object' ? parsed.config : parsed
      ) as Partial<ProfileConfig> & {
        automation?: Partial<ProfileConfig['automation']> & { default_model?: string };
      };

      if (
        !rawCfg.arxiv &&
        !rawCfg.output &&
        !rawCfg.weights &&
        !rawCfg.zotero &&
        !rawCfg.models &&
        !rawCfg.automation
      ) {
        onShowToast('未识别到有效配置字段（需要 config / arxiv / output 等字段）');
        return;
      }

      const incomingZ = (rawCfg.zotero || {}) as Partial<ProfileConfig['zotero']>;
      const incomingAuto = { ...(rawCfg.automation || {}) };
      const legacyDefaultModel =
        typeof incomingAuto.default_model === 'string' ? incomingAuto.default_model : undefined;
      delete incomingAuto.default_model;

      const currentModels = config.models ?? { digest_model: '', qa_model: '' };
      const incomingModels = (rawCfg.models || {}) as Partial<ProfileConfig['models']>;

      const mergedConfig: ProfileConfig = {
        weights: { ...config.weights, ...(rawCfg.weights || {}) },
        zotero: {
          ...config.zotero,
          ...incomingZ,
          // Preserve existing local credentials/path if imported share JSON stripped them
          sqlite_path: incomingZ.sqlite_path || config.zotero.sqlite_path,
          api_user_id: incomingZ.api_user_id || config.zotero.api_user_id,
          api_key: incomingZ.api_key || config.zotero.api_key,
        },
        arxiv: {
          ...config.arxiv,
          ...(rawCfg.arxiv || {}),
          candidate_pool: {
            ...config.arxiv.candidate_pool,
            ...((rawCfg.arxiv && rawCfg.arxiv.candidate_pool) || {}),
          },
        },
        output: {
          ...config.output,
          ...(rawCfg.output || {}),
        },
        models: {
          digest_model:
            incomingModels.digest_model ??
            (legacyDefaultModel !== undefined ? legacyDefaultModel : currentModels.digest_model),
          qa_model:
            incomingModels.qa_model ??
            (legacyDefaultModel !== undefined ? legacyDefaultModel : currentModels.qa_model),
        },
        automation: {
          ...config.automation,
          ...incomingAuto,
        },
      };

      const nextPayload: ProfilePayload = {
        ...profile,
        config: mergedConfig,
        publications: Array.isArray(parsed.publications)
          ? (parsed.publications as PublicationItem[])
          : profile.publications,
        current_research:
          typeof parsed.current_research === 'string'
            ? parsed.current_research
            : profile.current_research,
      };

      onChangeProfile(nextPayload);
      await onSaveProfile(nextPayload);
      setImportModalOpen(false);
      setImportText('');
      onShowToast('配置已导入并保存');
    } catch (err) {
      onShowToast(`导入失败: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleImportFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setImportText(reader.result);
      }
    };
    reader.readAsText(file);
  };

  const handleSyncAutoClick = async () => {
    setSyncingAuto(true);
    try {
      await onSyncAutomation(autoCfg, modelsCfg.digest_model);
    } finally {
      setSyncingAuto(false);
    }
  };

  return (
    <div className="profile-grid">
      <datalist id="arxiv-cat-options">
        {COMMON_ARXIV_CATEGORIES.map((c) => (
          <option key={c.code} value={c.code}>
            {c.label}
          </option>
        ))}
      </datalist>

      {/* Card 1: Feeds & Discipline Presets */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">订阅源与学科预设（arXiv & 跨界信号源）</div>
            <div className="panel-sub">
              选择预设一键填充对应学科分类与追问视角，或自由组合你的 Tier 1 / Tier 2 订阅分类
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => void onSaveProfile(profile)}
          >
            {saving ? '保存中...' : '保存全部设置'}
          </button>
        </div>

        <div style={{ marginBottom: 12 }}>
          <div className="field-label" style={{ marginBottom: 6 }}>
            学科快速预设
          </div>
          <div className="pill-group">
            {DISCIPLINE_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className={`pill ${arxivCfg.preset_id === preset.id ? 'active' : ''}`}
                onClick={() => applyPreset(preset)}
                title={preset.description}
              >
                {preset.label}
              </button>
            ))}
            {arxivCfg.preset_id === 'custom' && (
              <span className="pill active" style={{ cursor: 'default' }}>
                自定义
              </span>
            )}
          </div>
        </div>

        <div className="settings-subblock">
          <div className="field-label">Tier 1 核心分类（每日必扫并高权重排序）</div>
          <div className="tag-list">
            {(arxivCfg.primary_categories || []).map((cat) => (
              <span key={cat} className="tag-chip">
                {cat}
                <button
                  type="button"
                  className="tag-remove"
                  onClick={() => removeCategory('primary_categories', cat)}
                  aria-label={`移除 ${cat}`}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
          <div className="tag-add-row">
            <input
              type="text"
              list="arxiv-cat-options"
              className="text-input"
              placeholder="输入 arXiv 分类（如 cs.LG, cond-mat.str-el，支持逗号批量添加）"
              value={primaryInput}
              onChange={(e) => setPrimaryInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addCategories('primary_categories', primaryInput);
                }
              }}
            />
            <button
              type="button"
              className="btn"
              onClick={() => addCategories('primary_categories', primaryInput)}
            >
              + 添加
            </button>
          </div>
        </div>

        <div className="settings-subblock">
          <div className="field-label">Tier 2 跨区关联分类（留空可关闭 Tier 2）</div>
          <div className="tag-list">
            {(arxivCfg.secondary_categories || []).map((cat) => (
              <span key={cat} className="tag-chip">
                {cat}
                <button
                  type="button"
                  className="tag-remove"
                  onClick={() => removeCategory('secondary_categories', cat)}
                  aria-label={`移除 ${cat}`}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
          <div className="tag-add-row">
            <input
              type="text"
              list="arxiv-cat-options"
              className="text-input"
              placeholder="输入关联分类（如 quant-ph, stat.ML）"
              value={secondaryInput}
              onChange={(e) => setSecondaryInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addCategories('secondary_categories', secondaryInput);
                }
              }}
            />
            <button
              type="button"
              className="btn"
              onClick={() => addCategories('secondary_categories', secondaryInput)}
            >
              + 添加
            </button>
          </div>
        </div>

        <div className="settings-subblock">
          <div className="toggle-row">
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={Boolean(arxivCfg.tier3_enabled)}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    arxiv: { ...prevCfg.arxiv, tier3_enabled: e.target.checked },
                  }))
                }
              />
              <span>启用 Tier 3 · 跨界高影响力信号源</span>
            </label>

            {arxivCfg.tier3_enabled && (
              <div className="action-group">
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={(arxivCfg.tier3_sources || []).includes('huggingface_daily')}
                    onChange={() => toggleTier3Source('huggingface_daily')}
                  />
                  <span>HuggingFace Daily Papers</span>
                </label>
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={(arxivCfg.tier3_sources || []).includes('alphaxiv_trending')}
                    onChange={() => toggleTier3Source('alphaxiv_trending')}
                  />
                  <span>alphaXiv Hot</span>
                </label>
              </div>
            )}
          </div>

          <div className="form-grid" style={{ marginTop: 10, marginBottom: 0 }}>
            <label className="field-label">
              Tier 1 候选抓取池上限
              <input
                type="number"
                min={10}
                max={300}
                className="text-input"
                value={arxivCfg.candidate_pool?.max_tier1 ?? 75}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    arxiv: {
                      ...prevCfg.arxiv,
                      candidate_pool: {
                        ...prevCfg.arxiv.candidate_pool,
                        max_tier1: Number(e.target.value) || 75,
                      },
                    },
                  }))
                }
              />
            </label>
            <label className="field-label">
              Tier 2 候选抓取池上限
              <input
                type="number"
                min={10}
                max={300}
                className="text-input"
                value={arxivCfg.candidate_pool?.max_tier2 ?? 50}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    arxiv: {
                      ...prevCfg.arxiv,
                      candidate_pool: {
                        ...prevCfg.arxiv.candidate_pool,
                        max_tier2: Number(e.target.value) || 50,
                      },
                    },
                  }))
                }
              />
            </label>
            <label className="field-label">
              Tier 3 候选抓取池上限
              <input
                type="number"
                min={0}
                max={50}
                className="text-input"
                value={arxivCfg.candidate_pool?.max_tier3 ?? 18}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    arxiv: {
                      ...prevCfg.arxiv,
                      candidate_pool: {
                        ...prevCfg.arxiv.candidate_pool,
                        max_tier3: Number(e.target.value) || 0,
                      },
                    },
                  }))
                }
              />
            </label>
          </div>
        </div>
      </section>

      {/* Card 2: Output & Q&A Preferences */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">日报篇幅与论文追问偏好（Output & Q&A）</div>
            <div className="panel-sub">控制每日入选篇数、执行简报字数范围及论文卡片里的追问模板</div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => void onSaveProfile(profile)}
          >
            保存设置
          </button>
        </div>

        <div className="form-grid">
          <label className="field-label">
            Tier 1 每日精选上限
            <input
              type="number"
              min={1}
              max={30}
              className="text-input"
              value={outputCfg.max_tier1_papers}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  output: { ...prevCfg.output, max_tier1_papers: Number(e.target.value) || 1 },
                }))
              }
            />
          </label>
          <label className="field-label">
            Tier 2 每日精选上限
            <input
              type="number"
              min={0}
              max={20}
              className="text-input"
              value={outputCfg.max_tier2_papers}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  output: { ...prevCfg.output, max_tier2_papers: Number(e.target.value) || 0 },
                }))
              }
            />
          </label>
          <label className="field-label">
            Tier 3 每日精选上限
            <input
              type="number"
              min={0}
              max={10}
              className="text-input"
              value={outputCfg.max_tier3_papers}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  output: { ...prevCfg.output, max_tier3_papers: Number(e.target.value) || 0 },
                }))
              }
            />
          </label>
          <label className="field-label">
            简报最少字数
            <input
              type="number"
              min={50}
              max={1500}
              className="text-input"
              value={outputCfg.briefing_words_min}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  output: { ...prevCfg.output, briefing_words_min: Number(e.target.value) || 50 },
                }))
              }
            />
          </label>
          <label className="field-label">
            简报最多字数
            <input
              type="number"
              min={50}
              max={1500}
              className="text-input"
              value={outputCfg.briefing_words_max}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  output: { ...prevCfg.output, briefing_words_max: Number(e.target.value) || 400 },
                }))
              }
            />
          </label>
        </div>

        <label className="field-label" style={{ marginBottom: 10 }}>
          默认一键提问视角（留空自定义问题直接点“提问”时附带的指令）
          <textarea
            className="textarea-input"
            rows={4}
            value={outputCfg.qa_focus_hint}
            onChange={(e) =>
              patchConfig((prevCfg) => ({
                ...prevCfg,
                output: { ...prevCfg.output, qa_focus_hint: e.target.value },
              }))
            }
          />
        </label>

        <div className="field-label">
          论文卡片快捷提问胶囊（最多 3 条）
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4 }}>
            {qaPresets.map((presetVal, idx) => (
              <input
                key={idx}
                className="text-input"
                placeholder={`快捷提问 ${idx + 1}`}
                value={presetVal}
                onChange={(e) => updateQaPreset(idx, e.target.value)}
              />
            ))}
          </div>
        </div>
      </section>

      {/* Card 3: Zotero Connection */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">数据源底层连接（Zotero）</div>
            <div className="panel-sub">
              支持 macOS / Linux / Windows / WSL 自动只读拷贝 zotero.sqlite（绝不锁库），或使用 Zotero Web API
            </div>
          </div>
          <div className="action-group">
            <button
              type="button"
              className="btn"
              onClick={() => void onRefreshZotero(zoteroCfg)}
            >
              测试 / 刷新连接
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void onSaveProfile(profile)}
            >
              保存设置
            </button>
          </div>
        </div>

        <div style={{ marginBottom: 10 }}>
          {zotero_preview?.ok ? (
            <span className="status-ok">
              ● 已连接 ({zotero_preview.source}) · 共检测到 {zotero_preview.total_literature_count ?? 0} 篇文献
            </span>
          ) : (
            <span className="status-err">
              ● 未连接：{zotero_preview?.error || '请检查本地路径或配置 Web API'}
            </span>
          )}
        </div>

        <div className="form-grid" style={{ marginBottom: 0 }}>
          <label className="field-label">
            连接模式
            <select
              className="select-input"
              value={zoteroCfg.mode}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  zotero: { ...prevCfg.zotero, mode: e.target.value },
                }))
              }
            >
              <option value="auto">Auto（优先本地 SQLite，不可用时回退 API）</option>
              <option value="sqlite">仅本地 SQLite (macOS / Linux / WSL)</option>
              <option value="api">仅 Zotero Web API</option>
              <option value="disabled">停用 Zotero（仅用既往发表与当前研究）</option>
            </select>
          </label>

          <label className="field-label">
            本地 zotero.sqlite 路径（留空自动探测）
            <input
              className="text-input"
              placeholder="例如 ~/Zotero/zotero.sqlite 或 /mnt/c/Users/.../Zotero/zotero.sqlite"
              value={zoteroCfg.sqlite_path}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  zotero: { ...prevCfg.zotero, sqlite_path: e.target.value },
                }))
              }
            />
          </label>

          <label className="field-label">
            参与画像的最大近期文献数 (max_items)
            <input
              type="number"
              min={10}
              max={1000}
              className="text-input"
              value={zoteroCfg.max_items}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  zotero: { ...prevCfg.zotero, max_items: Number(e.target.value) || 150 },
                }))
              }
            />
          </label>

          <label className="field-label">
            Zotero Web API User ID（备用）
            <input
              className="text-input"
              placeholder="选填（纯数字 ID）"
              value={zoteroCfg.api_user_id}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  zotero: { ...prevCfg.zotero, api_user_id: e.target.value },
                }))
              }
            />
          </label>

          <label className="field-label">
            Zotero Web API Key（备用）
            <div style={{ display: 'flex', gap: 6 }}>
              <input
                type={showApiKey ? 'text' : 'password'}
                className="text-input"
                style={{ flex: 1 }}
                placeholder="选填"
                value={zoteroCfg.api_key}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    zotero: { ...prevCfg.zotero, api_key: e.target.value },
                  }))
                }
              />
              <button
                type="button"
                className="btn"
                onClick={() => setShowApiKey((v) => !v)}
              >
                {showApiKey ? '隐藏' : '显示'}
              </button>
            </div>
          </label>
        </div>
      </section>

      {/* Card 4: Model Preferences */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">模型偏好（Models）</div>
            <div className="panel-sub">
              分别配置每日日报生成（含定时任务）与论文追问新建对话所使用的模型档位或具体模型 ID
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving || syncingAuto}
            onClick={() => void handleSaveModels()}
          >
            {saving || syncingAuto ? '保存中...' : '保存设置'}
          </button>
        </div>

        <div className="form-grid" style={{ marginBottom: 0 }}>
          <label className="field-label">
            每日日报生成模型（定时任务 & 手动生成新对话）
            <select
              className="select-input"
              value={isCustomDigest ? '__custom__' : modelsCfg.digest_model}
              onChange={(e) => handleModelSelectChange('digest_model', e.target.value)}
            >
              {MODEL_PRESET_OPTIONS.map((opt) => (
                <option key={opt.value || 'host-default'} value={opt.value}>
                  {opt.label}
                </option>
              ))}
              <option value="__custom__">指定具体模型 ID...</option>
            </select>
            {isCustomDigest && (
              <input
                type="text"
                className="text-input"
                placeholder="输入模型 ID，例如 gemini-3.8-flash-high"
                value={modelsCfg.digest_model}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    models: {
                      ...(prevCfg.models ?? { digest_model: '', qa_model: '' }),
                      digest_model: e.target.value,
                    },
                  }))
                }
              />
            )}
          </label>

          <label className="field-label">
            论文追问新对话模型（「新对话提问」时使用）
            <select
              className="select-input"
              value={isCustomQa ? '__custom__' : modelsCfg.qa_model}
              onChange={(e) => handleModelSelectChange('qa_model', e.target.value)}
            >
              {MODEL_PRESET_OPTIONS.map((opt) => (
                <option key={opt.value || 'host-default'} value={opt.value}>
                  {opt.label}
                </option>
              ))}
              <option value="__custom__">指定具体模型 ID...</option>
            </select>
            {isCustomQa && (
              <input
                type="text"
                className="text-input"
                placeholder="输入模型 ID，例如 gemini-3.8-flash-high"
                value={modelsCfg.qa_model}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    models: {
                      ...(prevCfg.models ?? { digest_model: '', qa_model: '' }),
                      qa_model: e.target.value,
                    },
                  }))
                }
              />
            )}
          </label>
        </div>

        <div className="card-note">
          说明：此设置作用于定时自动任务与插件新建对话；在已有对话右侧边栏点「直接提问」时仍沿用该对话当前选中的模型。
        </div>
      </section>

      {/* Card 5: Scheduled Automation */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">定时自动任务（Automation）</div>
            <div className="panel-sub">
              配置 Antigravity 每日后台自动抓取、生成日报并同步写入 sidecar.json
            </div>
          </div>
          <div className="action-group">
            <button
              type="button"
              className="btn"
              disabled={syncingAuto}
              onClick={() => void handleSyncAutoClick()}
            >
              {syncingAuto ? '写入中...' : '写入 / 更新定时任务配置'}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void onSaveProfile(profile)}
            >
              保存设置
            </button>
          </div>
        </div>

        <div style={{ marginBottom: 10, fontSize: 12.5 }}>
          {automation_status?.installed ? (
            <span className="status-ok">
              ● 已安装定时配置 · Cron: <code>{automation_status.cron_expr || '未读取'}</code> · 模型:{' '}
              <code>{automation_status.model || '跟随宿主默认'}</code>
            </span>
          ) : (
            <span style={{ color: 'var(--text-secondary)' }}>
              ○ 尚未写入定时任务配置（点击右侧“写入 / 更新定时任务配置”即可生成）
            </span>
          )}
        </div>

        <div className="form-grid">
          <label className="field-label">
            每日定时触发时间
            <input
              type="time"
              className="text-input"
              value={autoCfg.schedule_time}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  automation: { ...prevCfg.automation, schedule_time: e.target.value },
                }))
              }
            />
          </label>

          <label className="field-label">
            触发时区
            <select
              className="select-input"
              value={isCustomTz ? '__custom__' : autoCfg.timezone}
              onChange={(e) => handleTimezoneSelectChange(e.target.value)}
            >
              <option value="">
                跟随本机当地时区（推荐：无论身在何处都按当地时间触发）
              </option>
              <optgroup label="常用固定时区">
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz.value} value={tz.value}>
                    {tz.label}
                  </option>
                ))}
                {browserTzExtra && (
                  <option value={browserTzExtra}>
                    固定：本机当前时区（{browserTzExtra}）
                  </option>
                )}
              </optgroup>
              <option value="__custom__">自定义 IANA 时区...</option>
            </select>
            {isCustomTz && (
              <input
                type="text"
                className="text-input"
                placeholder="输入标准 IANA 时区名，例如 Australia/Sydney"
                value={autoCfg.timezone}
                onChange={(e) =>
                  patchConfig((prevCfg) => ({
                    ...prevCfg,
                    automation: { ...prevCfg.automation, timezone: e.target.value },
                  }))
                }
              />
            )}
          </label>

          <label className="field-label">
            运行周期
            <select
              className="select-input"
              value={autoCfg.weekdays_only ? 'weekdays' : 'daily'}
              onChange={(e) =>
                patchConfig((prevCfg) => ({
                  ...prevCfg,
                  automation: {
                    ...prevCfg.automation,
                    weekdays_only: e.target.value === 'weekdays',
                  },
                }))
              }
            >
              <option value="daily">每天（arXiv 周五/周六 ET 休刊无更新时会自动跳过）</option>
              <option value="weekdays">仅工作日（周一至周五 Mon–Fri）</option>
            </select>
          </label>
        </div>

        <div className="cron-preview">
          <span>
            Cron 实时预览：<code>{cronPreview}</code>
          </span>
          <span className="field-hint">
            {autoCfg.timezone.trim()
              ? `固定时区模式（CRON_TZ=${autoCfg.timezone.trim()}）`
              : '当地时区模式（裸 5 段 Cron，随系统当地时间自动切换）'}
            {' · '}
            {modelsCfg.digest_model.trim()
              ? `定时生成模型：--model=${modelsCfg.digest_model.trim()}`
              : '定时生成模型：跟随宿主默认'}
          </span>
        </div>

        <div className="card-note">
          提示：首次启用或修改后，请确认在 Antigravity 左侧 <strong>Automations</strong> 面板中已开启{' '}
          <code>{automation_status?.display_name || 'Daily arXiv Research Digest'}</code>。
        </div>
      </section>

      {/* Card 6: Runtime State, Cache & Config Sharing */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">运行状态、缓存与配置分享（System & Data）</div>
            <div className="panel-sub">查看持久化状态、重置去重锁或导入导出配置分享给朋友</div>
          </div>
        </div>

        <div className="meta-grid">
          <div className="meta-item">
            <span className="meta-label">数据目录</span>
            <code className="meta-value">{data_dir || '未知'}</code>
          </div>
          <div className="meta-item">
            <span className="meta-label">最近处理公告日</span>
            <span className="meta-value">
              {state?.last_announcement_date ? formatArxivDateOption(state.last_announcement_date) : '暂无'}
            </span>
          </div>
          <div className="meta-item">
            <span className="meta-label">最近运行时间</span>
            <span className="meta-value">{state?.last_run_at || '暂无'}</span>
          </div>
          <div className="meta-item">
            <span className="meta-label">已去重论文数</span>
            <span className="meta-value">{state?.seen_count ?? 0} 篇</span>
          </div>
        </div>

        <div className="settings-subblock">
          <div className="field-label" style={{ marginBottom: 6 }}>
            更新锁与已读去重缓存维护（切换订阅分类后如需重新生成当期日报可使用）
          </div>
          <div className="action-group">
            {confirmResetMode === 'lock' ? (
              <>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={async () => {
                    setConfirmResetMode(null);
                    await onResetState({ clear_seen_ids: false, clear_last_announcement: true });
                  }}
                >
                  确认仅重置今日更新锁？
                </button>
                <button type="button" className="btn" onClick={() => setConfirmResetMode(null)}>
                  取消
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmResetMode('lock')}
              >
                重置今日更新锁（保留已读历史）
              </button>
            )}

            {confirmResetMode === 'all' ? (
              <>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={async () => {
                    setConfirmResetMode(null);
                    await onResetState({ clear_seen_ids: true, clear_last_announcement: true });
                  }}
                >
                  确认清空全部 {state?.seen_count ?? 0} 条缓存？
                </button>
                <button type="button" className="btn" onClick={() => setConfirmResetMode(null)}>
                  取消
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmResetMode('all')}
              >
                清空全部已读去重缓存并重置
              </button>
            )}
          </div>
        </div>

        <div className="settings-subblock">
          <div className="field-label" style={{ marginBottom: 6 }}>
            配置导出与导入（导出默认自动剔除 Zotero 本地路径、User ID 与 API Key）
          </div>
          <div className="toggle-row">
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={exportIncludePersonal}
                onChange={(e) => setExportIncludePersonal(e.target.checked)}
              />
              <span>同时包含个人研究画像（既往发表与当前研究）</span>
            </label>
            <div className="action-group">
              <button type="button" className="btn" onClick={() => void handleExportConfig()}>
                复制分享配置 JSON
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setImportText('');
                  setImportModalOpen(true);
                }}
              >
                导入配置 JSON...
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Section 6: Plugin Version & Updates */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">6. 版本与更新</div>
            <div className="panel-sub">
              每 12 小时自动静默检查 GitHub Releases，也可随时手动检查新版本
            </div>
          </div>
          <button
            type="button"
            className="btn"
            disabled={checkingUpdate || applyingUpdate}
            onClick={() => void onCheckUpdate(true)}
          >
            {checkingUpdate ? '检查中...' : '检查更新'}
          </button>
        </div>

        <div className="meta-grid">
          <div className="meta-item">
            <span className="meta-label">当前版本</span>
            <span className="meta-value">
              {effUpdateStatus?.current_version ? `v${effUpdateStatus.current_version}` : '未知'}
            </span>
          </div>
          <div className="meta-item">
            <span className="meta-label">安装方式</span>
            <span className="meta-value">
              {effUpdateStatus?.install_mode === 'git' ? 'Git 源码安装（开发模式）' : '预打包发行版'}
            </span>
          </div>
          <div className="meta-item">
            <span className="meta-label">最新版本</span>
            <span className="meta-value">
              {effUpdateStatus?.latest_version
                ? `v${effUpdateStatus.latest_version}`
                : effUpdateStatus?.message || '暂未检查'}
            </span>
          </div>
          <div className="meta-item">
            <span className="meta-label">最近检查时间</span>
            <span className="meta-value">
              {effUpdateStatus?.checked_at
                ? new Date(effUpdateStatus.checked_at).toLocaleString()
                : '尚未检查'}
            </span>
          </div>
        </div>

        {effUpdateStatus?.error && (
          <div className="card-note" style={{ color: 'var(--danger)' }}>
            {effUpdateStatus.error}
          </div>
        )}

        {effUpdateStatus?.update_available && effUpdateStatus.latest_version && (
          <div className="update-banner">
            <div className="update-banner-head">
              <div>
                <strong>发现新版本 v{effUpdateStatus.latest_version}</strong>
                {effUpdateStatus.published_at && (
                  <span className="field-hint" style={{ marginLeft: 8 }}>
                    发布于 {new Date(effUpdateStatus.published_at).toLocaleDateString()}
                  </span>
                )}
              </div>
              {effUpdateStatus.release_url && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => void onOpenLink(effUpdateStatus.release_url || undefined)}
                >
                  查看发布说明 ↗
                </button>
              )}
            </div>

            {effUpdateStatus.release_notes && (
              <pre className="update-notes-box">{effUpdateStatus.release_notes}</pre>
            )}

            <div className="action-group" style={{ marginTop: 8 }}>
              {effUpdateStatus.can_self_update ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={applyingUpdate || checkingUpdate}
                  onClick={() => void onApplyUpdate()}
                >
                  {applyingUpdate
                    ? '正在下载并校验更新...'
                    : `立即更新到 v${effUpdateStatus.latest_version}`}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={async () => {
                    const cmd =
                      effUpdateStatus.manual_update_cmd ||
                      'git pull && ./scripts/install.sh';
                    const ok = await onCopyText(cmd);
                    onShowToast(ok ? '已复制源码更新命令' : '请从弹窗复制命令');
                  }}
                >
                  复制源码更新命令
                </button>
              )}
            </div>

            <div className="card-note" style={{ marginTop: 6 }}>
              {effUpdateStatus.can_self_update
                ? '个人研究画像、Zotero 配置与历史日报保存在独立数据目录，更新程序文件不会影响任何个人数据。'
                : '当前为 Git 源码安装，已禁止压缩包覆盖以防丢失本地修改；请在仓库目录执行 git pull && ./scripts/install.sh 更新。'}
            </div>
          </div>
        )}

        {updateResult && (
          <div className={updateResult.ok ? 'update-success-banner' : 'update-error-banner'}>
            {updateResult.message || updateResult.error}
          </div>
        )}
      </section>

      {importModalOpen && (
        <div className="modal-backdrop" onClick={() => setImportModalOpen(false)}>
          <div className="panel-card modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="panel-header">
              <div>
                <div className="panel-title">导入配置 JSON</div>
                <div className="panel-sub">
                  选择本地 .json 文件或粘贴朋友分享的配置 JSON（会保留你本机已填的 Zotero 路径与密钥）
                </div>
              </div>
              <button type="button" className="btn" onClick={() => setImportModalOpen(false)}>
                关闭
              </button>
            </div>
            <div style={{ marginBottom: 10 }}>
              <input type="file" accept=".json,application/json" onChange={handleImportFile} />
            </div>
            <textarea
              className="textarea-input"
              rows={9}
              placeholder='粘贴配置 JSON 内容，例如 {"config": { "arxiv": ... }}'
              value={importText}
              onChange={(e) => setImportText(e.target.value)}
            />
            <div className="action-group" style={{ justifyContent: 'flex-end', marginTop: 10 }}>
              <button type="button" className="btn" onClick={() => setImportModalOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!importText.trim() || saving}
                onClick={() => void handleImportSubmit()}
              >
                {saving ? '导入中...' : '校验并导入保存'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
