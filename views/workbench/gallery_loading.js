export async function prepareFirstTiles(requests) {
    // Keep decoding in the background when the network or one file is slow.
    let timer;
    try {
      await Promise.race([Promise.allSettled(requests), new Promise(resolve => { timer = setTimeout(resolve, 250); })]);
    } finally { clearTimeout(timer); }
  }

export function galleryLoader(bridge) {
  const galleryThumbnails = new Map();
  const thumbKey = (id, state) => `${state ?? ""}:${id}`;
  function galleryThumbnail(id, state) {
    const key = thumbKey(id, state);
    const cached = galleryThumbnails.get(key);
    if (cached) {
      galleryThumbnails.delete(key);
      galleryThumbnails.set(key, cached);
      return cached.request;
    }
    const row = {};
    row.request = bridge.apiGet("studio/images/file", {id, ...(state ? {state} : {})})
      .then(result => { row.src = result.src; return result; })
      .catch(error => {
        if (galleryThumbnails.get(key) === row) galleryThumbnails.delete(key);
        throw error;
      });
    galleryThumbnails.set(key, row);
    if (galleryThumbnails.size > 96) galleryThumbnails.delete(galleryThumbnails.keys().next().value);
    return row.request;
  }

  async function decodeThumbnail(src) {
    const image = new Image();
    image.src = src;
    await image.decode();
  }

  let timer, generation = 0;
  function prefetch(query, page, valid) {
    clearTimeout(timer);
    const current = ++generation;
    const connection = navigator.connection;
    if (!page || connection?.saveData || /2g/.test(connection?.effectiveType || "")) return;
    const ready = () => current === generation && !document.hidden && valid();
    timer = setTimeout(async () => {
      if (!ready()) return;
      try {
        const data = await bridge.apiGet("studio/images", {...query, page});
        for (const item of (data.images || []).slice(0, 4)) {
          if (!ready()) break;
          if (!item.asset_id && item.rating !== "NSFW") await galleryThumbnail(item.id, item.state || query.state);
        }
      } catch { /* Navigation always revalidates the actual page. */ }
    }, 800);
  }
  return {galleryThumbnail, decodeThumbnail, prefetch};
}
