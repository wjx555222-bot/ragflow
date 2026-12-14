export function citationNumbers(answer: string): number[] {
  // Code examples such as array[99] are data, not prose citations.
  const prose = answer.replace(/```[\s\S]*?```/g, '').replace(/`[^`\n]*`/g, '');
  const numbers = new Set<number>();
  for (const match of prose.matchAll(/\[(\d{1,6}(?:\s*[,，]\s*\d{1,6})*)\]/g)) {
    for (const number of match[1].split(/[,，]/).map(Number)) numbers.add(number);
  }
  return [...numbers].sort((left, right) => left - right);
}

export function invalidCitationNumbers(answer: string, sourceCount: number): number[] {
  return citationNumbers(answer).filter(number => number < 1 || number > sourceCount);
}
