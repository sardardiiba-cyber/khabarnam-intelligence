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
    const payload = {
      update_id: update.update_id,
      platform: "telegram",
      channel_id: String(message.chat.id),
      channel_title: message.chat.title || message.chat.username || "",
      message_id: message.message_id,
      message_date: message.date ? new Date(message.date * 1000).toISOString() : null,
      text,
      media: attachments,
      raw: update
    };
    await env.DB.prepare(
      \`INSERT INTO messenger_updates
       (update_id, platform, channel_id, channel_title, message_id, message_date, text, media_json, raw_payload, received_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT DO UPDATE SET
         channel_title=excluded.channel_title, message_date=excluded.message_date,
         text=excluded.text, media_json=excluded.media_json,
         raw_payload=excluded.raw_payload, received_at=excluded.received_at\`
    ).bind(
      payload.update_id, payload.platform, payload.channel_id, payload.channel_title,
      payload.message_id, payload.message_date, payload.text,
      JSON.stringify(payload.media), JSON.stringify(payload.raw), new Date().toISOString()
    ).run();

    return Response.json({ ok: true });
  }
};
