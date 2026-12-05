import { TZDate } from 'react-day-picker';
import type { DigestData } from './types';

export const ARXIV_TIMEZONE = 'America/New_York';

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_DATETIME_RE = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2})?(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?$/;

export function parseIsoParts(
  dateStr: string,
): { year: number; month: number; day: number } | null {
  const m = ISO_DATE_RE.exec((dateStr || '').trim());
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  return { year, month, day };
}

function nthSundayOfMonth(year: number, monthIndex: number, nth: number): number {
  const firstDow = new Date(Date.UTC(year, monthIndex, 1)).getUTCDay();
  const firstSunday = 1 + ((7 - firstDow) % 7);
  return firstSunday + (nth - 1) * 7;
}

function fallbackUsEasternOffset(year: number, month: number, day: number): string {
  // US DST: 2nd Sunday of March through 1st Sunday of November
  const marchDstStart = nthSundayOfMonth(year, 2, 2);
  const novDstEnd = nthSundayOfMonth(year, 10, 1);
  const mmdd = month * 100 + day;
  const startMmdd = 300 + marchDstStart;
  const endMmdd = 1100 + novDstEnd;
  // On 20:00 ET on transition days: March 2nd Sun is already EDT, Nov 1st Sun is already EST
  const isEdt = mmdd >= startMmdd && mmdd < endMmdd;
  return isEdt ? 'UTC-4' : 'UTC-5';
}

export function getArxivUtcOffset(dateStr: string): string {
  const parts = parseIsoParts(dateStr);
  if (!parts) return 'UTC-5';

  try {
    const ref = new TZDate(parts.year, parts.month - 1, parts.day, 20, 0, 0, ARXIV_TIMEZONE);
    const fmt = new Intl.DateTimeFormat('en-US', {
      timeZone: ARXIV_TIMEZONE,
      timeZoneName: 'shortOffset',
    });
    const tzPart = fmt.formatToParts(ref).find((p) => p.type === 'timeZoneName')?.value;
    if (tzPart) {
      const normalized = tzPart.replace(/^GMT/i, 'UTC').toUpperCase();
      if (/^UTC[+-]\d{1,2}(:\d{2})?$/.test(normalized)) {
        return normalized;
      }
      if (normalized === 'UTC') return 'UTC';
    }
  } catch {
    // Fallback below
  }

  return fallbackUsEasternOffset(parts.year, parts.month, parts.day);
}

export function formatArxivDateOption(dateStr: string): string {
  const clean = (dateStr || '').trim();
  if (!parseIsoParts(clean)) return clean;
  return `${clean} (${getArxivUtcOffset(clean)})`;
}

function formatHour12Label(hour24: number): string {
  if (hour24 === 0) return '12am';
  if (hour24 === 12) return '12pm';
  return hour24 > 12 ? `${hour24 - 12}pm` : `${hour24}am`;
}

function formatIsoOffsetTag(rawOffset: string | undefined, fallbackDate: string): string {
  if (!rawOffset) return getArxivUtcOffset(fallbackDate);
  if (rawOffset === 'Z') return 'UTC';
  const m = /^([+-])(\d{2}):(\d{2})$/.exec(rawOffset);
  if (!m) return getArxivUtcOffset(fallbackDate);
  const sign = m[1];
  const hours = Number(m[2]);
  const mins = Number(m[3]);
  if (hours === 0 && mins === 0) return 'UTC';
  return mins === 0 ? `UTC${sign}${hours}` : `UTC${sign}${hours}:${String(mins).padStart(2, '0')}`;
}

export function formatArxivAnnouncementLabel(
  digest: Pick<DigestData, 'date' | 'announcement_date' | 'announcement_at' | 'announcement_utc_offset'>,
): string {
  const baseDate = (digest.announcement_date || digest.date || '').trim();
  if (digest.announcement_at) {
    const m = ISO_DATETIME_RE.exec(digest.announcement_at.trim());
    if (m) {
      const datePart = m[1];
      const hourPart = Number(m[2]);
      const offsetLabel = formatIsoOffsetTag(m[4], datePart);
      return `${datePart} ${formatHour12Label(hourPart)} (${offsetLabel})`;
    }
  }
  const offset = digest.announcement_utc_offset || getArxivUtcOffset(baseDate);
  return `${baseDate} 8pm (${offset})`;
}

export function isoDateToArxivTzDate(dateStr: string): TZDate {
  const parts = parseIsoParts(dateStr);
  if (!parts) {
    const fallback = getLatestArxivAnnouncementDateStr();
    const fb = parseIsoParts(fallback)!;
    return new TZDate(fb.year, fb.month - 1, fb.day, 12, 0, 0, ARXIV_TIMEZONE);
  }
  return new TZDate(parts.year, parts.month - 1, parts.day, 12, 0, 0, ARXIV_TIMEZONE);
}

export function dateToArxivIso(d: Date): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: ARXIV_TIMEZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(d);
  const get = (t: string) => parts.find((p) => p.type === t)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

export function isArxivAnnouncementIsoDate(dateStr: string): boolean {
  if (!parseIsoParts(dateStr)) return false;
  const tzDate = isoDateToArxivTzDate(dateStr);
  const dow = tzDate.getDay();
  return dow >= 0 && dow <= 4; // Sun (0) through Thu (4)
}

export function getLatestArxivAnnouncementDateStr(now: Date = new Date()): string {
  const etNow = new TZDate(now, ARXIV_TIMEZONE);
  let cursor = new TZDate(
    etNow.getFullYear(),
    etNow.getMonth(),
    etNow.getDate(),
    12,
    0,
    0,
    ARXIV_TIMEZONE,
  );
  if (etNow.getDay() <= 4 && etNow.getHours() >= 20) {
    return dateToArxivIso(cursor);
  }
  do {
    cursor = new TZDate(
      cursor.getFullYear(),
      cursor.getMonth(),
      cursor.getDate() - 1,
      12,
      0,
      0,
      ARXIV_TIMEZONE,
    );
  } while (cursor.getDay() > 4);
  return dateToArxivIso(cursor);
}
