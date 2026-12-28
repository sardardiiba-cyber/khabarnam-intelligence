import telegramWebhook from "../messenger/telegram-webhook.js";

const json = (data, status = 200, headers = {}) => new Response(JSON.stringify(data), {
  status, headers: { "content-type": "application/json; charset=utf-8", ...headers }
});

function isForbiddenSource(name, endpoint) {
  const value = (String(name || "") + " " + String(endpoint || "")).toLowerCase();
  return /\bbbc\b|bbc\.com|bbc\.co\.uk|bbcpersian/i.test(value);
}

function authorized(request, env) {
  const expected = env.ADMIN_API_TOKEN || "";
  const supplied = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  return Boolean(expected && supplied && supplied === expected);
}

async function feed(request, env) {
  const url = new URL(request.url);
  const limit = Math.max(1, Math.min(100, Number(url.searchParams.get("limit") || 50)));
  const before = url.searchParams.get("before");
  let stmt = env.DB.prepare(
    "SELECT id, title, summary, body, source_names, source_urls, published_at, first_seen_at, importance, revision " +
    "FROM published_feed WHERE status='published' " +
    (before ? "AND published_at < ? " : "") +
    "ORDER BY published_at DESC LIMIT ?"
  );
  // Read a wider recent window, then round-robin source buckets for a diverse feed.
  stmt = before ? stmt.bind(before, Math.min(500, limit * 10)) : stmt.bind(Math.min(500, limit * 10));
  const { results = [] } = await stmt.all();
  const buckets = new Map();
  for (const row of results) {
    let names = [];
    try { names = JSON.parse(row.source_names || "[]"); } catch {}
    const key = names[0] || "unknown";
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push({ ...row, source_names: names });
  }
  const items = [];
  let lastSource = null;
  while (items.length < limit && [...buckets.values()].some(queue => queue.length)) {
    const keys = [...buckets.keys()].filter(key => buckets.get(key).length && key !== lastSource);
    const candidates = keys.length ? keys : [...buckets.keys()].filter(key => buckets.get(key).length);
    const key = candidates[0];
    items.push(buckets.get(key).shift());
    lastSource = key;
  }
  const nextCursor = results.length >= limit && items.length ? items[items.length - 1].published_at : null;
  return json({ ok: true, items, nextCursor, generatedAt: new Date().toISOString() }, 200, {
    "access-control-allow-origin": "*",
    "cache-control": "public, max-age=30, stale-while-revalidate=60"
  });
}


async function adminQueue(request, env) {
  if (!authorized(request, env)) return json({ ok: false, error: "Unauthorized" }, 401);
  const { results = [] } = await env.DB.prepare(
    "SELECT q.id, q.cluster_id, q.status, q.confidence, q.notes, q.created_at, c.title, " +
    "(SELECT r.content FROM story_sources ss JOIN raw_items r ON r.id=ss.raw_item_id " +
    " WHERE ss.cluster_id=q.cluster_id ORDER BY LENGTH(COALESCE(r.content,'')) DESC LIMIT 1) AS preview, " +
    "(SELECT COUNT(*) FROM story_sources ss WHERE ss.cluster_id=q.cluster_id) AS source_count, " +
    "(SELECT group_concat(DISTINCT r.source_name) FROM story_sources ss JOIN raw_items r ON r.id=ss.raw_item_id " +
    " WHERE ss.cluster_id=q.cluster_id) AS source_names " +
    "FROM editorial_queue q LEFT JOIN story_clusters c ON c.id=q.cluster_id " +
    "WHERE q.status='pending' ORDER BY q.created_at DESC LIMIT 100"
  ).all();
  return json({ ok: true, queue: results.map(row => {
    let notes = {};
    try { notes = JSON.parse(row.notes || "{}"); } catch {}
    return { ...row, notes, source_names: row.source_names ? row.source_names.split(',') : [] };
  }) });
}

