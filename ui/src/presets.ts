import type { ProfileConfig } from './types';

export interface DisciplinePreset {
  id: string;
  label: string;
  description: string;
  primary_categories: string[];
  secondary_categories: string[];
  candidate_pool: {
    max_tier1: number;
    max_tier2: number;
    max_tier3: number;
  };
  qa_focus_hint: string;
  qa_presets: string[];
  sample_current_research_markdown: string;
}

export const DISCIPLINE_PRESETS: DisciplinePreset[] = [
  {
    id: 'cond-mat',
    label: '凝聚态物理',
    description: '强关联电子、超导、介观物理与量子材料',
    primary_categories: ['cond-mat.str-el'],
    secondary_categories: [
      'cond-mat.mes-hall',
      'cond-mat.supr-con',
      'cond-mat.mtrl-sci',
      'cond-mat.stat-mech',
      'cond-mat.quant-gas',
      'quant-ph',
      'hep-th',
    ],
    candidate_pool: { max_tier1: 75, max_tier2: 50, max_tier3: 18 },
    qa_focus_hint:
      '重点讲解：\n1. 核心物理图像、模型哈密顿量、对称性与主要结论\n2. 关键解析推导或数值方法（如 DMRG、QMC、ED、张量网络等）\n3. 与我的研究背景（研究画像）的潜在联系或启发',
    qa_presets: [
      '总结它的核心哈密顿量、对称性与关键结论',
      '这篇文章与我当前研究有哪些可借鉴之处？',
      '检查这篇文章的主要近似假设与适用局限',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：研究强关联/阻挫量子磁体或非常规超导体的低能激发与相图）

## 重点关注的模型与关键词
- quantum spin liquid, Kitaev model, Hubbard model, altermagnetism, topological phase

## 偏好的方法
- Exact diagonalization, DMRG, tensor networks, quantum Monte Carlo, field theory

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：纯工艺器件制备、高通量第一性原理材料筛选）
`,
  },
  {
    id: 'quant-ph',
    label: '量子物理与量子信息',
    description: '量子计算、量子纠错、量子模拟与开放系统',
    primary_categories: ['quant-ph'],
    secondary_categories: ['cond-mat.quant-gas', 'cond-mat.str-el', 'physics.optics', 'cs.IT'],
    candidate_pool: { max_tier1: 90, max_tier2: 50, max_tier3: 18 },
    qa_focus_hint:
      '重点讲解：\n1. 量子方案/协议设计、纠错码或物理平台及核心指标\n2. 关键数学推导、噪声模型或实验实现约束\n3. 与我的研究背景（研究画像）的潜在联系或启发',
    qa_presets: [
      '梳理该量子协议/纠错方案的核心机制与阈值指标',
      '分析噪声模型、资源开销及实验可扩展性',
      '这篇文章与我当前研究有哪些可借鉴之处？',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：容错量子纠错码设计、量子多体模拟或非平衡态纠缠动力学）

## 重点关注的模型与关键词
- quantum error correction, qLDPC, quantum simulation, Rydberg atoms, open quantum systems

## 偏好的方法
- Stabilizer formalism, tensor networks, circuit simulation, Lindblad master equation

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：纯商用密码协议应用、宏观量子科普综述）
`,
  },
  {
    id: 'hep-astro',
    label: '高能理论 / 引力宇宙学',
    description: '量子场论、全息对偶、弦论与粒子天体物理',
    primary_categories: ['hep-th', 'gr-qc'],
    secondary_categories: ['hep-ph', 'astro-ph.CO', 'math-ph', 'cond-mat.str-el'],
    candidate_pool: { max_tier1: 80, max_tier2: 50, max_tier3: 18 },
    qa_focus_hint:
      '重点讲解：\n1. 理论框架、作用量/对称性结构与核心解析结论\n2. 关键推导步骤、重整化/边界条件或非微扰技巧\n3. 与我的研究背景（研究画像）的潜在联系或启发',
    qa_presets: [
      '梳理作用量、对称性与核心非微扰结论',
      '这篇文章的关键推导技巧或猜想依据是什么？',
      '检查主要假设、规范选择与边界条件限制',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：AdS/CFT 全息纠缠熵、散射振幅或黑洞信息悖论）

## 重点关注的模型与关键词
- holography, AdS/CFT, conformal bootstrap, scattering amplitudes, black hole entropy

## 偏好的方法
- Conformal field theory, replica trick, effective field theory, lattice gauge theory

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：大型对撞机探测器硬件标定与纯数据工程）
`,
  },
  {
    id: 'ai-ml',
    label: 'AI / 机器学习 / 大模型',
    description: '深度学习、大语言模型、计算机视觉与 AI Agents',
    primary_categories: ['cs.LG', 'cs.CL'],
    secondary_categories: ['cs.AI', 'cs.CV', 'stat.ML', 'cs.RO'],
    candidate_pool: { max_tier1: 150, max_tier2: 80, max_tier3: 20 },
    qa_focus_hint:
      '重点讲解：\n1. 问题定义、核心模型架构/算法创新与主要实验结论\n2. 训练策略、Baseline 对比、消融实验与算力开销\n3. 与我的研究背景（研究画像）的潜在联系或可复现性',
    qa_presets: [
      '总结核心架构创新、训练方法与关键实验结论',
      '对比文中 Baseline 与消融实验，效果提升来自哪里？',
      '分析该方法的计算开销、假设局限与可复现性',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：高效大模型推理、多模态 Agent 规划或科学机器学习 AI4Science）

## 重点关注的领域与关键词
- LLM reasoning, reinforcement learning, test-time compute, mechanistic interpretability, diffusion models

## 偏好的方法
- RLHF / GRPO, transformer architecture, synthetic data, scaling laws

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：纯特定行业数据集打榜或无开源/无消融的工程拼凑）
`,
  },
  {
    id: 'math',
    label: '数学与统计',
    description: '纯数学、偏微分方程、概率论与数理统计',
    primary_categories: ['math.PR', 'math.AP'],
    secondary_categories: ['math.DG', 'math.AG', 'math.CO', 'math.ST', 'math-ph'],
    candidate_pool: { max_tier1: 80, max_tier2: 50, max_tier3: 15 },
    qa_focus_hint:
      '重点讲解：\n1. 主要定理陈述、核心猜想背景与关键条件\n2. 证明的核心思想、关键引理与技术障碍突破\n3. 与我的研究背景（研究画像）的潜在联系或推广方向',
    qa_presets: [
      '精炼陈述核心定理条件与主要证明思路',
      '证明中最关键的技术引理或新估计是什么？',
      '这些结论在哪些边界条件下可能继续推广？',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：随机偏微分方程适定性、高维统计极限或几何分析）

## 重点关注的领域与关键词
- stochastic PDE, random matrix theory, Ricci flow, optimal transport, high-dimensional statistics

## 偏好的方法
- Energy estimates, concentration inequalities, variational methods, microlocal analysis

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：与当前方向无关的初等数值算例报告）
`,
  },
  {
    id: 'bio-chem',
    label: '计算生物 / 化学物理',
    description: '生物物理、软物质、量子化学与定量生物学',
    primary_categories: ['q-bio.BM', 'physics.chem-ph'],
    secondary_categories: ['cond-mat.soft', 'physics.bio-ph', 'q-bio.NC', 'cs.LG'],
    candidate_pool: { max_tier1: 75, max_tier2: 50, max_tier3: 18 },
    qa_focus_hint:
      '重点讲解：\n1. 研究的生物/化学体系、科学问题与核心发现\n2. 分子模拟/采样/机器学习力场或实验验证方法\n3. 与我的研究背景（研究画像）的潜在联系或启发',
    qa_presets: [
      '总结研究的分子体系、计算/实验方法与核心发现',
      '模拟采样精度、力场参数化或数据集验证是否充分？',
      '这篇文章与我当前研究有哪些可借鉴之处？',
    ],
    sample_current_research_markdown: `# 当前研究方向

## 正在进行的课题
- （示例：蛋白质构象动力学模拟、AI 辅助分子生成或软物质自组装）

## 重点关注的模型与关键词
- molecular dynamics, protein folding, machine learning force fields, free energy landscape, soft matter

## 偏好的方法
- Enhanced sampling, equivariant neural networks, DFT, coarse-grained modeling

## 不感兴趣 / 希望降权的方向（负向过滤）
- （示例：纯临床病例统计报告）
`,
  },
];

export const COMMON_ARXIV_CATEGORIES: Array<{ code: string; label: string }> = [
  { code: 'cond-mat.str-el', label: '强关联电子 (cond-mat.str-el)' },
  { code: 'cond-mat.mes-hall', label: '介观与纳米尺度物理 (cond-mat.mes-hall)' },
  { code: 'cond-mat.supr-con', label: '超导 (cond-mat.supr-con)' },
  { code: 'cond-mat.mtrl-sci', label: '材料科学 (cond-mat.mtrl-sci)' },
  { code: 'cond-mat.stat-mech', label: '统计力学 (cond-mat.stat-mech)' },
  { code: 'cond-mat.quant-gas', label: '量子气体 (cond-mat.quant-gas)' },
  { code: 'cond-mat.soft', label: '软凝聚态物理 (cond-mat.soft)' },
  { code: 'quant-ph', label: '量子物理 (quant-ph)' },
  { code: 'hep-th', label: '高能理论 (hep-th)' },
  { code: 'hep-ph', label: '高能唯象 (hep-ph)' },
  { code: 'gr-qc', label: '广义相对论与量子宇宙学 (gr-qc)' },
  { code: 'astro-ph.CO', label: '宇宙学与河外天体物理 (astro-ph.CO)' },
  { code: 'physics.chem-ph', label: '化学物理 (physics.chem-ph)' },
  { code: 'physics.bio-ph', label: '生物物理 (physics.bio-ph)' },
  { code: 'physics.optics', label: '光学 (physics.optics)' },
  { code: 'cs.LG', label: '机器学习 (cs.LG)' },
  { code: 'cs.CL', label: '计算与语言 / NLP (cs.CL)' },
  { code: 'cs.CV', label: '计算机视觉 (cs.CV)' },
  { code: 'cs.AI', label: '人工智能 (cs.AI)' },
  { code: 'cs.RO', label: '机器人 (cs.RO)' },
  { code: 'stat.ML', label: '统计机器学习 (stat.ML)' },
  { code: 'math.PR', label: '概率论 (math.PR)' },
  { code: 'math.AP', label: '偏微分方程分析 (math.AP)' },
  { code: 'math.DG', label: '微分几何 (math.DG)' },
  { code: 'math-ph', label: '数学物理 (math-ph)' },
  { code: 'q-bio.BM', label: '生物分子 (q-bio.BM)' },
  { code: 'q-bio.NC', label: '神经元与认知 (q-bio.NC)' },
];

export interface TimezoneOption {
  value: string;
  label: string;
}

export const COMMON_TIMEZONES: TimezoneOption[] = [
  { value: 'Asia/Shanghai', label: 'Asia/Shanghai（中国标准时间 UTC+8）' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo（日本标准时间 UTC+9）' },
  { value: 'Asia/Singapore', label: 'Asia/Singapore（新加坡标准时间 UTC+8）' },
  { value: 'America/New_York', label: 'America/New_York（美国东部 EST/EDT）' },
  { value: 'America/Chicago', label: 'America/Chicago（美国中部 CST/CDT）' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles（美国西部 PST/PDT）' },
  { value: 'Europe/London', label: 'Europe/London（英国 GMT/BST）' },
  { value: 'Europe/Berlin', label: 'Europe/Berlin（中欧 CET/CEST）' },
  { value: 'Europe/Zurich', label: 'Europe/Zurich（瑞士 CET/CEST）' },
  { value: 'UTC', label: 'UTC（协调世界时）' },
];

export const MODEL_PRESET_OPTIONS: Array<{ value: string; label: string }> = [
  { value: '', label: '跟随宿主默认（使用 Antigravity 设置中的默认模型）' },
  { value: 'pro', label: 'Pro（当前 Pro 档位模型 · 高推理，适合精读与复杂归因）' },
  { value: 'flash', label: 'Flash（当前 Flash 档位模型 · 更快、更省配额）' },
  { value: 'flash_lite', label: 'Flash Lite（当前轻量档位模型 · 最快）' },
];

export function formatCategoriesLabel(cats?: string[], maxShow = 2): string {
  const list = (cats || []).filter(Boolean);
  if (list.length === 0) return 'arXiv';
  if (list.length <= maxShow) return list.join(' / ');
  return `${list.slice(0, maxShow).join(' / ')} +${list.length - maxShow}`;
}

export function getPresetById(id?: string): DisciplinePreset | undefined {
  return DISCIPLINE_PRESETS.find((p) => p.id === id);
}

export function sanitizeConfigForExport(config: ProfileConfig): Record<string, unknown> {
  return {
    weights: { ...config.weights },
    zotero: {
      mode: config.zotero.mode,
      sqlite_path: '',
      api_user_id: '',
      api_key: '',
      filter_mode: config.zotero.filter_mode,
      included_collections: [...(config.zotero.included_collections || [])],
      excluded_collections: [...(config.zotero.excluded_collections || [])],
      max_items: config.zotero.max_items,
    },
    arxiv: {
      preset_id: config.arxiv.preset_id,
      primary_categories: [...(config.arxiv.primary_categories || [])],
      secondary_categories: [...(config.arxiv.secondary_categories || [])],
      tier3_enabled: config.arxiv.tier3_enabled,
      tier3_sources: [...(config.arxiv.tier3_sources || [])],
      candidate_pool: { ...config.arxiv.candidate_pool },
    },
    output: {
      ...config.output,
      qa_presets: [...(config.output.qa_presets || [])],
    },
    models: {
      ...(config.models || { digest_model: '', qa_model: '' }),
    },
    automation: {
      ...config.automation,
    },
  };
}
