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

function addrCell(addr, labels) {
  if (!addr) return el("td", { class: "muted" }, "coinbase");
  const name = labels[addr];
  return el("td", { class: "mono copy", title: "Kopyalamak için tıkla", onclick: () => copy(addr) },
    name ? `${name} (${short(addr, 9)})` : short(addr, 12));
}

function copy(text) {
  navigator.clipboard?.writeText(text).then(() => toast("Adres kopyalandı"));
}

function fill(tbody, rows, cols) {
  tbody.replaceChildren(...(rows.length ? rows : [el("tr", {}, el("td", { class: "empty", colspan: cols }, "Kayıt yok"))]));
}

let labels = {};

async function refresh() {
  try {
    const [status, wallets, blocks, mempool, net] = await Promise.all([
      api("/api/status"), api("/api/wallets"), api("/api/blocks?limit=15"), api("/api/mempool"),
      api("/api/network"),
    ]);
    labels = Object.fromEntries(wallets.map((w) => [w.address, w.label]));

    $("network").textContent = status.network;
    $("s-height").textContent = status.height;
    $("s-diff").textContent = status.difficulty;
    $("s-mempool").textContent = status.mempool;
    $("s-supply").textContent = status.total_supply;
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
      el("td", { class: "mono copy", title: w.address, onclick: () => copy(w.address) }, short(w.address, 14)),
      el("td", { class: "num" }, w.balance))), 3);

    for (const sel of [$("t-from"), $("m-miner")]) {
      const current = sel.value;
      sel.replaceChildren(...wallets.map((w) => el("option", { value: w.label }, w.label)));
      if (wallets.some((w) => w.label === current)) sel.value = current;
    }

    fill($("blocks"), blocks.map((b) => el("tr", {},
      el("td", {}, b.height),
      el("td", { class: "mono link", onclick: () => showBlock(b.hash) }, short(b.hash, 16)),
      el("td", {}, time(b.timestamp)),
      el("td", { class: "num" }, b.transactions),
      el("td", { class: "num" }, b.difficulty),
      b.height === 0 ? el("td", { class: "muted" }, "genesis") : addrCell(b.miner, labels))), 6);

    fill($("mempool"), mempool.map((t) => el("tr", {},
      el("td", { class: "mono" }, short(t.txid)),
      el("td", { class: "mono" }, `${labels[t.sender] || short(t.sender, 8)} → ${labels[t.recipient] || short(t.recipient, 8)}`),
      el("td", { class: "num" }, t.amount),
      el("td", { class: "num" }, t.fee))), 4);
  } catch (e) {
    toast(`Sunucuya ulaşılamadı: ${e.message}`, true);
  }
}

async function showBlock(ref) {
  const b = await api(`/api/blocks/${ref}`);
  $("d-title").textContent = `Blok #${b.height}`;
  const meta = [
    ["Özet", b.hash], ["Önceki", b.prev_hash], ["Merkle kökü", b.merkle_root],
    ["Zaman", time(b.timestamp)], ["Zorluk / nonce", `${b.difficulty} bit / ${b.nonce}`],
    ["Ana zincirde", b.main_chain ? "evet" : "hayır (yan dal)"],
  ];
  $("d-meta").replaceChildren(...meta.flatMap(([k, v]) => [el("dt", {}, k), el("dd", { class: "mono" }, v)]));
  fill($("d-txs"), b.txs.map((t) => el("tr", {},
    el("td", { class: "mono", title: t.txid }, short(t.txid)),
    el("td", { class: "mono" }, t.coinbase ? `coinbase → ${labels[t.recipient] || short(t.recipient, 8)}`
      : `${labels[t.sender] || short(t.sender, 8)} → ${labels[t.recipient] || short(t.recipient, 8)}`),
    el("td", { class: "num" }, t.amount),
    el("td", { class: "num" }, t.fee),
    el("td", {}, t.coinbase ? "—" : `${t.algorithm}, ${t.signature_bytes} B`))), 5);
  $("detail").showModal();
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

$("d-close").addEventListener("click", () => $("detail").close());

refresh();
setInterval(refresh, 4000);