async function reviewQueueItem(request, env, id, action) {
  if (!authorized(request, env)) return json({ ok: false, error: "Unauthorized" }, 401);
  const item = await env.DB.prepare(
    "SELECT id, cluster_id, status, notes FROM editorial_queue WHERE id=?"
  ).bind(id).first();
  if (!item) return json({ ok: false, error: "Queue item not found" }, 404);
  if (item.status !== "pending") return json({ ok: false, error: "Only pending items can be reviewed" }, 409);
  if (action === "reject") {
    await env.DB.batch([
      env.DB.prepare("UPDATE editorial_queue SET status='rejected', updated_at=CURRENT_TIMESTAMP WHERE id=?").bind(id),
      env.DB.prepare("UPDATE story_clusters SET status='rejected', updated_at=CURRENT_TIMESTAMP WHERE id=?").bind(item.cluster_id)
    ]);
    return json({ ok: true, status: "rejected" });
  }
  if (action !== "publish") return json({ ok: false, error: "Unknown action" }, 400);
  if (item.status === "published") return json({ ok: false, error: "Already published" }, 409);

  const { results = [] } = await env.DB.prepare(
    "SELECT r.title, r.content, r.source_name, r.canonical_url, r.published_at, r.fetched_at " +
    "FROM story_sources ss JOIN raw_items r ON r.id=ss.raw_item_id " +
    "WHERE ss.cluster_id=? ORDER BY COALESCE(r.published_at,r.fetched_at) DESC"
  ).bind(item.cluster_id).all();
  if (!results.length) return json({ ok: false, error: "No source records in this story cluster" }, 409);
  let notes = {};
  try { notes = JSON.parse(item.notes || "{}"); } catch {}
  const title = results[0].title || "خبر بدون تیتر";
  const body = results.map(row => row.content || "").sort((a,b) => b.length-a.length)[0] || "";
  const summary = body.slice(0, 420);
  const sourceNames = [...new Set(results.map(row => row.source_name).filter(Boolean))];
  const sourceUrls = results.map(row => ({ name: row.source_name, url: row.canonical_url })).filter(row => row.name && /^https?:\/\//i.test(row.url || ""));
  const publishedAt = results.map(row => row.published_at || row.fetched_at).sort().reverse()[0];
  const firstSeenAt = results.map(row => row.fetched_at).sort()[0];
  const importance = Number(notes.importance || 0.25);
  const feedId = item.cluster_id;
  await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO published_feed (id, cluster_id, title, summary, body, source_names, source_urls, published_at, first_seen_at, importance, revision, status) " +
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'published') " +
      "ON CONFLICT(id) DO UPDATE SET title=excluded.title, summary=excluded.summary, body=excluded.body, " +
      "source_names=excluded.source_names, source_urls=excluded.source_urls, published_at=excluded.published_at, importance=excluded.importance, " +
      "revision=published_feed.revision+1, status='published'"
    ).bind(feedId, item.cluster_id, title, summary, body, JSON.stringify(sourceNames), JSON.stringify(sourceUrls), publishedAt, firstSeenAt, importance),
    env.DB.prepare("UPDATE editorial_queue SET status='published', updated_at=CURRENT_TIMESTAMP WHERE id=?").bind(id),
    env.DB.prepare("UPDATE story_clusters SET status='published', updated_at=CURRENT_TIMESTAMP WHERE id=?").bind(item.cluster_id)
  ]);
  return json({ ok: true, status: "published", feed_id: feedId });
}

