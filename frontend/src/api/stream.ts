export async function consumeEvents(response: Response, onEvent: (event: any) => void): Promise<void> {
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.detail || `请求失败 (${response.status})`);
  }
  const reader = response.body?.getReader();
  if (!reader) throw new Error('无法读取响应');
  const decoder = new TextDecoder();
  let buffer = '';
  let completed = false;
  const dispatch = (frame: string) => {
    const text = frame.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
    if (!text || text === '[DONE]') return;
    const event = JSON.parse(text);
    if (event.type === 'error') throw new Error(event.content || event.error || '对话出错');
    onEvent(event);
    if (event.type === 'done') completed = true;
  };
  try {
    while (!completed) {
      const { done, value } = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, '\n');
      let end;
      while ((end = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, end); buffer = buffer.slice(end + 2);
        dispatch(frame);
        if (completed) break;
      }
      if (done) {
        if (buffer.trim()) dispatch(buffer);
        if (!completed) throw new Error('连接提前结束，回答未完成');
        break;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
