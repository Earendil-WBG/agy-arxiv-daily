import React, { useState } from 'react';
import { DISCIPLINE_PRESETS, getPresetById } from '../presets';
import type { ProfileConfig, ProfilePayload, PublicationItem } from '../types';

interface ProfileTabProps {
  profile: ProfilePayload | null;
  loading: boolean;
  saving: boolean;
  onChangeProfile: React.Dispatch<React.SetStateAction<ProfilePayload | null>>;
  onSaveProfile: (next: ProfilePayload) => Promise<void>;
  onGoSettings: () => void;
  onShowToast: (msg: string) => void;
}

export function ProfileTab({
  profile,
  loading,
  saving,
  onChangeProfile,
  onSaveProfile,
  onGoSettings,
  onShowToast,
}: ProfileTabProps) {
  const [confirmTemplate, setConfirmTemplate] = useState(false);

  if (loading || !profile) {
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

  const currentPreset = getPresetById(config.arxiv?.preset_id) ?? DISCIPLINE_PRESETS[0];
  const filterMode = config.zotero.filter_mode === 'include' ? 'include' : 'exclude';

  const updateWeight = (key: keyof ProfileConfig['weights'], val: number) => {
    onChangeProfile((prev) =>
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

  const setZoteroFilterMode = (nextMode: 'exclude' | 'include') => {
    onChangeProfile((prev) =>
      prev
        ? {
            ...prev,
            config: {
              ...prev.config,
              zotero: { ...prev.config.zotero, filter_mode: nextMode },
            },
          }
        : prev,
    );
  };

  const toggleCollectionChip = (colName: string) => {
    const targetField = filterMode === 'include' ? 'included_collections' : 'excluded_collections';
    const current = config.zotero[targetField] || [];
    const exists = current.some((c) => c.toLowerCase() === colName.toLowerCase());
    const nextList = exists
      ? current.filter((c) => c.toLowerCase() !== colName.toLowerCase())
      : [...current, colName];
    onChangeProfile((prev) =>
      prev
        ? {
            ...prev,
            config: {
              ...prev.config,
              zotero: { ...prev.config.zotero, [targetField]: nextList },
            },
          }
        : prev,
    );
  };

  const applySampleTemplate = () => {
    if (current_research.trim() && !confirmTemplate) {
      setConfirmTemplate(true);
      return;
    }
    setConfirmTemplate(false);
    onChangeProfile((prev) =>
      prev ? { ...prev, current_research: currentPreset.sample_1c_markdown } : prev,
    );
    onShowToast(`已填入「${currentPreset.label}」1c 参考模板（记得点击保存）`);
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
    onChangeProfile((prev) =>
      prev ? { ...prev, publications: [...prev.publications, nextPub] } : prev,
    );
  };

  const updatePub = (idx: number, patch: Partial<PublicationItem>) => {
    onChangeProfile((prev) => {
      if (!prev) return prev;
      const copy = [...prev.publications];
      copy[idx] = { ...copy[idx], ...patch };
      return { ...prev, publications: copy };
    });
  };

  const removePub = (idx: number) => {
    onChangeProfile((prev) =>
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
            <div className="panel-sub">调整三个个人学术数据源在相关性排序中的相对权重</div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => void onSaveProfile(profile)}
          >
            {saving ? '保存中...' : '保存研究画像'}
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
            <div className="panel-title">1c · 当前研究方向（Markdown）</div>
            <div className="panel-sub">
              描述正在推进的课题、关注模型/任务、偏好方法与负向过滤词；在中文术语旁附带英文关键词可提高预筛选准确度
            </div>
          </div>
          <div className="action-group">
            {confirmTemplate ? (
              <>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={applySampleTemplate}
                >
                  确认覆盖当前内容？
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setConfirmTemplate(false)}
                >
                  取消
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn"
                onClick={applySampleTemplate}
                title={`使用「${currentPreset.label}」学科模板`}
              >
                填入「{currentPreset.label}」模板
              </button>
            )}
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void onSaveProfile(profile)}
            >
              保存 1c
            </button>
          </div>
        </div>
        <textarea
          className="textarea-input"
          rows={10}
          value={current_research}
          onChange={(e) =>
            onChangeProfile((prev) =>
              prev ? { ...prev, current_research: e.target.value } : prev,
            )
          }
        />
      </section>

      {/* 1b Past Publications */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">1b · 既往发表论文 ({publications.length})</div>
            <div className="panel-sub">录入你已发表或已完成的代表性论文，作为长期研究兴趣的高精度锚点</div>
          </div>
          <div className="action-group">
            <button type="button" className="btn" onClick={addPublication}>
              + 添加论文
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void onSaveProfile(profile)}
            >
              保存 1b
            </button>
          </div>
        </div>

        {publications.length === 0 ? (
          <div style={{ fontSize: 13, color: 'var(--text-tertiary)', padding: '8px 0' }}>
            暂未录入既往出版。点击“+ 添加论文”手动填写，或在对话中把论文标题 / arXiv ID 发给 Agent 协助补全。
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
                  placeholder="期刊 / 会议 (如 PRL, NeurIPS, Nature...)"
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

      {/* 1a Zotero Collections Scope */}
      <section className="panel-card">
        <div className="panel-header">
          <div>
            <div className="panel-title">1a · Zotero 文献分类纳入范围</div>
            <div className="panel-sub">
              选择哪些 Zotero 分类参与每日推荐画像（底层路径与 API 密钥请在「设置」中配置）
            </div>
          </div>
          <div className="action-group">
            <button type="button" className="btn" onClick={onGoSettings}>
              前往「设置」修改连接 →
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void onSaveProfile(profile)}
            >
              保存分类范围
            </button>
          </div>
        </div>

        <div className="panel-header" style={{ marginBottom: 8 }}>
          <div>
            {zotero_preview?.ok ? (
              <span className="status-ok">
                ● 已连接 ({zotero_preview.source}) · 共检测到 {zotero_preview.total_literature_count ?? 0} 篇文献
              </span>
            ) : (
              <span className="status-err">
                ● 未连接：{zotero_preview?.error || '请前往「设置」配置本地路径或 Web API'}
              </span>
            )}
          </div>

          <div className="pill-group">
            <button
              type="button"
              className={`pill ${filterMode === 'exclude' ? 'active' : ''}`}
              onClick={() => setZoteroFilterMode('exclude')}
            >
              排除模式（点击排除）
            </button>
            <button
              type="button"
              className={`pill ${filterMode === 'include' ? 'active' : ''}`}
              onClick={() => setZoteroFilterMode('include')}
            >
              仅包含模式（白名单）
            </button>
          </div>
        </div>

        {zotero_preview?.collections && zotero_preview.collections.length > 0 ? (
          <div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {filterMode === 'exclude'
                ? '点击分类标签切换排除状态（划线表示已排除，适合过滤非学术或临时归档文件夹）：'
                : '点击分类标签选择要纳入的文件夹（高亮表示纳入；若全部未选则默认不过滤）：'}
            </div>
            <div className="collection-chips">
              {zotero_preview.collections
                .filter((c) => c.count > 0)
                .map((c) => {
                  const isExcluded = (config.zotero.excluded_collections || []).some(
                    (ex) => ex.toLowerCase() === c.name.toLowerCase(),
                  );
                  const isIncluded = (config.zotero.included_collections || []).some(
                    (inc) => inc.toLowerCase() === c.name.toLowerCase(),
                  );
                  const cls =
                    filterMode === 'exclude'
                      ? `col-chip ${isExcluded ? 'excluded' : ''}`
                      : `col-chip ${isIncluded ? 'included' : ''}`;
                  return (
                    <button
                      key={String(c.id)}
                      type="button"
                      className={cls}
                      onClick={() => toggleCollectionChip(c.name)}
                    >
                      {filterMode === 'include' && isIncluded ? '✓ ' : ''}
                      {c.name} ({c.count})
                    </button>
                  );
                })}
            </div>
          </div>
        ) : (
          <div style={{ fontSize: 12.5, color: 'var(--text-tertiary)' }}>
            暂无可展示的 Zotero 分类目录。若尚未配置连接，请点击右上角「前往「设置」修改连接」。
          </div>
        )}
      </section>
    </div>
  );
}
