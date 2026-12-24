// 后端给的取值是英文代码，页面上显示中文。同一个代码在多处用到，集中写一份。

type TagType = "success" | "warning" | "danger" | "info" | "primary";

export interface Label {
  label: string;
  type: TagType;
}

export const INVOICE_STATUS: Record<string, Label> = {
  pending_review: { label: "待复核", type: "warning" },
  available: { label: "可用", type: "success" },
  draft_locked: { label: "被草稿占用", type: "info" },
  submitted_locked: { label: "批次已提交", type: "info" },
  reimbursed: { label: "已归档", type: "primary" },
  held: { label: "抬头异常", type: "danger" },
};

export const BUYER_KIND: Record<string, string> = {
  company: "公司",
  self: "本人",
  other: "其他",
  unknown: "未判定",
};

export const ROLE: Record<string, string> = { employee: "员工", finance: "财务", admin: "管理员" };

/** 五大类。顺序就是下拉框里的顺序 */
export const CATEGORIES = ["餐饮", "住宿", "加油", "交通", "其他"] as const;
export type Category = (typeof CATEGORIES)[number];

export const CATEGORY_SOURCE: Record<string, string> = {
  tax_class: "按税收分类",
  keyword: "按关键词",
  ai: "AI 判断",
  manual: "人工",
  default: "默认",
};

export const PARSE_METHOD: Record<string, string> = { direct: "直读", ai: "AI 识别", manual: "人工填写" };

export const IMPORT_STATUS: Record<string, Label> = {
  queued: { label: "排队中", type: "info" },
  running: { label: "处理中", type: "primary" },
  done: { label: "已处理完", type: "success" },
  failed: { label: "失败", type: "danger" },
  cancelled: { label: "已取消", type: "info" },
};

export const IMPORT_RESULT: Record<string, Label> = {
  ok: { label: "已入池", type: "success" },
  review: { label: "转待复核", type: "warning" },
  held_title: { label: "抬头异常", type: "danger" },
  duplicate_file: { label: "文件重复", type: "info" },
  duplicate_invoice: { label: "发票已存在", type: "info" },
  red_invoice: { label: "红字发票", type: "danger" },
  quota_exceeded: { label: "空间不足", type: "danger" },
  parse_failed: { label: "无法处理", type: "danger" },
};

export function statusLabel(code: string): Label {
  return INVOICE_STATUS[code] ?? { label: code, type: "info" };
}

export const BATCH_STATUS: Record<string, Label> = {
  draft: { label: "草稿", type: "info" },
  submitted: { label: "已提交", type: "warning" },
  archived: { label: "已归档", type: "success" },
};

export function batchStatusLabel(code: string): Label {
  return BATCH_STATUS[code] ?? { label: code, type: "info" };
}

export const VOUCHER_TYPE: Record<string, string> = {
  simaa: "西玛",
  kingdee: "金蝶",
};

export const SOURCE_MODE: Record<string, string> = {
  A: "A 标准模式",
  B2: "B2 明细表配票",
};

export const ALLOWANCE_KIND: Record<string, string> = {
  travel: "差旅补贴",
  meal: "餐补",
  lodging_saving: "住宿节约",
};

export const MEAL_STRATEGY: Record<string, string> = {
  A: "A：整笔找票",
  B: "B：标准内记餐补，超出部分找票",
};

export const OUTPUT_KIND: Record<string, string> = {
  merged_pdf: "合并发票 PDF",
  "merged-pdf": "合并发票 PDF",
  detail_xlsx: "报销明细表",
  "detail-xlsx": "报销明细表",
  voucher: "报销单套打",
  voucher_pdf: "报销单套打",
};

/** B2 配票格子的状态（docs/06-页面清单.md 2.5）：颜色在页面样式里，这里只定文字 */
export type CellState = "matched" | "combo" | "allowance" | "missing" | "unvouchered" | "empty";

export const CELL_STATE: Record<CellState, string> = {
  matched: "已配票",
  combo: "组合票 / 日期较远",
  allowance: "无票餐补",
  missing: "缺票",
  unvouchered: "无票支出",
  empty: "无金额",
};
