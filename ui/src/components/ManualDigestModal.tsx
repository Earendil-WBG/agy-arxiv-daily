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
  onClose: () => void;
  onViewDate: (dateStr: string) => void;
  onGenerateDate: (dateStr: string, isLatest: boolean) => void;
}

const MIN_CALENDAR_MONTH = new TZDate(2015, 0, 1, 12, 0, 0, ARXIV_TIMEZONE);

export function ManualDigestModal({
  open,
  dates,
  latestAnnouncementDate,
  onClose,
  onViewDate,
  onGenerateDate,
}: ManualDigestModalProps) {
  const [selectedDateStr, setSelectedDateStr] = useState<string>(latestAnnouncementDate);
  const [displayMonth, setDisplayMonth] = useState<Date>(() =>
    isoDateToArxivTzDate(latestAnnouncementDate),
  );

  useEffect(() => {
    if (open) {
      setSelectedDateStr(latestAnnouncementDate);
      setDisplayMonth(isoDateToArxivTzDate(latestAnnouncementDate));
    }
  }, [open, latestAnnouncementDate]);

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
  const isSelectedLatest = selectedDateStr === latestAnnouncementDate;
  const isSelectedValid =
    isArxivAnnouncementIsoDate(selectedDateStr) && selectedDateStr <= latestAnnouncementDate;
  const selectedOffset = getArxivUtcOffset(selectedDateStr);
  const latestOffset = getArxivUtcOffset(latestAnnouncementDate);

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
            disabled={!isSelectedValid}
            onClick={() => {
              onClose();
              onGenerateDate(selectedDateStr, isSelectedLatest);
            }}
          >
            {isSelectedArchived
              ? '重新生成该日日报'
              : isSelectedLatest
                ? '生成最新日报'
                : '生成该日日报'}
          </button>
        </div>
      </div>
    </div>
  );
}