async function adminSources(request, env) {
  if (!authorized(request, env)) return json({ ok: false, error: "Unauthorized" }, 401);
  if (request.method === "GET") {
    const { results = [] } = await env.DB.prepare(
      "SELECT id, name, kind, category, status, endpoint, adapter, enabled, created_at, updated_at FROM sources ORDER BY kind, name"
    ).all();
    return json({ ok: true, sources: results });
  }
  if (request.method === "POST") {
    let body;
    try { body = await request.json(); } catch { return json({ ok: false, error: "Invalid JSON" }, 400); }
    const name = String(body.name || "").trim();
    const kind = String(body.kind || "publisher").trim();
    const category = String(body.category || "general-news").trim();
    const endpoint = String(body.endpoint || "").trim();
    const adapter = String(body.adapter || "rss").trim();
    const status = body.verified === true ? "verified" : "needs-verification";
    if (!name || name.length > 180) return json({ ok: false, error: "A valid source name is required" }, 400);
    if (!/^[a-z0-9-]{2,64}$/.test(kind) || !/^[a-z0-9-]{2,64}$/.test(category) || !/^[a-z0-9-]{2,64}$/.test(adapter)) {
      return json({ ok: false, error: "Invalid kind, category or adapter" }, 400);
    }
    if (endpoint && !/^https?:\/\//i.test(endpoint)) return json({ ok: false, error: "Endpoint must be HTTP(S)" }, 400);
    if (isForbiddenSource(name, endpoint)) return json({ ok: false, error: "This source is excluded by project policy" }, 403);
    if (body.enabled === true && (status !== "verified" || !endpoint)) {
      return json({ ok: false, error: "Verify the endpoint before enabling a source" }, 400);
    }
    const id = "src-" + crypto.randomUUID().replace(/-/g, "").slice(0, 24);
    const enabled = body.enabled === true ? 1 : 0;
    await env.DB.prepare(
      "INSERT INTO sources (id, name, kind, category, status, endpoint, adapter, enabled, created_at, updated_at) " +
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    ).bind(id, name, kind, category, status, endpoint || null, adapter, enabled).run();
    return json({ ok: true, id, status, enabled }, 201);
  }
  return json({ ok: false, error: "Method Not Allowed" }, 405);
}

async function updateSource(request, env, id) {
  if (!authorized(request, env)) return json({ ok: false, error: "Unauthorized" }, 401);
  let body;
  try { body = await request.json(); } catch { return json({ ok: false, error: "Invalid JSON" }, 400); }
  const current = await env.DB.prepare("SELECT * FROM sources WHERE id=?").bind(id).first();
  if (!current) return json({ ok: false, error: "Source not found" }, 404);
  const name = body.name === undefined ? current.name : String(body.name).trim();
  const endpoint = body.endpoint === undefined ? (current.endpoint || "") : String(body.endpoint).trim();
  const status = body.verified === true ? "verified" : (body.verified === false ? "needs-verification" : current.status);
  const enabled = body.enabled === undefined ? current.enabled : (body.enabled ? 1 : 0);
  const verifiedStatus = status === "verified" || status === "verified-live-fetch";
  if (isForbiddenSource(name, endpoint)) return json({ ok: false, error: "This source is excluded by project policy" }, 403);
  if (enabled && (!verifiedStatus || !endpoint)) return json({ ok: false, error: "Verify the endpoint before enabling a source" }, 400);
  await env.DB.prepare(
    "UPDATE sources SET name=?, endpoint=?, status=?, enabled=?, updated_at=CURRENT_TIMESTAMP WHERE id=?"
  ).bind(name, endpoint || null, status, enabled, id).run();
  return json({ ok: true, id, status, enabled });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/webhooks/telegram" && request.method === "POST") return await telegramWebhook.fetch(request, env);
      if (url.pathname === "/api/feed" && request.method === "GET") return await feed(request, env);
      if (url.pathname === "/api/admin/sources") return await adminSources(request, env);
      if (url.pathname === "/api/admin/queue" && request.method === "GET") return await adminQueue(request, env);
      const queueMatch = url.pathname.match(/^\/api\/admin\/queue\/([a-z0-9-]+)\/(publish|reject)$/);
      if (queueMatch && request.method === "POST") return await reviewQueueItem(request, env, queueMatch[1], queueMatch[2]);
      const match = url.pathname.match(/^\/api\/admin\/sources\/([a-z0-9-]+)$/);
      if (match && request.method === "PATCH") return await updateSource(request, env, match[1]);
      if (env.ASSETS) {
        if (url.pathname === "/" || url.pathname === "/admin" || url.pathname === "/admin/") {
          return env.ASSETS.fetch(new Request(new URL("/index.html", request.url), request));
        }
        return env.ASSETS.fetch(request);
      }
      return json({ ok: false, error: "Not Found" }, 404);
    } catch (error) {
      return json({ ok: false, error: "Internal error", detail: env.ENVIRONMENT === "development" ? String(error) : undefined }, 500);
    }
  }
};
