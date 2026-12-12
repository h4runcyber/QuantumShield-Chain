// Quantum Shield Chain paneli. Kullanıcı verisi her zaman textContent ile
// yazılır (innerHTML kullanılmaz), böylece etiket veya not alanından XSS olmaz.
"use strict";

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "onclick") node.addEventListener("click", v);
    else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c instanceof Node ? c : String(c ?? ""));
  return node;
}

const short = (h, n = 10) => (h ? `${h.slice(0, n)}…${h.slice(-4)}` : "—");
const time = (ts) => new Date(ts * 1000).toLocaleString("tr-TR");

let toastTimer;
function toast(msg, error = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "show" + (error ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ""), 3500);
}

function copy(text) {
  navigator.clipboard?.writeText(text).then(() => toast("Kopyalandı"));
}

function fill(tbody, rows, cols) {
  tbody.replaceChildren(...(rows.length ? rows : [el("tr", {}, el("td", { class: "empty", colspan: cols }, "Kayıt yok"))]));
}

let labels = {};

// ---- gezgin yönlendirmesi: #/block/<ref>, #/tx/<txid>, #/address/<adres> ----
function go(kind, id) {
  location.hash = `#/${kind}/${id}`;
}

const nameOf = (addr) => labels[addr] || short(addr, 8);

function addrLink(addr, n = 12) {
  if (!addr) return el("span", { class: "muted" }, "coinbase");
  const name = labels[addr];
  return el("span", { class: "mono link", title: addr, onclick: () => go("address", addr) },
    name ? `${name} (${short(addr, 9)})` : short(addr, n));
}

const txLink = (txid, n = 10) =>
  el("span", { class: "mono link", title: txid, onclick: () => go("tx", txid) }, short(txid, n));
const blockLink = (height, hash) =>
  el("span", { class: "link", title: hash, onclick: () => go("block", hash) }, `#${height}`);

function flow(t) {
  return el("span", {}, t.coinbase ? el("span", { class: "muted" }, "coinbase") : addrLink(t.sender, 8),
    " → ", addrLink(t.recipient, 8));
}

function txTable(txs, { showBlock = true, address = null } = {}) {
  const head = ["İşlem", ...(showBlock ? ["Blok"] : []), "Gönderen → Alıcı", "Miktar", "Ücret", "İmza"];
  const tbody = el("tbody");
  fill(tbody, txs.map((t) => {
    let amount = t.amount;
    if (address && t.direction === "out") amount = `−${t.amount}`;
    else if (address) amount = `+${t.amount}`;
    return el("tr", {},
      el("td", {}, txLink(t.txid)),
      ...(showBlock ? [el("td", { class: "num" }, t.block_height == null
        ? el("span", { class: "warn" }, "bekliyor") : blockLink(t.block_height, t.block_hash))] : []),
      el("td", {}, flow(t)),
      el("td", { class: "num" + (address ? (t.direction === "out" ? " bad" : " ok") : "") }, amount),
      el("td", { class: "num" }, t.fee),
      el("td", {}, t.coinbase ? "—" : `${t.algorithm}, ${t.signature_bytes} B`));
  }), head.length);
  return el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h, i) =>
    el("th", { class: ["Blok", "Miktar", "Ücret"].includes(h) ? "num" : "" }, h)))), tbody);
}

function meta(pairs) {
  $("x-meta").replaceChildren(...pairs.flatMap(([k, v]) => [
    el("dt", {}, k), el("dd", { class: "mono" }, v instanceof Node ? v : String(v ?? "—"))]));
}

function navButton(btn, target) {
  btn.hidden = !target;
  btn.onclick = target ? () => go("block", target) : null;
}

