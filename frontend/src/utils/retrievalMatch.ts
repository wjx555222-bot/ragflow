export function retrievalMatch(sources: { document_id: string }[], expectedId: string) {
  const indexes = sources.flatMap((source, index) => source.document_id === expectedId ? [index] : []);
  return { firstRank: indexes.length ? indexes[0] + 1 : null, matchingChunks: indexes.length };
}
