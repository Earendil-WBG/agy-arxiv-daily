export interface AttributionDetail {
  zotero_score?: number;
  zotero_reason?: string;
  publications_score?: number;
  publications_reason?: string;
  current_research_score?: number;
  current_research_reason?: string;
  landmark_reason?: string;
  summary?: string;
}

export interface DigestPaper {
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

export interface ModelTokenUsage {
  steps: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
}

export interface TokenUsageStats {
  source?: string;
  conversation_id?: string;
  primary_model?: string;
  models?: string[];
  steps?: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  total_tokens?: number;
  input_includes_cache?: boolean;
  by_model?: Record<string, ModelTokenUsage>;
}

export interface DigestData {
  date: string;
  announcement_date?: string;
  announcement_at?: string;
  announcement_timezone?: string;
  announcement_utc_offset?: string;
  generated_at?: string;
  conversation_id?: string;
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
    token_usage?: TokenUsageStats;
  };
}

export interface PublicationItem {
  id?: string;
  title: string;
  year: string;
  venue: string;
  arxiv_id: string;
  abstract: string;
  keywords: string[];
}

export interface ZoteroCollection {
  id: string | number;
  name: string;
  count: number;
}

export interface ZoteroPreview {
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

export interface ProfileConfig {
  weights: {
    zotero: number;
    publications: number;
    current_research: number;
  };
  zotero: {
    mode: string;
    sqlite_path: string;
    api_user_id: string;
    api_key: string;
    filter_mode: 'exclude' | 'include' | string;
    included_collections: string[];
    excluded_collections: string[];
    max_items: number;
  };
  arxiv: {
    preset_id: string;
    primary_categories: string[];
    secondary_categories: string[];
    tier3_enabled: boolean;
    tier3_sources: string[];
    candidate_pool: {
      max_tier1: number;
      max_tier2: number;
      max_tier3: number;
    };
  };
  output: {
    language: string;
    briefing_words_min: number;
    briefing_words_max: number;
    max_tier1_papers: number;
    max_tier2_papers: number;
    max_tier3_papers: number;
    qa_focus_hint: string;
    qa_presets: string[];
  };
  models: {
    digest_model: string;
    qa_model: string;
  };
  automation: {
    schedule_time: string;
    timezone: string;
    weekdays_only: boolean;
  };
}

export interface AutomationStatus {
  installed: boolean;
  sidecar_path: string;
  cron_expr?: string | null;
  model?: string | null;
  display_name: string;
}

export interface ProfileStateInfo {
  last_announcement_date?: string | null;
  last_run_at?: string | null;
  seen_count?: number;
}

export interface UpdateStatus {
  ok: boolean;
  current_version: string;
  latest_version?: string | null;
  latest_tag?: string | null;
  update_available: boolean;
  install_mode: 'release' | 'git' | string;
  can_self_update: boolean;
  plugin_root?: string;
  manual_update_cmd?: string;
  release_url?: string | null;
  release_notes?: string | null;
  published_at?: string | null;
  checked_at?: string | null;
  from_cache?: boolean;
  message?: string | null;
  error?: string | null;
}

export interface ApplyUpdateResult {
  ok: boolean;
  previous_version?: string;
  new_version?: string;
  backend_changed?: boolean;
  deps_changed?: boolean;
  restart_required?: boolean;
  message?: string;
  error?: string;
  update_status?: UpdateStatus;
}

export interface ProfilePayload {
  config: ProfileConfig;
  publications: PublicationItem[];
  current_research: string;
  state?: ProfileStateInfo;
  zotero_preview?: ZoteroPreview;
  automation_status?: AutomationStatus;
  data_dir?: string;
  update_status?: UpdateStatus;
}

export interface ArxivScheduleMeta {
  announcement_date: string;
  announcement_at: string;
  announcement_timezone: string;
  announcement_utc_offset: string;
  announcement_display: string;
  date_option_label: string;
  is_announcement_day?: boolean;
}

export interface ArxivScheduleInfo {
  timezone: string;
  announcement_hour: number;
  announcement_weekdays: number[];
  latest_announcement_date: string;
  latest_announcement_meta?: ArxivScheduleMeta;
}

export interface InitialPayload {
  dates?: string[];
  active_date?: string | null;
  digest?: DigestData | null;
  bookmarks?: DigestPaper[];
  config?: ProfileConfig;
  arxiv_schedule?: ArxivScheduleInfo;
  server_capabilities?: {
    can_create_conversation?: boolean;
  };
  update_status?: UpdateStatus;
}

export type TabKey = 'digest' | 'bookmarks' | 'profile' | 'settings';
export type TierFilter = 'all' | 'tier1' | 'tier2' | 'tier3';