async function showExplorer() {
  const m = location.hash.match(/^#\/(block|tx|address)\/([^/?#]+)$/);
  const box = $("explorer");
  if (!m) { box.hidden = true; return; }
  const [, kind, id] = m;
  const ref = encodeURIComponent(decodeURIComponent(id));
  try {
    navButton($("x-prev"), null);
    navButton($("x-next"), null);
    if (kind === "block") {
      const [b, txs] = await Promise.all([api(`/api/v1/blocks/${ref}`), api(`/api/v1/blocks/${ref}/transactions`)]);
      $("x-title").textContent = `Blok #${b.height}`;
      meta([
        ["Özet", b.hash], ["Önceki", b.height ? el("span", { class: "link", onclick: () => go("block", b.prev_hash) }, b.prev_hash) : b.prev_hash],
        ["Merkle kökü", b.merkle_root], ["Zaman", time(b.timestamp)],
        ["Zorluk / nonce", `${b.difficulty} bit / ${b.nonce}`],
        ["Onay", b.main_chain ? b.confirmations : "ana zincirde değil (yan dal)"],
        ["Madenci", b.height ? addrLink(b.miner, 20) : "genesis"],
        ["Ödül / ücretler", `${b.reward} / ${b.total_fees} QSC`],
        ["Aktarılan", `${b.total_amount} QSC`],
      ]);
      navButton($("x-prev"), b.height > 0 && b.main_chain ? b.prev_hash : null);
      navButton($("x-next"), b.next_hash);
      $("x-body").replaceChildren(el("h3", {}, `İşlemler (${txs.length})`), txTable(txs, { showBlock: false }));
    } else if (kind === "tx") {
      const t = await api(`/api/v1/transactions/${ref}`);
      $("x-title").textContent = t.coinbase ? "Coinbase işlemi" : "İşlem";
      meta([
        ["Kimlik", t.txid],
        ["Durum", t.status === "pending" ? el("span", { class: "warn" }, "havuzda, onay bekliyor")
          : el("span", { class: "ok" }, `onaylandı (${t.confirmations} onay)`)],
        ["Blok", t.block_height == null ? "—" : blockLink(t.block_height, t.block_hash)],
        ["Gönderen", addrLink(t.sender, 40)], ["Alıcı", addrLink(t.recipient, 40)],
        ["Miktar / ücret", `${t.amount} / ${t.fee} QSC`], ["Nonce", t.nonce], ["Zaman", time(t.timestamp)],
        ["Not", t.memo || "—"],
        ["İmza", t.coinbase ? "— (coinbase)" : `${t.algorithm}: imza ${t.signature_bytes} B, açık anahtar ${t.public_key_bytes} B`],
      ]);
      $("x-body").replaceChildren();
    } else {
      const [a, h] = await Promise.all([api(`/api/v1/addresses/${ref}`), api(`/api/v1/addresses/${ref}/transactions?limit=50`)]);
      $("x-title").textContent = a.label ? `Adres: ${a.label}` : "Adres";
      meta([
        ["Adres", el("span", { class: "copy", title: "Kopyalamak için tıkla", onclick: () => copy(a.address) }, a.address)],
        ["Bakiye", `${a.balance} QSC`], ["Alınan / gönderilen", `${a.received} / ${a.sent} QSC`],
        ["Kazım ödülü", `${a.mined} QSC (${a.blocks_mined} blok)`], ["Ödenen ücret", `${a.fees_paid} QSC`],
        ["İşlem sayısı", a.pending ? `${a.tx_count} (+${a.pending} bekleyen)` : a.tx_count],
        ["Nonce", a.nonce],
        ["İlk / son görülme", a.first_seen_height == null ? "—" : `#${a.first_seen_height} / #${a.last_seen_height}`],
      ]);
      const more = h.next_offset ? [el("p", { class: "muted" }, `Son 50 işlem gösteriliyor (toplam ${h.total}).`)] : [];
      $("x-body").replaceChildren(el("h3", {}, "İşlem geçmişi"), txTable(h.items, { address: a.address }), ...more);
    }
    box.hidden = false;
  } catch (e) {
    $("x-title").textContent = "Bulunamadı";
    meta([["Sorgu", decodeURIComponent(id)], ["Hata", e.message]]);
    $("x-body").replaceChildren();
    box.hidden = false;
  }
}

async function search(q) {
  q = q.trim();
  if (!q) return;
  try {
    const r = await api(`/api/v1/search?q=${encodeURIComponent(q)}`);
    if (r.type === "ambiguous") {
      toast(`Birden fazla eşleşme var (${r.matches.length}); daha uzun bir önek yazın`, true);
      return;
    }
    go({ block: "block", transaction: "tx", address: "address" }[r.type], r.id);
    $("explorer").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    toast(`"${q.slice(0, 40)}" için sonuç yok`, true);
  }
}

async function refresh() {
  try {
    const [status, wallets, blocks, mempool, net, stats, recent, rich] = await Promise.all([
      api("/api/status"), api("/api/wallets"), api("/api/blocks?limit=15"), api("/api/mempool"),
      api("/api/network"), api("/api/v1/stats"), api("/api/v1/transactions?limit=10"),
      api("/api/v1/addresses?limit=8"),
    ]);
    labels = Object.fromEntries(wallets.map((w) => [w.address, w.label]));

    $("network").textContent = status.network;
    $("s-height").textContent = status.height;
    $("s-diff").textContent = status.difficulty;
    $("s-mempool").textContent = status.mempool;
    $("s-supply").textContent = status.total_supply;
    $("s-txs").textContent = stats.transactions;
    $("s-time").textContent = status.avg_block_time == null ? "—" : `${status.avg_block_time} sn`;
    $("s-rate").textContent = status.last_mining?.hash_rate
      ? `${Math.round(status.last_mining.hash_rate / 1000)} kH/s` : "—";

    $("s-peers").textContent = net.enabled ? net.peers.length : "—";
    if (net.enabled) {
      $("net-info").textContent = `Bu düğüm: ${short(net.node_id, 12)} · dinleme ${net.listen} · ML-KEM + ML-DSA şifreli bağlantı`;
      fill($("peers"), net.peers.map((p) => el("tr", {},
        el("td", { class: "mono", title: p.node_id }, short(p.node_id, 12)),
        el("td", { class: "mono" }, p.address),
        el("td", {}, p.direction),
        el("td", { class: "num" }, p.height),
        el("td", { class: "num" }, p.score))), 5);
    }

    fill($("wallets"), wallets.map((w) => el("tr", {},
      el("td", {}, w.label),
      el("td", {}, el("span", { class: "mono link", title: w.address, onclick: () => go("address", w.address) }, short(w.address, 14))),
      el("td", { class: "num" }, w.balance))), 3);

    for (const sel of [$("t-from"), $("m-miner")]) {
      const current = sel.value;
      sel.replaceChildren(...wallets.map((w) => el("option", { value: w.label }, w.label)));
      if (wallets.some((w) => w.label === current)) sel.value = current;
    }

    fill($("blocks"), blocks.map((b) => el("tr", {},
      el("td", {}, blockLink(b.height, b.hash)),
      el("td", { class: "mono link", onclick: () => go("block", b.hash) }, short(b.hash, 16)),
      el("td", {}, time(b.timestamp)),
      el("td", { class: "num" }, b.transactions),
      el("td", { class: "num" }, b.difficulty),
      el("td", {}, b.height === 0 ? el("span", { class: "muted" }, "genesis") : addrLink(b.miner)))), 6);

    fill($("recent-txs"), recent.map((t) => el("tr", {},
      el("td", {}, txLink(t.txid)),
      el("td", { class: "num" }, blockLink(t.block_height, t.block_hash)),
      el("td", {}, flow(t)),
      el("td", { class: "num" }, t.amount))), 4);

    fill($("rich"), rich.map((r) => el("tr", {},
      el("td", {}, r.rank),
      el("td", {}, addrLink(r.address)),
      el("td", { class: "num" }, r.balance),
      el("td", { class: "num" }, `%${r.share.toFixed(2)}`))), 4);

    fill($("mempool"), mempool.map((t) => el("tr", {},
      el("td", {}, txLink(t.txid)),
      el("td", {}, flow(t)),
      el("td", { class: "num" }, t.amount),
      el("td", { class: "num" }, t.fee))), 4);

    if (!$("explorer").hidden) await showExplorer();
  } catch (e) {
    toast(`Sunucuya ulaşılamadı: ${e.message}`, true);
  }
}

async function busy(button, fn) {
  button.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { button.disabled = false; }
}

$("f-wallet").addEventListener("submit", (ev) => {
  ev.preventDefault();
  busy(ev.submitter, async () => {
    const w = await api("/api/wallets", { method: "POST", body: { label: $("w-label").value } });
    $("w-label").value = "";
    toast(`Cüzdan oluşturuldu: ${w.address.slice(0, 16)}…`);
    await refresh();
  });
});

$("f-send").addEventListener("submit", (ev) => {
  ev.preventDefault();
  busy(ev.submitter, async () => {
    const t = await api("/api/transactions", { method: "POST", body: {
      from: $("t-from").value, to: $("t-to").value.trim(),
      amount: $("t-amount").value, fee: $("t-fee").value || "0", memo: $("t-memo").value,
    }});
    toast(`İşlem havuza eklendi: ${short(t.txid)}`);
    $("t-amount").value = "";
    await refresh();
  });
});

$("f-mine").addEventListener("submit", (ev) => {
  ev.preventDefault();
  busy(ev.submitter, async () => {
    const r = await api("/api/mine", { method: "POST", body: { miner: $("m-miner").value, count: Number($("m-count").value) } });
    toast(`${r.blocks.length} blok kazıldı (${r.stats.seconds} sn, ${r.stats.hashes} hash)`);
    await refresh();
  });
});

$("b-audit").addEventListener("click", (ev) => busy(ev.target, async () => {
  const r = await api("/api/audit");
  const box = $("security");
  box.replaceChildren(
    el("p", { class: r.ok ? "ok" : "bad" }, r.ok
      ? `✓ Zincir geçerli: ${r.height + 1} blok, ${r.transactions} işlem, ${r.side_blocks} yan dal bloğu`
      : "✗ Bütünlük sorunu bulundu"),
    ...r.problems.map((p) => el("p", { class: "bad" }, p)));
}));

$("b-attacks").addEventListener("click", (ev) => busy(ev.target, async () => {
  const results = await api("/api/attacks", { method: "POST", body: {} });
  const ok = results.filter((r) => r.as_expected).length;
  const table = el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, "Saldırı"), el("th", {}, "Sonuç"), el("th", {}, "Neden"))),
    el("tbody", {}, ...results.map((r) => el("tr", {},
      el("td", {}, r.name),
      el("td", { class: r.blocked ? "ok" : "warn" }, r.blocked ? "Engellendi" : "Başarılı"),
      el("td", { class: "muted" }, r.detail)))));
  $("security").replaceChildren(el("p", {}, `${ok}/${results.length} senaryo beklendiği gibi sonuçlandı.`), table);
}));

$("x-close").addEventListener("click", () => {
  history.pushState(null, "", location.pathname);
  $("explorer").hidden = true;
});

$("search").addEventListener("submit", (ev) => {
  ev.preventDefault();
  search($("q").value);
});

window.addEventListener("hashchange", showExplorer);

refresh().then(showExplorer);
setInterval(refresh, 4000);
