import { describe, it, expect } from 'vitest';
import {
  ACCEPT_ATTRIBUTE,
  FORMATS_LABEL,
  MAX_FILE_SIZE_MB,
  describeRejected,
  splitSupportedFiles,
} from './upload-formats';

const file = (name: string, size = 10) => new File([new Uint8Array(size)], name);

describe('upload-formats', () => {
  it('accept и подпись содержат только обрабатываемые форматы', () => {
    expect(ACCEPT_ATTRIBUTE).toBe('.pdf,.docx,.txt');
    expect(FORMATS_LABEL).toBe('PDF, DOCX, TXT');
  });

  it('пропускает pdf/docx/txt независимо от регистра', () => {
    const { accepted, rejected } = splitSupportedFiles([
      file('a.PDF'),
      file('b.docx'),
      file('c.TxT'),
    ]);
    expect(accepted).toHaveLength(3);
    expect(rejected).toHaveLength(0);
  });

  it('отклоняет excel, csv, doc, md и файлы без расширения', () => {
    const names = ['p.xlsx', 'p.xls', 'p.csv', 'old.doc', 'n.md', 'noext'];
    const { accepted, rejected } = splitSupportedFiles(names.map((n) => file(n)));
    expect(accepted).toHaveLength(0);
    expect(rejected.map((r) => r.reason)).toEqual(names.map(() => 'type'));
  });

  it('отклоняет файлы больше лимита бэкенда', () => {
    const big = file('big.pdf', MAX_FILE_SIZE_MB * 1024 * 1024 + 1);
    const { accepted, rejected } = splitSupportedFiles([big, file('ok.pdf')]);
    expect(accepted.map((f) => f.name)).toEqual(['ok.pdf']);
    expect(rejected).toEqual([{ file: big, reason: 'size' }]);
  });

  it('сообщение называет файлы и допустимые форматы', () => {
    const { rejected } = splitSupportedFiles([file('p.xlsx')]);
    expect(describeRejected(rejected)).toBe(
      'Формат не поддерживается: p.xlsx. Допустимы: PDF, DOCX, TXT.',
    );
  });
});
