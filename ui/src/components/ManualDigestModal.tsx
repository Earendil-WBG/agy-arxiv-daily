import React, { useEffect, useMemo, useState } from 'react';
import { DayPicker, TZDate } from 'react-day-picker';
import { zhCN } from 'react-day-picker/locale';
import 'react-day-picker/style.css';
import {
  ARXIV_TIMEZONE,
  dateToArxivIso,
  formatArxivDateOption,
  getArxivUtcOffset,
  isArxivAnnouncementIsoDate,
  isoDateToArxivTzDate,
} from '../arxivDate';

interface ManualDigestModalProps {
  open: boolean;
  dates: string[];
  latestAnnouncementDate: string;
  canMessage: boolean;
  serverCanCreateChat: boolean;
  onClose: () => void;
  onViewDate: (dateStr: string) => void;
  onGenerateDate: (dateStr: string, isLatest: boolean, customPrompt?: string) => void;
}

export function buildManualDigestPrompt(targetDateStr: string, isLatest: boolean): string {
  const offset = getArxivUtcOffset(targetDateStr);
  return isLatest
    ? `请立即使用 arxiv-daily-digest 技能生成最新公告日（${targetDateStr} 8pm ${offset}，America/New_York）的 arXiv 每日摘要：调用 fetch_daily_candidates(force=true, target_date="${targetDateStr}") 获取候选论文与研究画像，保留返回的 date / announcement_date / announcement_at / announcement_timezone / announcement_utc_offset 元数据，通过 save_daily_digest(digest=..., mark_seen=true) 保存后调用 open_arxiv_daily(date="${targetDateStr}") 刷新面板。`
    : `请使用 arxiv-daily-digest 技能为历史公告日 ${targetDateStr} 8pm (${offset}, America/New_York) 补录/生成 arXiv 日报：调用 fetch_daily_candidates(force=true, target_date="${targetDateStr}") 按美东时间对应投稿截止窗口抓取该日论文，严格保留返回的 date / announcement_date / announcement_at / announcement_timezone / announcement_utc_offset 元数据，通过 save_daily_digest(digest=..., mark_seen=false) 保存（不覆盖最新进度游标），最后调用 open_arxiv_daily(date="${targetDateStr}") 刷新面板。`;
}

const MIN_CALENDAR_MONTH = new TZDate(2015, 0, 1, 12, 0, 0, ARXIV_TIMEZONE);

