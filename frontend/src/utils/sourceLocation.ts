import type { SourceChunk } from '@/types';

export function sourceLocation(source: SourceChunk): string {
  if (source.page_number && source.page_number > 0) return ` · 第 ${source.page_number} 页`;
  if (source.sheet_name && source.row_start && source.row_start > 0 && source.row_end && source.row_end >= source.row_start) {
    const rows = source.row_start === source.row_end ? `${source.row_start}` : `${source.row_start}–${source.row_end}`;
    return ` · ${source.sheet_name} · 第 ${rows} 行`;
  }
  return '';
}
