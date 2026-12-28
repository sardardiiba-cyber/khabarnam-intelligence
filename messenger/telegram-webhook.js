async function sha256(value) {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map(x => x.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("Method Not Allowed", { status: 405 });
    const expected = env.TELEGRAM_WEBHOOK_SECRET;
    const supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (!expected || supplied !== expected) return new Response("Unauthorized", { status: 401 });

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Invalid JSON", { status: 400 });
    }
    const message = update.channel_post || update.edited_channel_post;
    if (!message || !message.chat) return Response.json({ ok: true, ignored: true });

    const attachments = [];
    if (message.photo) {
      const photo = message.photo[message.photo.length - 1];
      attachments.push({ kind: "image", file_id: photo.file_id, width: photo.width, height: photo.height });
    }
    for (const kind of ["video", "audio", "voice", "video_note", "document", "animation"]) {
      if (message[kind]) attachments.push({ kind, file_id: message[kind].file_id, mime_type: message[kind].mime_type || null });
    }

    const text = message.text || message.caption || "";
    const chatId = String(message.chat.id);
    const channelTitle = message.chat.title || message.chat.username || chatId;
    const sourceId = "telegram-" + chatId.replace(/[^0-9-]/g, "");
    const itemId = sourceId + "-" + String(message.message_id);
    const publishedAt = message.date ? new Date(message.date * 1000).toISOString() : new Date().toISOString();
    const fetchedAt = new Date().toISOString();
    const publicLink = message.chat.username
      ? "https://t.me/" + message.chat.username + "/" + message.message_id
      : "https://t.me/c/" + chatId.replace(/^-100/, "") + "/" + message.message_id;
    const title = (text.split(/\r?\n/)[0] || (attachments.length ? "[رسانه بدون متن]" : "[پیام بدون متن]")).slice(0, 1000);
    const digest = await sha256(title + "\n" + text);
    const raw = JSON.stringify(update);
    const media = JSON.stringify(attachments);
    const sourceUrl = message.chat.username ? "https://t.me/" + message.chat.username : publicLink;

    await env.DB.batch([
      env.DB.prepare(
        \`INSERT INTO sources (id, name, kind, category, status, endpoint, adapter, enabled, updated_at)
         VALUES (?, ?, 'messenger-channel', 'messenger-news', 'active-webhook', ?, 'telegram-webhook', 1, ?)
         ON CONFLICT(id) DO UPDATE SET name=excluded.name, endpoint=excluded.endpoint,
         status=excluded.status, enabled=1, updated_at=excluded.updated_at\`
      ).bind(sourceId, channelTitle, sourceUrl, fetchedAt),
      env.DB.prepare(
        \`INSERT INTO messenger_updates
         (update_id, platform, channel_id, channel_title, message_id, message_date, text, media_json, raw_payload, received_at)
         VALUES (?, 'telegram', ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT DO UPDATE SET channel_title=excluded.channel_title, message_date=excluded.message_date,
         text=excluded.text, media_json=excluded.media_json, raw_payload=excluded.raw_payload,
         received_at=excluded.received_at\`
      ).bind(update.update_id, chatId, channelTitle, String(message.message_id), publishedAt, text, media, raw, fetchedAt),
      env.DB.prepare(
        \`INSERT INTO raw_items
         (id, source_id, source_name, canonical_url, title, content, published_at, fetched_at,
          content_hash, raw_payload, original_publisher, media_json)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT(source_id, canonical_url) DO UPDATE SET
          title=excluded.title, content=excluded.content, published_at=excluded.published_at,
          fetched_at=excluded.fetched_at, content_hash=excluded.content_hash,
          raw_payload=excluded.raw_payload, original_publisher=excluded.original_publisher,
          media_json=excluded.media_json\`
      ).bind(itemId, sourceId, channelTitle, publicLink, title, text, publishedAt, fetchedAt,
        digest, raw, channelTitle, media)
    ]);

    return Response.json({ ok: true, stored: true, source_id: sourceId, item_id: itemId });
  }
};