export function ManualDigestModal({
  open,
  dates,
  latestAnnouncementDate,
  canMessage,
  serverCanCreateChat,
  onClose,
  onViewDate,
  onGenerateDate,
}: ManualDigestModalProps) {
  const [selectedDateStr, setSelectedDateStr] = useState<string>(latestAnnouncementDate);
  const [displayMonth, setDisplayMonth] = useState<Date>(() =>
    isoDateToArxivTzDate(latestAnnouncementDate),
  );

  const isSelectedLatest = selectedDateStr === latestAnnouncementDate;
  const defaultPrompt = useMemo(
    () => buildManualDigestPrompt(selectedDateStr, isSelectedLatest),
    [selectedDateStr, isSelectedLatest],
  );
  const [promptDraft, setPromptDraft] = useState<string>(() =>
    buildManualDigestPrompt(latestAnnouncementDate, true),
  );

  useEffect(() => {
    if (open) {
      setSelectedDateStr(latestAnnouncementDate);
      setDisplayMonth(isoDateToArxivTzDate(latestAnnouncementDate));
    }
  }, [open, latestAnnouncementDate]);

  useEffect(() => {
    if (open) {
      setPromptDraft(defaultPrompt);
    }
  }, [open, defaultPrompt]);

  const latestTzDate = useMemo(
    () => isoDateToArxivTzDate(latestAnnouncementDate),
    [latestAnnouncementDate],
  );

  const selectedTzDate = useMemo(
    () => isoDateToArxivTzDate(selectedDateStr),
    [selectedDateStr],
  );

  const archivedSet = useMemo(() => new Set(dates), [dates]);

  const archivedTzDates = useMemo(
    () => dates.map((d) => isoDateToArxivTzDate(d)),
    [dates],
  );

  if (!open) return null;

  const isSelectedArchived = archivedSet.has(selectedDateStr);
  const isSelectedValid =
    isArxivAnnouncementIsoDate(selectedDateStr) && selectedDateStr <= latestAnnouncementDate;
  const selectedOffset = getArxivUtcOffset(selectedDateStr);
  const latestOffset = getArxivUtcOffset(latestAnnouncementDate);
  const canStartNewChat = canMessage || serverCanCreateChat;
  const isPromptModified = promptDraft !== defaultPrompt;
  const primaryActionLabel = canStartNewChat
    ? isSelectedArchived
      ? '新对话重新生成'
      : isSelectedLatest
        ? '新对话生成最新日报'
        : '新对话生成该日日报'
    : '复制生成指令';

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="panel-card modal-card calendar-modal-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="panel-header" style={{ marginBottom: 8 }}>
          <div>
            <div className="panel-title">手动生成 / 补录 arXiv 日报</div>
            <div className="panel-sub">
              选择目标公告日，抓取对应投稿窗口论文并生成个性化日报
            </div>
          </div>
          <button type="button" className="btn" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="calendar-tz-banner">
          <div>
            <strong>arXiv 发布基准时区：</strong>美东时间（<code>America/New_York</code> ·{' '}
            <code>UTC-5</code> / 夏令时 <code>UTC-4</code>），每周日至周四 <strong>8pm</strong>{' '}
            发布公告，周五、周六休刊。
          </div>
          <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <span>
              最新已公告批次：<strong>{latestAnnouncementDate} 8pm ({latestOffset})</strong>
            </span>
            {!isSelectedLatest && (
              <button
                type="button"
                className="btn"
                style={{ padding: '2px 8px', fontSize: 12 }}
                onClick={() => {
                  setSelectedDateStr(latestAnnouncementDate);
                  setDisplayMonth(latestTzDate);
                }}
              >
                跳回最新 ({formatArxivDateOption(latestAnnouncementDate)})
              </button>
            )}
          </div>
        </div>

        <div className="arxiv-calendar-wrap">
          <div className="arxiv-calendar">
            <DayPicker
              mode="single"
              timeZone={ARXIV_TIMEZONE}
              locale={zhCN}
              weekStartsOn={0}
              captionLayout="dropdown"
              month={displayMonth}
              onMonthChange={setDisplayMonth}
              startMonth={MIN_CALENDAR_MONTH}
              endMonth={latestTzDate}
              selected={selectedTzDate}
              onSelect={(day) => {
                if (!day) return;
                const iso = dateToArxivIso(day);
                if (isArxivAnnouncementIsoDate(iso) && iso <= latestAnnouncementDate) {
                  setSelectedDateStr(iso);
                }
              }}
              disabled={[{ dayOfWeek: [5, 6] }, { after: latestTzDate }]}
              modifiers={{ archived: archivedTzDates }}
            />
          </div>

          <div className="calendar-legend">
            <span className="legend-item">
              <span className="legend-dot-archived" /> 已有本地日报
            </span>
            <span className="legend-item">
              <span className="legend-dot-disabled" /> 周五/周六休刊或尚未公告
            </span>
          </div>
        </div>

        <div className="calendar-selection-bar">
          <div>
            <span style={{ color: 'var(--text-secondary)', fontSize: 12.5 }}>已选公告日：</span>
            <strong>
              {selectedDateStr} 8pm ({selectedOffset})
            </strong>
            {isSelectedLatest && (
              <span className="badge badge-t1" style={{ marginLeft: 6 }}>
                最新批次
              </span>
            )}
            {isSelectedArchived && (
              <span className="badge badge-t2" style={{ marginLeft: 6 }}>
                已存档
              </span>
            )}
          </div>
          {!isSelectedLatest && (
            <span style={{ fontSize: 11.5, color: 'var(--text-tertiary)' }}>
              历史日期将通过 arXiv API 按美东投稿截止窗口精确补录（不覆盖最新进度游标）
            </span>
          )}
        </div>

        {!canMessage && (
          <div className="calendar-prompt-box">
            <div className="calendar-prompt-head">
              <span>生成指令（可编辑）</span>
              {isPromptModified && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  style={{ padding: '2px 6px', fontSize: 11.5 }}
                  onClick={() => setPromptDraft(defaultPrompt)}
                >
                  恢复默认
                </button>
              )}
            </div>
            <textarea
              className="textarea-input calendar-prompt-textarea"
              rows={4}
              value={promptDraft}
              onChange={(e) => setPromptDraft(e.target.value)}
            />
            <div className="calendar-prompt-hint">
              {!serverCanCreateChat
                ? '左侧全页视图受 Antigravity 限制无法直接新建对话；可微调上方指令后点击复制，新建对话粘贴即可运行（或在任意对话右侧边栏打开以一键新对话生成）。'
                : '将使用上方指令在后台新建独立对话生成日报，生成进度可在左侧对话列表查看。'}
            </div>
          </div>
        )}

        <div className="action-group" style={{ justifyContent: 'flex-end', marginTop: 12 }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          {isSelectedArchived && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                onClose();
                onViewDate(selectedDateStr);
              }}
            >
              查看已有日报
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary"
            disabled={!isSelectedValid || (!canMessage && !promptDraft.trim())}
            onClick={() => {
              onClose();
              onGenerateDate(
                selectedDateStr,
                isSelectedLatest,
                !canMessage ? promptDraft.trim() : undefined,
              );
            }}
          >
            {primaryActionLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
