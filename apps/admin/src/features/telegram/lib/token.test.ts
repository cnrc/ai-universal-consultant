import { describe, expect, it } from 'vitest';
import { isBotTokenFormatValid, maskBotToken, normalizeBotToken } from './token';

const VALID = '123456789:AAH_secret0123456789abcdefghijklmn';

describe('bot token helpers', () => {
  it('принимает токен BotFather и игнорирует пробелы по краям', () => {
    expect(isBotTokenFormatValid(VALID)).toBe(true);
    expect(isBotTokenFormatValid(`  ${VALID}\n`)).toBe(true);
    expect(normalizeBotToken(`  ${VALID}\n`)).toBe(VALID);
  });

  it.each(['', 'abc', '123456789', '123456789:', '123456789:short', 'x:AAH_secret0123456789abcdefghijklmn', `${VALID} extra`])(
    'отклоняет некорректный токен %j',
    (value) => {
      expect(isBotTokenFormatValid(value)).toBe(false);
    }
  );

  it('маска не содержит секретной части', () => {
    const masked = maskBotToken(VALID);
    expect(masked.startsWith('123456789:')).toBe(true);
    expect(masked).not.toContain('AAH');
    expect(masked).not.toContain('secret');
  });
});
